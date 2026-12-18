"""Account deletion helpers without Firestore (amendment AD1).

The emulator tests cover the whole deletion; these pin the two edges they do not reach:
a chat the user had blocked themselves, and the batch boundary of ``BatchWriter``.
"""

from dataclasses import dataclass, field
from typing import Any, cast

import pytest
from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference

from findback_backend.domain.models import Chat
from findback_backend.repositories.account import BATCH_MAX, BatchWriter
from findback_backend.services.account import anonymised_chat_fields
from findback_contracts.account import DELETED_ACCOUNT_UID
from findback_contracts.enums import ChatStatus

GONE = "uid-gone"
OTHER = "uid-other"


def chat(status: ChatStatus, blocked_by: str | None = None) -> Chat:
    return Chat(
        id="c1",
        claim_id="cl1",
        item_id="i1",
        item_title="Blue bag",
        participants=(OTHER, GONE),
        finder_uid=OTHER,
        claimant_uid=GONE,
        status=status,
        created_at=1,
        updated_at=2,
        blocked_by=blocked_by,
    )


def test_an_open_chat_is_blocked_for_good_in_the_deleted_accounts_name() -> None:
    fields = anonymised_chat_fields(chat(ChatStatus.OPEN), GONE, 99)
    assert fields["status"] == ChatStatus.BLOCKED.value
    assert fields["blockedBy"] == DELETED_ACCOUNT_UID
    assert fields["participants"] == [OTHER, DELETED_ACCOUNT_UID]
    assert (fields["finderUid"], fields["claimantUid"]) == (OTHER, DELETED_ACCOUNT_UID)
    assert fields["updatedAt"] == 99


def test_a_chat_the_user_had_blocked_no_longer_holds_their_id() -> None:
    fields = anonymised_chat_fields(chat(ChatStatus.BLOCKED, blocked_by=GONE), GONE, 99)
    assert fields["blockedBy"] == DELETED_ACCOUNT_UID
    assert "status" not in fields  # already blocked: the status is kept


def test_a_chat_the_other_person_blocked_keeps_who_blocked_it() -> None:
    fields = anonymised_chat_fields(chat(ChatStatus.BLOCKED, blocked_by=OTHER), GONE, 99)
    assert "blockedBy" not in fields
    assert "status" not in fields
    assert GONE not in cast(list[str], fields["participants"])


@dataclass
class FakeBatch:
    writes: list[tuple[str, Any]] = field(default_factory=list)
    committed: bool = False

    def update(self, ref: object, changes: object) -> None:
        self.writes.append(("update", (ref, changes)))

    def delete(self, ref: object) -> None:
        self.writes.append(("delete", ref))

    def commit(self) -> None:
        self.committed = True


@dataclass
class FakeClient:
    batches: list[FakeBatch] = field(default_factory=list)

    def batch(self) -> FakeBatch:
        self.batches.append(FakeBatch())
        return self.batches[-1]


def writer(client: FakeClient) -> BatchWriter:
    return BatchWriter(cast(firestore.Client, client))


REF = cast(DocumentReference, object())


def test_a_full_batch_is_committed_and_a_new_one_started() -> None:
    client = FakeClient()
    with writer(client) as w:
        for _ in range(BATCH_MAX):
            w.delete(REF)
        assert client.batches[0].committed  # committed at the limit, not at the end
        w.update(REF, {"x": 1})
    assert [len(b.writes) for b in client.batches] == [BATCH_MAX, 1, 0]
    assert [b.committed for b in client.batches] == [True, True, False]


def fail_after_one_write(client: FakeClient) -> None:
    with writer(client) as w:
        w.delete(REF)
        raise RuntimeError("stop")


def test_an_error_inside_the_block_commits_nothing_more() -> None:
    client = FakeClient()
    with pytest.raises(RuntimeError):
        fail_after_one_write(client)
    assert not client.batches[0].committed


def test_an_empty_writer_never_commits() -> None:
    client = FakeClient()
    with writer(client):
        pass
    assert not client.batches[0].committed
