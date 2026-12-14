"""Firestore rules for the live suite, enforced inside the gRPC channel.

gRPC opens its connections outside Python, so neither the HTTP allowlist nor
``SocketGuard`` can see them. Here every channel must go to Firestore's own address, and
every request is checked before it is sent: only the verification project's default
database, and only documents of the current run in ``authTickets``. For a scope without
retries the channel is opened with gRPC's own retries switched off.
"""

from collections.abc import Callable
from typing import Any

import grpc  # type: ignore[import-untyped]
from google.cloud.firestore_v1 import types
from tests_live._allowlist import BlockedError
from tests_live._gate import VERIFICATION_PROJECT
from tests_live._guard import Call, Scope

TARGETS = frozenset({"firestore.googleapis.com", "firestore.googleapis.com:443"})
SERVICE = "/google.firestore.v1.Firestore/"
DATABASE = f"projects/{VERIFICATION_PROJECT}/databases/(default)"
DOCUMENTS = f"{DATABASE}/documents"
TICKETS = f"{DOCUMENTS}/authTickets/"
NO_RETRIES = ("grpc.enable_retries", 0)
TICKET_FIELDS = frozenset({"uid", "expiresAt", "consumedAt"})
# Exactly what GET /ready sends: one document of ``items``, no filter.
READY_PROBE = types.RunQueryRequest(
    parent=DOCUMENTS,
    structured_query=types.StructuredQuery(
        from_=[types.StructuredQuery.CollectionSelector(collection_id="items")], limit=1
    ),
)


def _ticket_id(name: str) -> str:
    document_id = name.removeprefix(TICKETS)
    if not name.startswith(TICKETS) or not document_id or "/" in document_id:
        raise BlockedError("Firestore request outside this project's authTickets")
    return document_id


def _check_commit(scope: Scope, request: types.CommitRequest) -> None:
    if request.database != DATABASE or request.transaction or len(request.writes) != 1:
        raise BlockedError("Firestore write that the live suite never makes")
    write = types.Write.pb(request.writes[0])
    condition = write.current_document
    operation = write.WhichOneof("operation")
    if operation == "update":
        scope.check_document(_ticket_id(write.update.name))
        fields = write.update.fields
        create_only = condition.WhichOneof("condition_type") == "exists" and not condition.exists
        if (
            not create_only
            or set(fields) != TICKET_FIELDS
            or write.HasField("update_mask")
            or write.update_transforms
        ):
            raise BlockedError("only the create-only write of a ticket record is allowed")
        scope.check_owner(fields["uid"].string_value)
        scope.spend(Call.CREATE_DOCUMENT)
    elif operation == "delete":
        scope.check_document(_ticket_id(write.delete))
        # Cleanup reads the document first and deletes only that exact version.
        if condition.WhichOneof("condition_type") != "update_time":
            raise BlockedError("a document is deleted only in the version just read")
        scope.spend(Call.DELETE_DOCUMENT)
    else:
        raise BlockedError("Firestore write that the live suite never makes")


def _check_read(scope: Scope, request: types.BatchGetDocumentsRequest) -> None:
    consistency = types.BatchGetDocumentsRequest.pb(request).WhichOneof("consistency_selector")
    if request.database != DATABASE or len(request.documents) != 1 or consistency:
        raise BlockedError("Firestore read that the live suite never makes")
    scope.check_document(_ticket_id(request.documents[0]))
    scope.spend(Call.READ_DOCUMENT)


def check_firestore(scope: Scope | None, method: str, request: object) -> None:
    """Raise ``BlockedError`` unless ``scope`` allows this exact request."""
    if scope is None:
        raise BlockedError("Firestore is not allowed here")
    if method == SERVICE + "Commit" and isinstance(request, types.CommitRequest):
        _check_commit(scope, request)
    elif method == SERVICE + "BatchGetDocuments" and isinstance(
        request, types.BatchGetDocumentsRequest
    ):
        _check_read(scope, request)
    elif method == SERVICE + "RunQuery" and isinstance(request, types.RunQueryRequest):
        if request != READY_PROBE:
            raise BlockedError("only the readiness query is allowed")
        scope.spend(Call.READY_PROBE)
    else:
        raise BlockedError(f"Firestore method outside the live allowlist: {method}")


class _Interceptor(
    grpc.UnaryUnaryClientInterceptor,  # type: ignore[misc]
    grpc.UnaryStreamClientInterceptor,  # type: ignore[misc]
    grpc.StreamUnaryClientInterceptor,  # type: ignore[misc]
    grpc.StreamStreamClientInterceptor,  # type: ignore[misc]
):
    """Covers all four kinds of gRPC call, so none can pass unchecked."""

    def __init__(self, scope: Callable[[], Scope | None], *, retries: bool) -> None:
        self._scope = scope
        self._retries = retries  # of this channel; fixed when it was opened

    def _checked(self, continuation: Any, details: Any, request: Any) -> Any:
        scope = self._scope()
        if scope is not None and self._retries and not scope.retries:
            raise BlockedError("this channel was opened with retries")
        check_firestore(scope, str(details.method), request)
        return continuation(details, request)

    intercept_unary_unary = _checked
    intercept_unary_stream = _checked
    intercept_stream_unary = _checked
    intercept_stream_stream = _checked


def install_grpc_guard(
    replace: Callable[[Any, str, object], None], scope: Callable[[], Scope | None]
) -> None:
    open_channel = grpc.secure_channel

    def secure_channel(target: str, *args: Any, **kwargs: Any) -> Any:
        if target not in TARGETS:
            raise BlockedError("gRPC channel outside the live allowlist")
        active = scope()
        retries = active is None or active.retries
        if not retries:
            kwargs["options"] = [*(kwargs.get("options") or ()), NO_RETRIES]
        channel = open_channel(target, *args, **kwargs)
        return grpc.intercept_channel(channel, _Interceptor(scope, retries=retries))

    def refuse(*_args: object, **_kwargs: object) -> Any:
        raise BlockedError("this kind of gRPC channel is not used by the live suite")

    replace(grpc, "secure_channel", secure_channel)
    replace(grpc, "insecure_channel", refuse)
    replace(grpc.aio, "secure_channel", refuse)
    replace(grpc.aio, "insecure_channel", refuse)
