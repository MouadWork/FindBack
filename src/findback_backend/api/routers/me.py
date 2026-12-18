"""The signed-in user: ``GET /me``, ``GET /me/items``, and the account (amendment AD1).

``GET /me/export`` returns the user's own data as JSON. ``POST /me/delete`` deletes the
account. Its order makes a failure safe at every step:

1. every session is revoked, so no other device can act for the user meanwhile (a
   Firebase outage stops here with 503, and nothing is deleted);
2. the user's documents are deleted or anonymised (``AccountService.delete``);
3. the Firebase sign-in record is deleted;
4. a logout ticket is returned, which the frontend uses exactly as after a sign-out,
   so the browser's session cookie is cleared.

If step 2 or 3 fails, the user is signed out with part of the data gone; signing in
again and repeating the deletion completes it, because every step can be repeated.
"""

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_backend.api.rate_limit import WRITE_LIMITED
from findback_backend.api.routers.auth import IssuerDep, SignerDep
from findback_backend.auth.logout_tickets import issue_logout_ticket
from findback_contracts.account import AccountDeleteRequest, AccountDeleteResponse, AccountExport
from findback_contracts.auth import MeResponse
from findback_contracts.items import ItemListResponse

router = APIRouter(tags=["me"], route_class=ApiRoute)


@router.get("/me", response_model=MeResponse)
def me(actor: CurrentActor) -> MeResponse:
    return MeResponse(uid=actor.uid, display_name=actor.display_name)


@router.get("/me/items", response_model=ItemListResponse)
def my_items(actor: CurrentActor, services: ServicesDep) -> ItemListResponse:
    return services.items.list_own(actor)


@router.get("/me/export", response_model=AccountExport)
def export_account(actor: CurrentActor, services: ServicesDep) -> AccountExport:
    return services.account.export(actor)


@router.post("/me/delete", response_model=AccountDeleteResponse, dependencies=WRITE_LIMITED)
async def delete_account(
    request: AccountDeleteRequest,
    actor: CurrentActor,
    services: ServicesDep,
    issuer: IssuerDep,
    signer: SignerDep,
) -> AccountDeleteResponse:
    del request  # validated: the user typed the confirmation word exactly
    await run_in_threadpool(issuer.revoke_sessions, actor.uid)
    summary = await run_in_threadpool(services.account.delete, actor)
    await run_in_threadpool(issuer.delete_user, actor.uid)
    return AccountDeleteResponse(
        ticket=issue_logout_ticket(signer, actor.uid),
        items_deleted=summary.items_deleted,
        claims_deleted=summary.claims_deleted,
        claims_anonymised=summary.claims_anonymised,
        chats_closed=summary.chats_closed,
        messages_anonymised=summary.messages_anonymised,
        notifications_deleted=summary.notifications_deleted,
        reports_anonymised=summary.reports_anonymised,
    )
