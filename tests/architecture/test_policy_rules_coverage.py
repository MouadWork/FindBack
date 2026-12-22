"""Every condition of the original ``firestore.rules`` is enforced and tested (Phase 3).

``CONDITIONS`` lists each condition of the original rules file and where the Python
version enforces it:

* ``policies``: rule IDs of ``Deny`` results in ``findback_backend.policies``. Every
  rule ID must appear in at least one deny row of the policy tables.
* ``tests``: existing tests of the strict write contracts or the domain model, for
  field shapes and lengths, which are checked before any policy runs.

Rule IDs that have no counterpart in the original rules are listed in ``NEW_RULES``
with the reason they exist. Together the two lists must name every rule ID the
policies use, so a policy can't be added or removed without updating this file.
"""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICIES = ROOT / "src" / "findback_backend" / "policies"
UNIT_TESTS = ROOT / "tests" / "backend" / "unit"
POLICY_TESTS = UNIT_TESTS / "policies"
RULE_ID = re.compile(r"[a-z_]+\.[a-z_]+\.[a-z_]+")

# Shared references to Phase 2 tests.
KEYS = ("test_clients_cannot_send_server_controlled_or_unknown_fields",)
CLOCK = ("test_system_clock_returns_integer_milliseconds",)
NAMES = ("test_sanitize_display_name", "test_actor_refuses_unclean_values")
LENGTHS = ("test_string_length_boundaries", "test_limits_apply_after_trimming")


@dataclass(frozen=True)
class Condition:
    where: str
    text: str
    policies: tuple[str, ...] = ()
    tests: tuple[str, ...] = ()


