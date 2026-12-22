"""Account export and deletion (amendment AD1, owner decision Q2 option c).

Export (``GET /me/export``) returns everything stored about the signed-in user and
nothing about anyone else: their posts with their private proof notes, the claims they
made with their answers, the chats they take part in with only their own messages,
their notifications and the reports they filed.

Deletion (``POST /me/delete``) follows one rule: what belongs only to the user is
deleted; what they share with another person is kept for that person, with the user's
ID and name replaced by ``DELETED_ACCOUNT_UID`` / ``DELETED_ACCOUNT_NAME``.

* Deleted: their posts and private proof notes (photos live inside the post), their
  pending claims (no chat exists yet) and the "claim received" notice the finder got
  for each, their notifications, and the saved replies to their requests.
* Anonymised: their decided claims (answers cleared, since the decision is made), the
  chats they take part in (an open chat is blocked for good, so the other person sees
  why no reply will come), the messages they sent (the text stays: it is the other
  person's conversation too), claims others made on their posts, and reports they
  filed (kept for moderation).

The API revokes every session first and deletes the Firebase sign-in record last, so
the steps here run while no other device can act for the user. Every step can be
repeated: an interrupted deletion is completed by signing in again and repeating it.
"""

from dataclasses import dataclass

from google.cloud import firestore

from findback_backend.domain.actor import Actor
from findback_backend.domain.clock import Clock
from findback_backend.domain.models import Chat, Report
from findback_backend.policies.account import can_delete_account, can_export_account
from findback_backend.repositories.account import AccountRepository, BatchWriter
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.claims import ClaimRepository
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.secrets import SecretRepository
from findback_backend.services.chats import chat_view, message_view
from findback_backend.services.claims import claim_view
from findback_backend.services.errors import check
from findback_backend.services.items import item_public
from findback_backend.services.notifications import claim_received_id, notification_view
from findback_contracts.account import (
    DELETED_ACCOUNT_NAME,
    DELETED_ACCOUNT_UID,
    AccountExport,
    ExportedChat,
    ExportedProfile,
    ExportedReport,
)
from findback_contracts.enums import ChatStatus, ClaimStatus
from findback_contracts.secrets import ItemSecretView


@dataclass(frozen=True)
class DeletionSummary:
    items_deleted: int = 0
    claims_deleted: int = 0
    claims_anonymised: int = 0
    chats_closed: int = 0
    messages_anonymised: int = 0
    notifications_deleted: int = 0
    reports_anonymised: int = 0


def _anonymous(uid: str, deleted: str) -> str:
    return DELETED_ACCOUNT_UID if uid == deleted else uid


def anonymised_chat_fields(chat: Chat, uid: str, now: int) -> dict[str, object]:
    """The chat as the other person keeps it: ``uid`` replaced, open chats blocked."""
    changes: dict[str, object] = {
        "participants": [_anonymous(p, uid) for p in chat.participants],
        "finderUid": _anonymous(chat.finder_uid, uid),
        "claimantUid": _anonymous(chat.claimant_uid, uid),
        "updatedAt": now,
    }
    if chat.status is ChatStatus.OPEN:
        changes["status"] = ChatStatus.BLOCKED.value
        changes["blockedBy"] = DELETED_ACCOUNT_UID
    elif chat.blocked_by == uid:
        changes["blockedBy"] = DELETED_ACCOUNT_UID
    return changes


def _report_view(report: Report) -> ExportedReport:
    return ExportedReport(
        id=report.id,
        target_type=report.target_type,
        target_id=report.target_id,
        reason=report.reason,
        created_at=report.created_at,
    )