CONDITIONS: tuple[Condition, ...] = (
    # match /items/{itemId}
    Condition("items read", "allow read: if true", tests=("test_item_policy",)),
    Condition("items create", "isSignedIn()", ("items.create.signed_in",)),
    Condition("items create", "keys hasAll / hasOnly", tests=KEYS),
    Condition("items create", "ownerUid == request.auth.uid", ("items.create.owner_is_caller",)),
    Condition("items create", "status == 'active'", ("items.create.status_active",)),
    Condition("items create/update", "ownerName 1-80 characters", tests=NAMES),
    Condition(
        "items create/update",
        "type in ['lost', 'found']",
        tests=("test_enum_values_are_restricted",),
    ),
    Condition("items create/update", "title 3-120, color 1-40", tests=LENGTHS),
    Condition("items create/update", "description 5-1500, campusArea 2-100", tests=LENGTHS),
    Condition(
        "items create/update", "validCategory(category)", tests=("test_enum_values_are_restricted",)
    ),
    Condition(
        "items create/update", "date.size() == 10", tests=("test_invalid_dates_are_refused",)
    ),
    Condition(
        "items create/update",
        "status in ['active', 'returned']",
        tests=("test_update_status_and_report_target_are_restricted",),
    ),
    Condition(
        "items create/update", "questions is list, size <= 5", tests=("test_question_limits",)
    ),
    Condition("items create/update", "createdAt, updatedAt are int", tests=CLOCK),
    Condition(
        "items create/update",
        "validThumbnail: jpeg/png data URL <= 350000",
        tests=("test_thumbnail_size_limit", "test_other_thumbnails_are_refused"),
    ),
    Condition("items update", "isSignedIn()", ("items.update.signed_in",)),
    Condition("items update", "resource.ownerUid == request.auth.uid", ("items.update.owner",)),
    Condition("items update", "keys hasAll / hasOnly", tests=KEYS),
    Condition(
        "items update", "ownerUid, type, createdAt unchanged", ("items.update.immutable_fields",)
    ),
    Condition(
        "items update",
        "resource.status == 'active' || request.status == 'returned'",
        ("items.update.returned_is_final",),
    ),
    Condition("items delete", "isSignedIn()", ("items.delete.signed_in",)),
    Condition("items delete", "resource.ownerUid == request.auth.uid", ("items.delete.owner",)),
    # match /itemSecrets/{itemId}
    Condition("itemSecrets read", "isSignedIn()", ("secrets.read.signed_in",)),
    Condition("itemSecrets read", "resource.ownerUid == request.auth.uid", ("secrets.read.owner",)),
    Condition("itemSecrets write", "isSignedIn()", ("secrets.write.signed_in",)),
    Condition("itemSecrets write", "keys hasAll / hasOnly", tests=KEYS),
    Condition("itemSecrets write", "itemId == path itemId", ("secrets.write.item_id_matches",)),
    Condition(
        "itemSecrets write", "ownerUid == request.auth.uid", ("secrets.write.owner_is_caller",)
    ),
    Condition("itemSecrets write", "expectedDetails <= 2000", tests=LENGTHS),
    Condition("itemSecrets write", "updatedAt is int", tests=CLOCK),
    Condition("itemSecrets write", "existsAfter(item)", ("secrets.write.item_exists",)),
    Condition(
        "itemSecrets write",
        "getAfter(item).ownerUid == request.auth.uid",
        ("secrets.write.item_owner",),
    ),
    Condition("itemSecrets delete", "isSignedIn()", ("secrets.delete.signed_in",)),
    Condition(
        "itemSecrets delete", "resource.ownerUid == request.auth.uid", ("secrets.delete.owner",)
    ),
    # match /claims/{claimId}
    Condition("claims read", "isSignedIn()", ("claims.read.signed_in",)),
    Condition("claims read", "caller is claimant or finder", ("claims.read.member",)),
    Condition("claims create", "isSignedIn()", ("claims.create.signed_in",)),
    Condition("claims create", "keys hasAll / hasOnly", tests=KEYS),
    Condition("claims create", "claimId == itemId + '_' + uid", ("claims.create.id_format",)),
    Condition(
        "claims create", "claimantUid == request.auth.uid", ("claims.create.claimant_is_caller",)
    ),
    Condition("claims create", "finderUid != request.auth.uid", ("claims.create.no_self_claim",)),
    Condition("claims create", "status == 'pending'", ("claims.create.status_pending",)),
    Condition("claims create", "itemTitle 1-120 (copied from the item)", tests=LENGTHS),
    Condition("claims create", "claimantName 1-80", tests=NAMES),
    Condition("claims create", "answers is list, size <= 5", tests=("test_answer_limits",)),
    Condition("claims create", "createdAt, updatedAt are int", tests=CLOCK),
    Condition("claims create", "exists(item)", ("claims.create.item_exists",)),
    Condition("claims create", "item.type == 'found'", ("claims.create.found_only",)),
    Condition("claims create", "item.status == 'active'", ("claims.create.item_active",)),
    Condition("claims create", "item.ownerUid == finderUid", ("claims.create.finder_is_owner",)),
    Condition(
        "claims create",
        "a second create on an existing ID is an update, refused to the claimant",
        ("claims.create.create_only",),
    ),
    Condition("claims update", "isSignedIn()", ("claims.decide.signed_in",)),
    Condition(
        "claims update",
        "resource.finderUid == request.auth.uid",
        ("claims.decide.member", "claims.decide.finder_only"),
    ),
    Condition("claims update", "keys hasAll / hasOnly", tests=KEYS),
    Condition(
        "claims update",
        "all fields but status/updatedAt unchanged",
        ("claims.decide.immutable_fields",),
    ),
    Condition("claims update", "resource.status == 'pending'", ("claims.decide.pending_only",)),
    Condition(
        "claims update", "new status 'accepted' or 'rejected'", ("claims.decide.decision_value",)
    ),
    Condition("claims update", "updatedAt is int", tests=CLOCK),
    Condition("claims delete", "allow delete: if false", ("claims.delete.never",)),
    # match /chats/{claimId}
    Condition("chats read", "isSignedIn()", ("chats.read.signed_in",)),
    Condition("chats read", "request.auth.uid in participants", ("chats.read.participant",)),
    Condition("chats create", "isSignedIn()", ("chats.create.signed_in",)),
    Condition(
        "chats create", "keys hasOnly (no blockedBy on create)", ("chats.create.no_blocked_by",)
    ),
    Condition("chats create", "claimId == path claimId", ("chats.create.id_is_claim_id",)),
    Condition("chats create", "status == 'open'", ("chats.create.status_open",)),
    Condition(
        "chats create",
        "participants size 2, containing finderUid and claimantUid",
        ("chats.create.participants",),
    ),
    Condition("chats create", "finderUid != claimantUid", ("chats.create.distinct_participants",)),
    Condition("chats create", "request.auth.uid == finderUid", ("chats.create.caller_is_finder",)),
    Condition("chats create", "createdAt, updatedAt are int", tests=CLOCK),
    Condition(
        "chats create",
        "existsAfter(claim); non-members get not found (section 5.7, S1)",
        ("chats.create.claim_member",),
    ),
    Condition(
        "chats create",
        "a second create on an existing ID is an update, which can't replace the chat (S2)",
        ("chats.create.create_only",),
    ),
    Condition(
        "chats create", "getAfter(claim).status == 'accepted'", ("chats.create.claim_accepted",)
    ),
    Condition(
        "chats create",
        "claim finderUid, claimantUid, itemId match the chat",
        ("chats.create.matches_claim",),
    ),
    Condition("chats update", "isSignedIn()", ("chats.update.signed_in",)),
    Condition("chats update", "request.auth.uid in participants", ("chats.update.participant",)),
    Condition(
        "chats update",
        "keys hasAll / hasOnly; all fields but status/blockedBy/updatedAt unchanged",
        ("chats.update.immutable_fields",),
    ),
    Condition("chats update", "updatedAt is int", tests=CLOCK),
    Condition("chats update", "resource.status == 'open'", ("chats.update.open_only",)),
    Condition(
        "chats update",
        "status 'blocked' with blockedBy == request.auth.uid",
        ("chats.update.blocked_by_caller",),
    ),
    Condition(
        "chats update", "status 'closed' only by the finder", ("chats.update.close_finder_only",)
    ),
    Condition("chats update", "no other status change", ("chats.update.transition",)),
    Condition("chats delete", "allow delete: if false", ("chats.delete.never",)),
    # match /chats/{claimId}/messages/{messageId}
    Condition("messages read", "isSignedIn()", ("messages.read.signed_in",)),
    Condition(
        "messages read", "chat exists and caller is a participant", ("messages.read.participant",)
    ),
    Condition("messages create", "isSignedIn()", ("messages.create.signed_in",)),
    Condition(
        "messages create",
        "chat exists and caller is a participant",
        ("messages.create.participant",),
    ),
    Condition("messages create", "chat status == 'open'", ("messages.create.chat_open",)),
    Condition("messages create", "keys hasAll / hasOnly", tests=KEYS),
    Condition(
        "messages create", "senderUid == request.auth.uid", ("messages.create.sender_is_caller",)
    ),
    Condition("messages create", "text 1-1000", tests=LENGTHS),
    Condition("messages create", "createdAt is int", tests=CLOCK),
    Condition("messages update/delete", "if false", ("messages.change.never",)),
    # match /reports/{reportId}
    Condition("reports read", "if false", ("reports.read.never",)),
    Condition("reports create", "isSignedIn()", ("reports.create.signed_in",)),
    Condition("reports create", "keys hasAll / hasOnly", tests=KEYS),
    Condition(
        "reports create", "reporterUid == request.auth.uid", ("reports.create.reporter_is_caller",)
    ),
    Condition(
        "reports create",
        "targetType in ['item', 'chat']",
        tests=("test_update_status_and_report_target_are_restricted",),
    ),
    Condition("reports create", "targetId 1-200, reason 5-500", tests=LENGTHS),
    Condition("reports create", "createdAt is int", tests=CLOCK),
    Condition("reports update/delete", "if false", ("reports.change.never",)),
)

NEW_RULES: dict[str, str] = {
    "items.read.exists": "missing item: 404 (no rule needed for a missing document)",
    "items.list_own.signed_in": "GET /me/items (original queried by the signed-in uid)",
    "items.update.exists": "updating a missing item fails, as updateDoc does",
    "items.update.same_document": "a full replace must target the stored document",
    "items.delete.exists": "deleting a missing item: 404",
    "claims.create.item_id_matches": "the claim must point to the item it is created for",
    "claims.create.valid_ids": "IDs that can't form {itemId}_{uid} are refused, not raised (S4)",
    "claims.create.answers_match_questions": "architecture section 7.2, D5 (P3-4)",
    "claims.list.signed_in": "GET /claims (original queried by the signed-in uid)",
    "chats.list.signed_in": "GET /chats (original queried by the signed-in uid)",
    "chats.return.item_matches_chat": "the return step must change the chat's own item",
    "chats.return.item_owner": "original batch is refused by the item rules (P3-6)",
    "notifications.list.signed_in": "architecture section 7.5",
    "notifications.mark_read.signed_in": "architecture section 7.5",
    "notifications.mark_read.recipient": "architecture sections 5.7 and 7.5",
    "matches.request.source_exists": "matching stays public (A2); missing source: 404",
    "account.export.signed_in": "GET /me/export, own data only (AD1, owner decision Q2)",
    "account.delete.signed_in": "POST /me/delete, own account only (AD1, owner decision Q2)",
}