class AccountService:
    def __init__(self, client: firestore.Client, clock: Clock) -> None:
        self._clock = clock
        self._account = AccountRepository(client)
        self._items = ItemRepository(client)
        self._secrets = SecretRepository(client)
        self._claims = ClaimRepository(client)
        self._chats = ChatRepository(client)

    def export(self, actor: Actor | None) -> AccountExport:
        check(can_export_account(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        items = self._items.by_owner(actor.uid)
        secrets = [self._secrets.get(item.id) for item in items]
        chats = self._chats.by_participant(actor.uid)
        return AccountExport(
            exported_at=self._clock.now_ms(),
            profile=ExportedProfile(uid=actor.uid, display_name=actor.display_name),
            items=[item_public(item) for item in items],
            item_secrets=[
                ItemSecretView(
                    item_id=secret.item_id,
                    expected_details=secret.expected_details,
                    updated_at=secret.updated_at,
                )
                for secret in secrets
                if secret is not None and secret.owner_uid == actor.uid
            ],
            claims_made=[claim_view(claim) for claim in self._claims.by_claimant(actor.uid)],
            chats=[
                ExportedChat(
                    chat=chat_view(chat),
                    my_messages=[
                        message_view(message)
                        for message in self._account.messages_sent(chat.id, actor.uid)
                    ],
                )
                for chat in chats
            ],
            notifications=[notification_view(n) for n in self._account.notifications(actor.uid)],
            reports_filed=[_report_view(r) for r in self._account.reports_filed(actor.uid)],
        )

    def delete(self, actor: Actor | None) -> DeletionSummary:
        """Delete or anonymise every document of ``actor`` (see the module docstring)."""
        check(can_delete_account(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        uid, now = actor.uid, self._clock.now_ms()
        with self._account.writer() as writes:
            items = self._delete_items(writes, uid)
            deleted, anonymised = self._own_claims(writes, uid, now)
            anonymised += self._claims_on_my_posts(writes, uid, now)
            chats, messages = self._chats_of(writes, uid, now)
            notifications = self._account.notification_ids(uid)
            for notification_id in notifications:
                writes.delete(self._account.notification_ref(notification_id))
            reports = self._account.report_ids(uid)
            for report_id in reports:
                writes.update(
                    self._account.report_ref(report_id), {"reporterUid": DELETED_ACCOUNT_UID}
                )
            for ref in self._account.idempotency_refs(uid):
                writes.delete(ref)
        return DeletionSummary(
            items_deleted=items,
            claims_deleted=deleted,
            claims_anonymised=anonymised,
            chats_closed=chats,
            messages_anonymised=messages,
            notifications_deleted=len(notifications),
            reports_anonymised=len(reports),
        )

    def _delete_items(self, writes: BatchWriter, uid: str) -> int:
        items = self._items.by_owner(uid)
        for item in items:
            writes.delete(self._account.secret_ref(item.id))
            writes.delete(self._account.item_ref(item.id))
        return len(items)

    def _own_claims(self, writes: BatchWriter, uid: str, now: int) -> tuple[int, int]:
        deleted = anonymised = 0
        for claim in self._claims.by_claimant(uid):
            if claim.status is ClaimStatus.PENDING:
                writes.delete(self._account.claim_ref(claim.id))
                writes.delete(self._account.notification_ref(claim_received_id(claim.id)))
                deleted += 1
                continue
            writes.update(
                self._account.claim_ref(claim.id),
                {
                    "claimantUid": DELETED_ACCOUNT_UID,
                    "claimantName": DELETED_ACCOUNT_NAME,
                    "answers": [],
                    "updatedAt": now,
                },
            )
            anonymised += 1
        return deleted, anonymised

    def _claims_on_my_posts(self, writes: BatchWriter, uid: str, now: int) -> int:
        claims = self._claims.by_finder(uid)
        for claim in claims:
            writes.update(
                self._account.claim_ref(claim.id),
                {"finderUid": DELETED_ACCOUNT_UID, "updatedAt": now},
            )
        return len(claims)

    def _chats_of(self, writes: BatchWriter, uid: str, now: int) -> tuple[int, int]:
        chats = self._chats.by_participant(uid)
        messages = 0
        for chat in chats:
            for message_id in self._account.message_ids_sent(chat.id, uid):
                writes.update(
                    self._account.message_ref(chat.id, message_id),
                    {"senderUid": DELETED_ACCOUNT_UID},
                )
                messages += 1
            writes.update(self._account.chat_ref(chat.id), anonymised_chat_fields(chat, uid, now))
        return len(chats), messages