def _deny_calls(path: Path) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Deny"
    ]


def _rule_ids(paths: list[Path]) -> set[str]:
    rules: set[str] = set()
    for path in paths:
        for call in _deny_calls(path):
            arg = call.args[1] if len(call.args) == 2 else None
            assert isinstance(arg, ast.Constant), f"{path.name}:{call.lineno} needs a literal rule"
            assert isinstance(arg.value, str), f"{path.name}:{call.lineno} rule must be a string"
            assert RULE_ID.fullmatch(arg.value), f"{path.name}:{call.lineno}: {arg.value!r}"
            rules.add(arg.value)
    return rules


def _policy_rules() -> set[str]:
    return _rule_ids(sorted(POLICIES.glob("*.py")))


def _test_function_names() -> set[str]:
    return {
        node.name
        for path in UNIT_TESTS.rglob("test_*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef)
    }


def test_every_condition_names_where_it_is_enforced() -> None:
    assert all(c.policies or c.tests for c in CONDITIONS)


def test_referenced_policy_rules_exist() -> None:
    referenced = {rule for c in CONDITIONS for rule in c.policies}
    assert referenced - _policy_rules() == set()


def test_referenced_tests_exist() -> None:
    referenced = {name for c in CONDITIONS for name in c.tests}
    assert referenced - _test_function_names() == set()


def test_every_policy_rule_is_original_or_listed_as_new() -> None:
    from_original = {rule for c in CONDITIONS for rule in c.policies}
    assert from_original.isdisjoint(NEW_RULES)
    assert _policy_rules() == from_original | NEW_RULES.keys()


def test_every_policy_rule_has_a_deny_test() -> None:
    tested = _rule_ids(sorted(POLICY_TESTS.glob("test_policy_*.py")))
    assert _policy_rules() - tested == set()
    assert tested - _policy_rules() == set()


def test_every_original_rule_block_is_covered() -> None:
    blocks = {c.where for c in CONDITIONS}
    expected = {
        "items read", "items create", "items create/update", "items update", "items delete",
        "itemSecrets read", "itemSecrets write", "itemSecrets delete",
        "claims read", "claims create", "claims update", "claims delete",
        "chats read", "chats create", "chats update", "chats delete",
        "messages read", "messages create", "messages update/delete",
        "reports read", "reports create", "reports update/delete",
    }  # fmt: skip
    assert blocks == expected
