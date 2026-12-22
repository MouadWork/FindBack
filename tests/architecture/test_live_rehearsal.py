"""The live checks and their cleanup, rehearsed offline against a local stand-in.

Each rehearsal is the real suite in its own process: the real gate, guards, ledger,
tests and app code. Only the network below them is replaced (``tests/fakes/google_cloud``)
and no rehearsal can leave this computer. It proves the checks and the cleanup work; it
proves nothing about Google, which only the approved live runs can do.
"""

import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from tests_live import _gate
from tests_live._ledger import pending_ledgers

from tests.fakes.google_cloud import NOT_MODIFIED, PROJECT, make_key

REPO_ROOT = Path(__file__).resolve().parents[2]
API_KEY = "rehearsal-web-api-key"
TOKEN = "POST oauth2.googleapis.com/token"  # noqa: S105 (a public address)
LOOKUP = "POST identitytoolkit.googleapis.com/v1/projects/findback-verification/accounts:lookup"
WRITES = ("-k", "l2 or l3 or l4 or l5 or l8 or l9")


@pytest.fixture(scope="module")
def private_key() -> str:
    return make_key()[0]


class Rehearsal:
    def __init__(self, folder: Path, private_key: str) -> None:
        self.folder = folder
        self.private_key = private_key
        self.ledgers = folder / "ledgers"
        self.ledgers.mkdir()
        key_file, env_file = folder / "key.json", folder / "live.env"
        key = {
            "type": "service_account",
            "project_id": PROJECT,
            "private_key_id": "rehearsal",
            "private_key": private_key,
            "client_email": f"rehearsal@{PROJECT}.iam.gserviceaccount.com",
            "token_uri": _gate.GOOGLE_TOKEN_URI,
        }
        key_file.write_text(json.dumps(key), encoding="ascii")
        values = {
            _gate.PROJECT_ID: PROJECT,
            _gate.OAUTH_CLIENT_ID: "client.apps.googleusercontent.com",
            _gate.KEY_FILE: str(key_file),
            _gate.WEB_API_KEY: API_KEY,
            _gate.OAUTH_CLIENT_SECRET: "rehearsal-client-secret",
        }
        env_file.write_text("\n".join(f"{k}={v}" for k, v in values.items()), encoding="ascii")
        self.environ = {
            _gate.OPT_IN: "1",
            _gate.CONFIRM_PROJECT: PROJECT,
            _gate.ENV_FILE: str(env_file),
        }
        self.allow_writes = {_gate.ALLOW_WRITES: "1", _gate.LEDGER_DIR: str(self.ledgers)}

    def start(
        self, command: str, *args: str, faults: str = "", extra: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        inherited = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("FINDBACK_", "PYTEST_", "GOOGLE_", "FIREBASE_"))
            and not k.upper().endswith("_EMULATOR_HOST")
        }
        result = subprocess.run(  # noqa: S603 (fixed arguments)
            [
                sys.executable,
                "-B",
                "-m",
                "tests.fakes.live_rehearsal",
                str(self.folder),
                faults,
                command,
                *args,
            ],
            cwd=REPO_ROOT,
            env=inherited | {"PYTHONPATH": "src"} | self.environ | (extra or {}),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        output = result.stdout + result.stderr
        assert "left this computer" not in output
        for secret in (self.private_key.splitlines()[1], API_KEY, "eyJ"):  # "eyJ": any token
            assert secret not in output
        return result

    def suite(self, *args: str, faults: str = "") -> subprocess.CompletedProcess[str]:
        return self.start("suite", *args, faults=faults, extra=self.allow_writes)

    def cleanup(self, faults: str = "") -> subprocess.CompletedProcess[str]:
        return self.start("cleanup", faults=faults, extra=self.allow_writes)

    @property
    def google(self) -> dict[str, Any]:
        """What exists in the stand-in: users and documents."""
        file = self.folder / "google.json"
        state: dict[str, Any] = (
            json.loads(file.read_text(encoding="ascii"))
            if file.is_file()
            else {"users": {}, "documents": {}}
        )
        return state

    @property
    def is_empty(self) -> bool:
        return self.google == {"users": {}, "documents": {}}

    @property
    def sequence(self) -> list[str]:
        calls: list[str] = json.loads((self.folder / "calls.json").read_text(encoding="ascii"))
        return calls

    @property
    def calls(self) -> Counter[str]:
        return Counter(self.sequence)

    @property
    def retries(self) -> list[int]:
        """The automatic retries each HTTP connection was allowed, call by call."""
        found: list[int] = json.loads((self.folder / "retries.json").read_text(encoding="ascii"))
        return found

    @property
    def firestore(self) -> dict[str, Any]:
        """What the Firestore stand-in saw besides the calls themselves."""
        seen: dict[str, Any] = json.loads(
            (self.folder / "firestore.json").read_text(encoding="ascii")
        )
        return seen

    def add_bystanders(self) -> dict[str, Any]:
        """A user and a document that no run created."""
        state = {
            "users": {"live6b-someone-else": {"validSince": 1, "disabled": False}},
            "documents": {f"projects/{PROJECT}/databases/(default)/documents/authTickets/x": ""},
        }
        (self.folder / "google.json").write_text(json.dumps(state), encoding="ascii")
        return state


@pytest.fixture
def rehearsal(tmp_path: Path, private_key: str) -> Rehearsal:
    return Rehearsal(tmp_path, private_key)


# --- complete runs --------------------------------------------------------------------


def test_l6_and_l7_run_exactly_as_before(rehearsal: Rehearsal) -> None:
    result = rehearsal.start("suite")  # no new opt-in
    assert result.returncode == 0, result.stdout
    assert "4 passed" in result.stdout
    assert rehearsal.calls == {
        TOKEN: 2,
        "GET www.googleapis.com/oauth2/v1/certs": 2,
        "POST identitytoolkit.googleapis.com/v1/accounts:signInWithIdp": 1,
    }
    assert not list(rehearsal.ledgers.iterdir())


def test_l1_only_reads(rehearsal: Rehearsal) -> None:
    result = rehearsal.start("suite", "-k", "l1", extra={_gate.ALLOW_READS: "1"})
    assert result.returncode == 0, result.stdout
    assert "3 passed" in result.stdout
    assert rehearsal.calls == {TOKEN: 1, LOOKUP: 1, "RunQuery": 1}
    assert rehearsal.is_empty


@pytest.mark.parametrize(
    ("fault", "sent"),
    [
        ("token-fails", {TOKEN: 1}),
        ("lookup-fails", {TOKEN: 1, LOOKUP: 1}),
        ("lookup-unauthorized", {TOKEN: 1, LOOKUP: 1}),
        ("query-fails", {TOKEN: 1, LOOKUP: 1, "RunQuery": 1}),
    ],
)
def test_l1_sends_nothing_again_after_a_failure(
    rehearsal: Rehearsal, fault: str, sent: dict[str, int]
) -> None:
    result = rehearsal.start("suite", "-k", "l1", faults=fault, extra={_gate.ALLOW_READS: "1"})
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert rehearsal.calls == sent


def test_reading_does_not_allow_writing(rehearsal: Rehearsal) -> None:
    result = rehearsal.start("suite", *WRITES, extra={_gate.ALLOW_READS: "1"})
    assert result.returncode == 0, result.stdout
    assert "passed" not in result.stdout
    assert not rehearsal.calls


def test_writing_checks_pass_and_leave_nothing(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = rehearsal.suite(*WRITES)
    assert result.returncode == 0, result.stdout
    assert "13 passed" in result.stdout
    assert result.stdout.count(": clean") == 3
    assert rehearsal.google == bystanders
    assert "Nothing to clean" in rehearsal.cleanup().stdout


@pytest.mark.parametrize("check", ["l2", "l3", "l4", "l5", "l8", "l9"])
def test_each_check_can_run_alone(rehearsal: Rehearsal, check: str) -> None:
    result = rehearsal.suite("-k", check)
    assert result.returncode == 0, result.stdout
    assert rehearsal.is_empty


# --- L2 sends nothing twice -----------------------------------------------------------

SIGN_IN = "POST identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken"
DELETE = LOOKUP.replace(":lookup", ":delete")
CERTS = "GET www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
L2_TEST = [TOKEN, LOOKUP, SIGN_IN, CERTS, TOKEN, LOOKUP]
L2_CLEANUP = [TOKEN, LOOKUP, DELETE, LOOKUP]


def run_l2(rehearsal: Rehearsal, faults: str = "") -> subprocess.CompletedProcess[str]:
    result = rehearsal.suite("-x", "-k", "test_l2_", faults=faults)
    assert len(rehearsal.retries) == len(rehearsal.sequence)
    assert set(rehearsal.retries) == {0}
    return result


def test_l2_makes_exactly_the_audited_calls(rehearsal: Rehearsal) -> None:
    result = run_l2(rehearsal)
    assert result.returncode == 0, result.stdout
    assert "1 passed" in result.stdout
    assert rehearsal.sequence == L2_TEST + L2_CLEANUP
    assert rehearsal.is_empty


@pytest.mark.parametrize("number", range(1, 11))
def test_l2_never_repeats_a_failed_call(rehearsal: Rehearsal, number: int) -> None:
    result = run_l2(rehearsal, f"fail-call-{number}")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    if number < 3:  # nothing can exist yet, so cleanup sends nothing
        expected = L2_TEST[:number]
    elif number == 3:  # sign-in failed: cleanup looks twice, then is sure
        expected = [*L2_TEST[:3], TOKEN, LOOKUP, LOOKUP]
    elif number <= len(L2_TEST):  # the check stops; cleanup is its own, complete sequence
        expected = L2_TEST[:number] + L2_CLEANUP
    else:  # cleanup stops as well, and its ledger stays
        expected = (L2_TEST + L2_CLEANUP)[:number]
    assert rehearsal.sequence == expected
    unfinished = number > len(L2_TEST)
    assert ("NOT CLEAN" in result.stdout) == unfinished
    if unfinished:
        assert rehearsal.cleanup().returncode == 0
        assert set(rehearsal.retries) == {0}
    assert rehearsal.is_empty


# --- L3 sends nothing twice -----------------------------------------------------------

CREATE_COOKIE = LOOKUP.replace("/accounts:lookup", ":createSessionCookie")
COOKIE_CERTS = "GET www.googleapis.com/identitytoolkit/v3/relyingparty/publicKeys"
L3_TEST = [TOKEN, LOOKUP, SIGN_IN, TOKEN, CREATE_COOKIE, COOKIE_CERTS, LOOKUP]
L3_CLEANUP = [TOKEN, LOOKUP, DELETE, LOOKUP]
L3_ALL = L3_TEST + L3_CLEANUP
L3_CALLS = range(1, len(L3_ALL) + 1)


def run_once(
    rehearsal: Rehearsal,
    faults: str = "",
    check: str = "test_l3_",
    *,
    users: int = 1,
    deletions: int = 0,
) -> subprocess.CompletedProcess[str]:
    result = rehearsal.suite("-x", "-k", check, faults=faults)
    assert len(rehearsal.retries) == len(rehearsal.sequence)
    assert set(rehearsal.retries) == {0}
    assert rehearsal.calls[SIGN_IN] <= users  # never one more user
    assert rehearsal.calls[CREATE_COOKIE] <= users
    assert rehearsal.calls[DELETE] <= (deletions or users)
    return result


def finish(rehearsal: Rehearsal, bystanders: dict[str, Any], users: int = 1) -> None:
    """The cleanup command ends the job without repeating a call or touching others."""
    cleaned = rehearsal.cleanup()
    assert cleaned.returncode == 0, cleaned.stdout
    assert set(rehearsal.retries) == {0}
    assert rehearsal.calls <= Counter({TOKEN: 1, LOOKUP: 2 * users, DELETE: users})
    assert rehearsal.google == bystanders
    assert "Nothing to clean" in rehearsal.cleanup().stdout


def test_l3_makes_exactly_the_audited_calls(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_once(rehearsal)
    assert result.returncode == 0, result.stdout
    assert "2 passed" in result.stdout
    assert rehearsal.sequence == L3_ALL
    assert rehearsal.google == bystanders


def test_l3_raw_token_check_only_signs_in(rehearsal: Rehearsal) -> None:
    result = run_once(rehearsal, check="test_l3_raw_id_token")
    assert result.returncode == 0, result.stdout
    assert "1 passed" in result.stdout
    assert rehearsal.sequence == L3_TEST[:3] + L3_CLEANUP
    assert rehearsal.is_empty


@pytest.mark.parametrize("number", L3_CALLS)
@pytest.mark.parametrize("kind", ["fail", "refuse", "lose"])
def test_l3_never_repeats_a_failed_call(rehearsal: Rehearsal, kind: str, number: int) -> None:
    """Each call in turn gets a 503, a 401, or is carried out without an answer."""
    bystanders = rehearsal.add_bystanders()
    result = run_once(rehearsal, f"{kind}-call-{number}")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    in_test = number <= len(L3_TEST)
    if number < 3:  # sign-in wasn't sent, so there is nothing to clean
        expected = L3_TEST[:number]
    elif number == 3 and kind != "lose":  # no user: cleanup looks twice, then is sure
        expected = [*L3_TEST[:3], TOKEN, LOOKUP, LOOKUP]
    elif in_test:
        expected = L3_TEST[:number] + L3_CLEANUP
    else:
        expected = L3_ALL[:number]
    assert rehearsal.sequence == expected
    # -x: the second test doesn't start after a failure in the first one.
    assert ("passed" in result.stdout) == ("2 passed" in result.stdout) == (not in_test)
    assert ("NOT CLEAN" in result.stdout) == (not in_test)
    if in_test:
        assert rehearsal.google == bystanders
    else:
        refused = rehearsal.suite("-k", "test_l3_")  # nothing new before the cleanup
        assert refused.returncode == pytest.ExitCode.USAGE_ERROR
        assert not rehearsal.sequence
        finish(rehearsal, bystanders)


@pytest.mark.parametrize("number", L3_CALLS)
def test_l3_crash_is_finished_by_the_cleanup_command(rehearsal: Rehearsal, number: int) -> None:
    bystanders = rehearsal.add_bystanders()
    assert rehearsal.suite("-x", "-k", "test_l3_", faults=f"crash-call-{number}").returncode == 99
    created = number >= 3 and number < len(L3_TEST) + 3  # until the deletion
    assert len(rehearsal.google["users"]) == (2 if created else 1)
    finish(rehearsal, bystanders)


@pytest.mark.parametrize(
    ("fault", "calls"),
    [
        ("cookie-missing", 5),  # refused as soon as it arrives
        ("cookie-is-the-id-token", 5),  # wrong issuer: refused before any request
        ("cookie-issuer", 5),
        ("cookie-signature", 6),  # refused with the certificates
        ("cookie-from-the-future", 6),
        ("cookie-other-user", 6),  # the guard doesn't let the lookup out
        ("cookie-already-revoked", 7),
        ("cookie-lifetime", 7),  # accepted by Firebase's rules, not by the check
    ],
)
def test_l3_notices_a_wrong_cookie(rehearsal: Rehearsal, fault: str, calls: int) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_once(rehearsal, fault)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert "passed" not in result.stdout
    assert rehearsal.sequence == L3_TEST[:calls] + L3_CLEANUP
    assert ": clean" in result.stdout
    assert rehearsal.google == bystanders


# --- L4 sends nothing twice, and no forged cookie passes -------------------------------

L4_CASES = ["other_user", "other_signature", "unsigned", "unsigned_with_old_signature"]
L4_SETUP = [TOKEN, LOOKUP, SIGN_IN, TOKEN, CREATE_COOKIE]
# Every case looks the user up once, for the real cookie; the certificates are cached.
L4_TEST = [*L4_SETUP, COOKIE_CERTS, *[LOOKUP] * len(L4_CASES)]
L4_CLEANUP = [TOKEN, LOOKUP, DELETE, LOOKUP]
L4_ALL = L4_TEST + L4_CLEANUP
L4_CALLS = range(1, len(L4_ALL) + 1)


def run_l4(
    rehearsal: Rehearsal, faults: str = "", case: str = ""
) -> subprocess.CompletedProcess[str]:
    """All four cases, or exactly one (``unsigned`` is also part of another name)."""
    others = [other for other in L4_CASES if case in other and other != case] if case else []
    chosen = " and ".join(["test_l4_", *filter(None, [case]), *(f"not {o}" for o in others)])
    return run_once(rehearsal, faults, chosen)


def passed(result: subprocess.CompletedProcess[str]) -> int:
    found = re.search(r"(\d+) passed", result.stdout)
    return int(found[1]) if found else 0


def test_l4_makes_exactly_the_audited_calls(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l4(rehearsal)
    assert result.returncode == 0, result.stdout
    assert passed(result) == len(L4_CASES)
    assert rehearsal.sequence == L4_ALL
    assert rehearsal.google == bystanders


@pytest.mark.parametrize("case", L4_CASES)
def test_l4_forged_cookie_is_refused_without_a_request(rehearsal: Rehearsal, case: str) -> None:
    """One lookup: the real cookie's. The forged one never gets that far."""
    bystanders = rehearsal.add_bystanders()
    result = run_l4(rehearsal, case=case)
    assert result.returncode == 0, result.stdout
    assert passed(result) == 1
    assert rehearsal.sequence == [*L4_SETUP, COOKIE_CERTS, LOOKUP, *L4_CLEANUP]
    assert rehearsal.google == bystanders


@pytest.mark.parametrize("case", L4_CASES)
def test_l4_notices_an_accepted_forgery(rehearsal: Rehearsal, case: str) -> None:
    """With the token checks off, the forged cookie reaches the lookup, where the guard
    stops it: the case fails, and nothing about the forged user is sent."""
    bystanders = rehearsal.add_bystanders()
    result = run_l4(rehearsal, "forgery-accepted", case)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert passed(result) == 0
    assert "BlockedError" in result.stdout
    assert rehearsal.sequence == [*L4_SETUP, LOOKUP, *L4_CLEANUP]
    assert rehearsal.google == bystanders


@pytest.mark.parametrize("number", L4_CALLS)
@pytest.mark.parametrize("kind", ["fail", "refuse", "lose"])
def test_l4_never_repeats_a_failed_call(rehearsal: Rehearsal, kind: str, number: int) -> None:
    """Each call in turn gets a 503, a 401, or is carried out without an answer."""
    bystanders = rehearsal.add_bystanders()
    result = run_l4(rehearsal, f"{kind}-call-{number}")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    in_test = number <= len(L4_TEST)
    if number < 3:  # sign-in wasn't sent, so there is nothing to clean
        expected = L4_TEST[:number]
    elif number == 3 and kind != "lose":  # no user: cleanup looks twice, then is sure
        expected = [*L4_TEST[:3], TOKEN, LOOKUP, LOOKUP]
    elif in_test:
        expected = L4_TEST[:number] + L4_CLEANUP
    else:
        expected = L4_ALL[:number]
    assert rehearsal.sequence == expected
    # -x: only the cases before the failed one have passed, and none runs after it.
    first_lookup = len(L4_SETUP) + 2
    assert passed(result) == min(max(number - first_lookup, 0), len(L4_CASES))
    assert ("NOT CLEAN" in result.stdout) == (not in_test)
    if in_test:
        assert rehearsal.google == bystanders
    else:
        refused = rehearsal.suite("-k", "test_l4_")  # nothing new before the cleanup
        assert refused.returncode == pytest.ExitCode.USAGE_ERROR
        assert not rehearsal.sequence
        finish(rehearsal, bystanders)


@pytest.mark.parametrize("number", L4_CALLS)
def test_l4_crash_is_finished_by_the_cleanup_command(rehearsal: Rehearsal, number: int) -> None:
    bystanders = rehearsal.add_bystanders()
    assert rehearsal.suite("-x", "-k", "test_l4_", faults=f"crash-call-{number}").returncode == 99
    created = 3 <= number < len(L4_TEST) + 3  # until the deletion
    assert len(rehearsal.google["users"]) == (2 if created else 1)
    finish(rehearsal, bystanders)


@pytest.mark.parametrize(
    ("fault", "again"),
    [
        ("certificates-not-cacheable", COOKIE_CERTS),
        # The cache library turns the 304 into the stored answer, so it isn't a failure.
        ("certificates-revalidated", COOKIE_CERTS + NOT_MODIFIED),
    ],
)
def test_l4_stays_within_its_limits_without_cached_certificates(
    rehearsal: Rehearsal, fault: str, again: str
) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l4(rehearsal, fault)
    assert result.returncode == 0, result.stdout
    assert passed(result) == len(L4_CASES)
    first, signed, unsigned = [COOKIE_CERTS, LOOKUP, again], [again, LOOKUP, again], [again, LOOKUP]
    cases = [*first, *signed, *unsigned, *unsigned]  # an unsigned cookie needs none
    assert rehearsal.sequence == [*L4_SETUP, *cases, *L4_CLEANUP]
    assert rehearsal.google == bystanders


# --- L5 sends nothing twice, and every change must take effect ------------------------

UPDATE = LOOKUP.replace(":lookup", ":update")
L5_CHANGES = {
    "revoked": [UPDATE],
    "disabled": [UPDATE, LOOKUP],  # firebase-admin reads the user back
    "deleted": [DELETE],
}
L5_CALLS = range(1, 38)


def l5_case(name: str, *, first: bool) -> list[str]:
    """One case. The first one also gets the two access tokens and the certificates."""
    if first:
        sign_in = [TOKEN, LOOKUP, SIGN_IN, TOKEN, CREATE_COOKIE]
        accepted = [COOKIE_CERTS, LOOKUP, CERTS, LOOKUP]
    else:
        sign_in = [LOOKUP, SIGN_IN, CREATE_COOKIE]
        accepted = [LOOKUP, LOOKUP]
    return [*sign_in, *accepted, *L5_CHANGES[name], LOOKUP, LOOKUP]


class L5Outcome:
    """What one broken call must lead to, worked out from the rules alone: a check stops
    at its first failure, cleanup only gives up on the record that failed."""

    def __init__(self, number: int = 0, *, carried_out: bool = False) -> None:
        self.sent: list[str] = []
        self.existing: set[str] = set()  # users left in Firebase
        self.unfinished: list[str] = []  # users left in the ledger
        self.passed = 0
        self._number, self._carried_out = number, carried_out
        self._recorded: list[str] = []
        self._confirmed: set[str] = set()
        if all(self._check(name, first=name == "revoked") for name in L5_CHANGES):
            assert self.passed == len(L5_CHANGES)
        self._clean()

    def _send(self, call: str, user: str) -> bool:
        self.sent.append(call)
        answered = len(self.sent) != self._number
        if answered or self._carried_out:
            if call == SIGN_IN:
                self.existing.add(user)
            elif call == DELETE:
                self.existing.discard(user)
        return answered

    def _check(self, user: str, *, first: bool) -> bool:
        for call in l5_case(user, first=first):
            if call == SIGN_IN:
                self._recorded.append(user)
            if not self._send(call, user):
                return False
            if call == SIGN_IN:
                self._confirmed.add(user)
        self.passed += 1
        return True

    def _clean(self) -> None:
        has_token = False
        for user in self._recorded:
            has_token = has_token or self._send(TOKEN, user)
            if not has_token or not self._clean_user(user):
                self.unfinished.append(user)

    def _clean_user(self, user: str) -> bool:
        if not self._send(LOOKUP, user):
            return False
        if user in self.existing:
            return self._send(DELETE, user) and self._send(LOOKUP, user)
        return user in self._confirmed or self._send(LOOKUP, user)  # looks twice if unsure


def users_of_the_run(rehearsal: Rehearsal, bystanders: dict[str, Any]) -> set[str]:
    """Scenario names; also checks that everyone else is exactly as before."""
    google = rehearsal.google
    for uid, record in bystanders["users"].items():
        assert google["users"].pop(uid) == record
    assert google["documents"] == bystanders["documents"]
    return {uid.rpartition("-")[2] for uid in google["users"]}


def test_l5_makes_exactly_the_audited_calls(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_once(rehearsal, check="test_l5_", users=3)
    assert result.returncode == 0, result.stdout
    assert passed(result) == 3
    both = [LOOKUP, DELETE, LOOKUP]
    cleanup = [TOKEN, *both, *both, LOOKUP]  # the third user is already gone
    cases = [call for name in L5_CHANGES for call in l5_case(name, first=name == "revoked")]
    assert rehearsal.sequence == cases + cleanup == L5Outcome().sent
    assert len(rehearsal.sequence) == len(L5_CALLS) == 37
    assert rehearsal.google == bystanders


@pytest.mark.parametrize("name", list(L5_CHANGES))
def test_l5_each_case_can_run_alone(rehearsal: Rehearsal, name: str) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_once(rehearsal, check=f"test_l5_{name}")
    assert result.returncode == 0, result.stdout
    assert passed(result) == 1
    cleanup = [TOKEN, LOOKUP] if name == "deleted" else [TOKEN, LOOKUP, DELETE, LOOKUP]
    assert rehearsal.sequence == l5_case(name, first=True) + cleanup
    assert rehearsal.google == bystanders


@pytest.mark.parametrize(
    ("name", "fault"),
    [
        ("revoked", "revocation-ignored"),
        ("disabled", "disabling-ignored"),
        ("deleted", "first-deletion-ignored"),
    ],
)
def test_l5_notices_a_change_without_effect(rehearsal: Rehearsal, name: str, fault: str) -> None:
    """Firebase says yes but still accepts the user: the case fails at the next check."""
    bystanders = rehearsal.add_bystanders()
    result = run_once(rehearsal, fault, f"test_l5_{name}", deletions=2)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert passed(result) == 0
    cleanup = [TOKEN, LOOKUP, DELETE, LOOKUP]
    assert rehearsal.sequence == l5_case(name, first=True)[:-1] + cleanup
    assert rehearsal.google == bystanders


@pytest.mark.parametrize("number", L5_CALLS)
@pytest.mark.parametrize("kind", ["fail", "refuse", "drop", "lose"])
def test_l5_never_repeats_a_failed_call(rehearsal: Rehearsal, kind: str, number: int) -> None:
    """Each call in turn gets a 503, a 401, no connection, or is carried out unanswered."""
    bystanders = rehearsal.add_bystanders()
    expected = L5Outcome(number, carried_out=kind == "lose")
    # Three deletions, and a fourth when the check's own one failed and cleanup does it.
    deletions = expected.sent.count(DELETE)
    assert deletions <= 4 if number == 27 else deletions <= 3
    fault = f"{kind}-call-{number}"
    result = run_once(rehearsal, fault, "test_l5_", users=3, deletions=deletions)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert rehearsal.sequence == expected.sent
    assert passed(result) == expected.passed
    assert users_of_the_run(rehearsal, bystanders) == expected.existing
    assert ("NOT CLEAN" in result.stdout) == bool(expected.unfinished)
    reported = re.findall(r"users/live6b-[0-9a-f]{12}-([a-z]+): ", result.stdout)
    assert reported == expected.unfinished  # the exact users left, and no others
    if expected.unfinished:
        refused = rehearsal.suite("-k", "test_l5_")  # nothing new before the cleanup
        assert refused.returncode == pytest.ExitCode.USAGE_ERROR
        assert not rehearsal.sequence
        finish(rehearsal, bystanders, users=len(expected.unfinished))


@pytest.mark.parametrize("number", L5_CALLS)
def test_l5_crash_is_finished_by_the_cleanup_command(rehearsal: Rehearsal, number: int) -> None:
    bystanders = rehearsal.add_bystanders()
    assert rehearsal.suite("-x", "-k", "test_l5_", faults=f"crash-call-{number}").returncode == 99
    changes = [call for call in L5Outcome().sent[:number] if call in {SIGN_IN, DELETE}]
    existing = changes.count(SIGN_IN) - changes.count(DELETE)
    assert len(users_of_the_run(rehearsal, bystanders)) == existing
    finish(rehearsal, bystanders, users=3)


# --- L8 sends nothing twice, and cleanup never meets an unfinished write --------------

QUERY, COMMIT, READ = "RunQuery", "Commit", "BatchGetDocuments"
L8_SETUP = [TOKEN, QUERY]  # the app's readiness check
L8_TICKET = [COMMIT, COMMIT, TOKEN, READ]  # the token is for the suite's own connection
L8_RACE = [COMMIT] * 5
L8_CLEAN_ONE = [READ, COMMIT, READ]
L8_ALL = [*L8_SETUP, *L8_TICKET, *L8_RACE, TOKEN, *L8_CLEAN_ONE, *L8_CLEAN_ONE]
L8_CALLS = range(1, 19)
L8_BROKEN = [
    (kind, number)
    for number, call in enumerate(L8_ALL, 1)
    for kind in (("fail", "refuse", "drop", "lose") if call == TOKEN else ("fail", "abort", "lose"))
]


class L8Outcome:
    """What one broken call must lead to, worked out from the rules alone."""

    def __init__(self, number: int, *, carried_out: bool) -> None:
        self.sent: list[str] = []
        self.existing: set[str] = set()  # tickets left in Firestore
        self.unfinished: list[str] = []  # tickets left in the ledger
        self.passed = 0
        self._number, self._carried_out = number, carried_out
        self._planned: list[str] = []
        self._confirmed: set[str] = set()
        if all(self._send(call) for call in L8_SETUP) and self._ticket() and self._race():
            assert self.passed == 2
        self._clean()

    def _send(self, call: str, creates: str = "", deletes: str = "") -> bool:
        self.sent.append(call)
        answered = len(self.sent) != self._number
        if answered or self._carried_out:
            self.existing |= {creates} - {""}
            self.existing -= {deletes}
        return answered

    def _ticket(self) -> bool:
        self._planned.append("ticket")
        if not self._send(COMMIT, creates="ticket"):
            return False
        self._confirmed.add("ticket")
        if not all(self._send(call) for call in L8_TICKET[1:]):
            return False
        self.passed += 1
        return True

    def _race(self) -> bool:
        self._planned.append("race")
        # Once released, all five are sent, whatever happens to one of them.
        answers = [self._send(call, creates="race") for call in L8_RACE]
        self._confirmed.add("race")
        self.passed += all(answers)
        return all(answers)

    def _clean(self) -> None:
        has_token = False
        for ticket in self._planned:
            has_token = has_token or self._send(TOKEN)
            if not has_token or not self._clean_one(ticket):
                self.unfinished.append(ticket)

    def _clean_one(self, ticket: str) -> bool:
        if not self._send(READ):
            return False
        if ticket in self.existing:
            return self._send(COMMIT, deletes=ticket) and self._send(READ)
        return ticket in self._confirmed or self._send(READ)  # looks twice if unsure


def run_l8(
    rehearsal: Rehearsal, faults: str = "", check: str = "test_l8_", *, duplicates: bool = False
) -> subprocess.CompletedProcess[str]:
    result = rehearsal.suite("-x", "-k", check, faults=f"firestore-tokens,{faults}")
    check_l8(rehearsal, duplicates=duplicates)
    return result


def check_l8(rehearsal: Rehearsal, *, duplicates: bool = False, overlaps: bool = False) -> None:
    """True of every L8 run and every cleanup, however it ends."""
    seen = rehearsal.firestore
    assert set(rehearsal.retries) <= {0}
    assert set(seen["channel_retries"]) <= {0}
    assert (seen["overlaps"] > 0) == overlaps  # cleanup never met an unfinished write
    assert duplicates or len(set(seen["created"])) == len(seen["created"]) <= 2


def tickets_of_the_run(rehearsal: Rehearsal, bystanders: dict[str, Any]) -> set[str]:
    """Document IDs; also checks that everything else is exactly as before."""
    google = rehearsal.google
    assert google["users"] == bystanders["users"]
    for name, document in bystanders["documents"].items():
        assert google["documents"].pop(name) == document
    return {name.rpartition("/")[2] for name in google["documents"]}


def pending_tickets(rehearsal: Rehearsal) -> list[str]:
    return [x for ledger in pending_ledgers(rehearsal.ledgers) for x in ledger.pending("document")]


def finish_l8(rehearsal: Rehearsal, bystanders: dict[str, Any], tickets: int) -> None:
    cleaned = rehearsal.cleanup(faults="firestore-tokens")
    assert cleaned.returncode == 0, cleaned.stdout
    check_l8(rehearsal)
    assert rehearsal.calls <= Counter({TOKEN: 1, READ: 2 * tickets, COMMIT: tickets})
    assert rehearsal.google == bystanders
    assert not pending_tickets(rehearsal)


@pytest.mark.parametrize("_again", range(5))
def test_l8_makes_exactly_the_audited_calls(rehearsal: Rehearsal, _again: int) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l8(rehearsal)
    assert result.returncode == 0, result.stdout
    assert passed(result) == 2
    assert rehearsal.sequence == L8_ALL == L8Outcome(0, carried_out=False).sent
    assert len(L8_ALL) == len(L8_CALLS) == 18
    assert rehearsal.firestore["channel_retries"] == [0, 0, 0]  # app, suite, cleanup
    assert len(rehearsal.firestore["created"]) == 2
    assert rehearsal.google == bystanders


@pytest.mark.parametrize(
    ("check", "calls"), [("test_l8_ticket", L8_TICKET), ("test_l8_concurrent", L8_RACE)]
)
def test_l8_each_test_can_run_alone(rehearsal: Rehearsal, check: str, calls: list[str]) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l8(rehearsal, check=check)
    assert result.returncode == 0, result.stdout
    assert passed(result) == 1
    assert rehearsal.sequence == [*L8_SETUP, *calls, TOKEN, *L8_CLEAN_ONE]
    assert rehearsal.google == bystanders


@pytest.mark.parametrize(("kind", "number"), L8_BROKEN)
def test_l8_never_repeats_a_failed_call(rehearsal: Rehearsal, kind: str, number: int) -> None:
    """Calls 7 to 11 are the concurrent attempts: 7 is the winner, the others lose."""
    bystanders = rehearsal.add_bystanders()
    expected = L8Outcome(number, carried_out=kind == "lose")
    result = run_l8(rehearsal, f"{kind}-call-{number}")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert rehearsal.sequence == expected.sent
    assert passed(result) == expected.passed
    assert ("AttemptTimedOutError" in result.stdout) == (kind == "lose" and 7 <= number <= 11)
    left = tickets_of_the_run(rehearsal, bystanders)
    pending = pending_tickets(rehearsal)
    assert len(left) == len(expected.existing)
    assert len(pending) == len(expected.unfinished)
    assert left <= set(pending)  # nothing is left that the ledger calls clean
    assert ("NOT CLEAN" in result.stdout) == bool(pending)
    for document_id in pending:
        assert f"authTickets/{document_id}: " in result.stdout
    if pending:
        refused = rehearsal.suite("-k", "test_l8_")  # nothing new before the cleanup
        assert refused.returncode == pytest.ExitCode.USAGE_ERROR
        assert not rehearsal.sequence
        finish_l8(rehearsal, bystanders, len(pending))


@pytest.mark.parametrize("number", L8_CALLS)
def test_l8_crash_is_finished_by_the_cleanup_command(rehearsal: Rehearsal, number: int) -> None:
    bystanders = rehearsal.add_bystanders()
    faults = f"firestore-tokens,crash-call-{number}"
    assert rehearsal.suite("-x", "-k", "test_l8_", faults=faults).returncode == 99
    left, pending = tickets_of_the_run(rehearsal, bystanders), pending_tickets(rehearsal)
    ticket, race = 3 <= number < 14, 7 <= number < 17  # created, and not yet deleted
    assert len(left) == ticket + race
    assert left <= set(pending)
    finish_l8(rehearsal, bystanders, len(pending)) if pending else None
    assert rehearsal.google == bystanders


@pytest.mark.parametrize(("fault", "line"), [("two-winners", "== 1"), ("losers-aborted", "- 1")])
def test_l8_accepts_nothing_but_one_winner(rehearsal: Rehearsal, fault: str, line: str) -> None:
    """Two winners break the rule; ABORTED is safe, but must be reported, not hidden."""
    bystanders = rehearsal.add_bystanders()
    result = run_l8(rehearsal, fault, "test_l8_concurrent", duplicates=fault == "two-winners")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    source = (REPO_ROOT / "tests_live" / "test_live_firestore.py").read_text("ascii").splitlines()
    (where,) = {int(n) for n in re.findall(r"test_live_firestore\.py:(\d+)", result.stdout)}
    assert source[where - 1].strip().startswith("assert results.count(")
    assert line in source[where - 1]
    assert rehearsal.sequence == [*L8_SETUP, *L8_RACE, TOKEN, *L8_CLEAN_ONE]
    assert rehearsal.google == bystanders


# --- L8: writes carried out after the caller gave up ----------------------------------


@pytest.mark.parametrize("number", [3, 4, 7, 11])
def test_l8_waits_for_a_late_write_before_cleanup(rehearsal: Rehearsal, number: int) -> None:
    """3 and 4: the first and second use of one ticket; 7 and 11: concurrent attempts.

    Without the wait, cleanup could delete a record that the late write then recreates.
    """
    bystanders = rehearsal.add_bystanders()
    result = run_l8(rehearsal, f"late-call-{number}")  # checks that nothing overlapped
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert ("AttemptTimedOutError" in result.stdout) == (number >= 7)
    checks = L8_ALL[:number] if number < 7 else L8_ALL[:11]
    cleanup = L8_CLEAN_ONE if number < 7 else [*L8_CLEAN_ONE, *L8_CLEAN_ONE]
    assert rehearsal.sequence == [*checks, TOKEN, *cleanup]
    assert ": clean" in result.stdout
    assert rehearsal.google == bystanders


def test_l8_known_limit_a_write_after_cleanup_is_missed(rehearsal: Rehearsal) -> None:
    """Not a feature: this documents what the 15-second wait can't cover."""
    bystanders = rehearsal.add_bystanders()
    result = rehearsal.suite("-x", "-k", "test_l8_", faults="firestore-tokens,too-late-call-3")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    check_l8(rehearsal, overlaps=True)
    assert ": clean" in result.stdout
    (left,) = tickets_of_the_run(rehearsal, bystanders)
    assert not pending_tickets(rehearsal)  # so the cleanup command doesn't look for it
    (ledger,) = rehearsal.ledgers.glob("*.jsonl")
    assert left in ledger.read_text(encoding="ascii")  # but its ID can still be looked up


# --- L8: records that cleanup must not delete -----------------------------------------


def test_l8_cleanup_leaves_a_record_of_someone_else(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l8(rehearsal, "foreign-call-13")  # cleanup's read of the first ticket
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert "belongs to someone else; not deleted" in result.stdout
    assert rehearsal.sequence == [*L8_ALL[:13], *L8_CLEAN_ONE]  # the other one is deleted
    left = tickets_of_the_run(rehearsal, bystanders)
    assert left == set(pending_tickets(rehearsal))
    assert len(left) == 1
    again = rehearsal.cleanup(faults="firestore-tokens")
    assert again.returncode == 1
    assert rehearsal.sequence == [TOKEN, READ]  # still not deleted
    assert tickets_of_the_run(rehearsal, bystanders) == left


def test_l8_cleanup_deletes_only_the_version_it_read(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l8(rehearsal, "changed-call-13")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert rehearsal.sequence == [*L8_ALL[:14], *L8_CLEAN_ONE]  # the deletion was refused
    assert tickets_of_the_run(rehearsal, bystanders) == set(pending_tickets(rehearsal))
    finish_l8(rehearsal, bystanders, 1)


# --- L9 sends nothing twice, and cleans up the user and the record independently ------

L9_CHECK = [
    *[TOKEN, LOOKUP, SIGN_IN],  # the suite's user connection
    *[TOKEN, CREATE_COOKIE],  # the suite's copy of the app's adapter
    *[COOKIE_CERTS, TOKEN, LOOKUP],  # the app: GET /me
    *[LOOKUP, UPDATE],  # logout: the session check, then the revocation
    LOOKUP,  # GET /me again, now refused
    *[TOKEN, COMMIT, COMMIT],  # the ticket, used twice
]
L9_CLEAN_USER = [TOKEN, LOOKUP, DELETE, LOOKUP]
L9_CLEAN_RECORD = [TOKEN, READ, COMMIT, READ]  # over a connection of its own
L9_ALL = [*L9_CHECK, *L9_CLEAN_USER, *L9_CLEAN_RECORD]
L9_CALLS = range(1, 23)
L9_BROKEN = [
    (kind, number)
    for number, call in enumerate(L9_ALL, 1)
    for kind in (
        ("fail", "abort", "lose") if call in {COMMIT, READ} else ("fail", "refuse", "drop", "lose")
    )
]


class L9Outcome:
    """What one broken call must lead to, worked out from the rules alone."""

    def __init__(self, number: int, *, carried_out: bool) -> None:
        self.sent: list[str] = []
        self.existing: set[str] = set()  # "user" and "document", left at Google
        self.unfinished: set[str] = set()  # the same, left in the ledger
        self._number, self._carried_out = number, carried_out
        self._recorded: set[str] = set()
        self._confirmed: set[str] = set()
        self.passed = self._check()
        if "user" in self._recorded:
            self._clean("user", [TOKEN, LOOKUP], DELETE)
        if "document" in self._recorded:
            self._clean("document", [TOKEN, READ], COMMIT)

    def _send(self, call: str, creates: str = "", deletes: str = "") -> bool:
        self.sent.append(call)
        answered = len(self.sent) != self._number
        if answered or self._carried_out:
            self.existing |= {creates} - {""}
            self.existing -= {deletes}
        if answered and creates:
            self._confirmed.add(creates)
        return answered

    def _check(self) -> bool:
        for position, call in enumerate(L9_CHECK, 1):
            creates = {SIGN_IN: "user", COMMIT: "document"}.get(call, "")
            if call == SIGN_IN:
                self._recorded.add("user")
            if position == 12:  # recorded before the app is asked to use the ticket
                self._recorded.add("document")
            if not self._send(call, creates):
                return False
        return True

    def _clean(self, resource: str, look: list[str], delete: str) -> None:
        done = all(self._send(call) for call in look)
        if done and resource in self.existing:
            done = self._send(delete, deletes=resource) and self._send(look[1])
        elif done and resource not in self._confirmed:
            done = self._send(look[1])  # looks twice if unsure
        if not done:
            self.unfinished.add(resource)


def run_l9(
    rehearsal: Rehearsal, faults: str = "", *, duplicates: bool = False
) -> subprocess.CompletedProcess[str]:
    result = rehearsal.suite("-x", "-k", "test_l9_", faults=f"firestore-tokens,{faults}")
    check_l9(rehearsal, duplicates=duplicates)
    return result


def check_l9(rehearsal: Rehearsal, *, duplicates: bool = False, overlaps: bool = False) -> None:
    """True of every L9 run and every cleanup, however it ends."""
    check_l8(rehearsal, duplicates=duplicates, overlaps=overlaps)
    for call in (SIGN_IN, CREATE_COOKIE, UPDATE):
        assert rehearsal.calls[call] <= 1


def left_of_the_run(rehearsal: Rehearsal, bystanders: dict[str, Any]) -> dict[str, set[str]]:
    """IDs by kind; also checks that everything else is exactly as before."""
    google = rehearsal.google
    for collection, records in bystanders.items():
        for name, record in records.items():
            assert google[collection].pop(name) == record
    return {
        "user": set(google["users"]),
        "document": {name.rpartition("/")[2] for name in google["documents"]},
    }


def pending_by_kind(rehearsal: Rehearsal) -> dict[str, set[str]]:
    ledgers = pending_ledgers(rehearsal.ledgers)
    return {
        "user": {x for ledger in ledgers for x in ledger.pending("user")},
        "document": {x for ledger in ledgers for x in ledger.pending("document")},
    }


def kinds(records: dict[str, set[str]]) -> set[str]:
    assert all(len(ids) <= 1 for ids in records.values())
    return {kind for kind, ids in records.items() if ids}


def finish_l9(rehearsal: Rehearsal, bystanders: dict[str, Any]) -> None:
    cleaned = rehearsal.cleanup(faults="firestore-tokens")
    assert cleaned.returncode == 0, cleaned.stdout
    check_l9(rehearsal)
    assert rehearsal.calls <= Counter({TOKEN: 2, LOOKUP: 2, DELETE: 1, READ: 2, COMMIT: 1})
    assert rehearsal.google == bystanders
    assert not kinds(pending_by_kind(rehearsal))


def test_l9_makes_exactly_the_audited_calls(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l9(rehearsal)
    assert result.returncode == 0, result.stdout
    assert passed(result) == 1
    assert rehearsal.sequence == L9_ALL == L9Outcome(0, carried_out=False).sent
    assert len(L9_ALL) == len(L9_CALLS) == 22
    assert rehearsal.firestore["channel_retries"] == [0, 0]  # the app, cleanup
    assert len(rehearsal.firestore["created"]) == 1
    assert rehearsal.google == bystanders


@pytest.mark.parametrize(("kind", "number"), L9_BROKEN)
def test_l9_never_repeats_a_failed_call(rehearsal: Rehearsal, kind: str, number: int) -> None:
    bystanders = rehearsal.add_bystanders()
    expected = L9Outcome(number, carried_out=kind == "lose")
    result = run_l9(rehearsal, f"{kind}-call-{number}")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert rehearsal.sequence == expected.sent
    assert passed(result) == expected.passed
    left, pending = left_of_the_run(rehearsal, bystanders), pending_by_kind(rehearsal)
    assert kinds(left) == expected.existing
    assert kinds(pending) == expected.unfinished
    for kind_of_record, ids in left.items():
        assert ids <= pending[kind_of_record]  # nothing is left that the ledger calls clean
    assert ("NOT CLEAN" in result.stdout) == bool(expected.unfinished)
    for record_id in pending["user"] | pending["document"]:
        assert f"/{record_id}: " in result.stdout  # the exact ID, for the console
    if expected.unfinished:
        refused = rehearsal.suite("-k", "test_l9_")  # nothing new before the cleanup
        assert refused.returncode == pytest.ExitCode.USAGE_ERROR
        assert not rehearsal.sequence
        finish_l9(rehearsal, bystanders)


@pytest.mark.parametrize("number", L9_CALLS)
def test_l9_crash_is_finished_by_the_cleanup_command(rehearsal: Rehearsal, number: int) -> None:
    bystanders = rehearsal.add_bystanders()
    faults = f"firestore-tokens,crash-call-{number}"
    assert rehearsal.suite("-x", "-k", "test_l9_", faults=faults).returncode == 99
    left, pending = left_of_the_run(rehearsal, bystanders), pending_by_kind(rehearsal)
    # Created, and not yet deleted.
    existing = {"user": 3 <= number < 17, "document": 13 <= number < 21}
    assert kinds(left) == {kind for kind, exists in existing.items() if exists}
    for kind, ids in left.items():
        assert ids <= pending[kind]
    finish_l9(rehearsal, bystanders)


@pytest.mark.parametrize(
    ("fault", "calls"),
    [
        ("revocation-ignored", 11),  # the old session still opens GET /me
        ("two-winners", 14),  # the ticket works a second time
    ],
)
def test_l9_notices_a_broken_logout(rehearsal: Rehearsal, fault: str, calls: int) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l9(rehearsal, fault, duplicates=fault == "two-winners")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert "AssertionError at test_live_app.py" in result.stdout
    record = L9_CLEAN_RECORD if calls == 14 else []  # no ticket was used before
    assert rehearsal.sequence == [*L9_CHECK[:calls], *L9_CLEAN_USER, *record]
    assert rehearsal.google == bystanders


@pytest.mark.parametrize("number", [13, 14])
def test_l9_waits_for_a_late_write_before_cleanup(rehearsal: Rehearsal, number: int) -> None:
    """The first or second use of the ticket is carried out after the app gave up on it."""
    bystanders = rehearsal.add_bystanders()
    result = run_l9(rehearsal, f"late-call-{number}")  # checks that nothing overlapped
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert rehearsal.sequence == [*L9_CHECK[:number], *L9_CLEAN_USER, *L9_CLEAN_RECORD]
    assert len(rehearsal.firestore["created"]) == 1  # not brought back
    assert ": clean" in result.stdout
    assert rehearsal.google == bystanders


@pytest.mark.parametrize("number", [13, 14])
def test_l9_known_limit_a_write_after_cleanup_is_missed(rehearsal: Rehearsal, number: int) -> None:
    """Not a feature: this documents what the 15-second wait can't cover."""
    bystanders = rehearsal.add_bystanders()
    faults = f"firestore-tokens,too-late-call-{number}"
    result = rehearsal.suite("-x", "-k", "test_l9_", faults=faults)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    check_l9(rehearsal, overlaps=True, duplicates=number == 14)  # deleted, then brought back
    assert ": clean" in result.stdout
    left = left_of_the_run(rehearsal, bystanders)
    assert kinds(left) == {"document"}  # never the user
    assert not kinds(pending_by_kind(rehearsal))
    (ledger,) = rehearsal.ledgers.glob("*.jsonl")
    (document_id,) = left["document"]
    assert document_id in ledger.read_text(encoding="ascii")  # it can still be looked up


def test_l9_cleanup_leaves_a_record_of_someone_else(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l9(rehearsal, "foreign-call-20")  # cleanup's read of the record
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert "belongs to someone else; not deleted" in result.stdout
    assert rehearsal.sequence == L9_ALL[:20]
    left = left_of_the_run(rehearsal, bystanders)
    assert kinds(left) == {"document"}  # the user was deleted all the same
    assert left == pending_by_kind(rehearsal)
    again = rehearsal.cleanup(faults="firestore-tokens")
    assert again.returncode == 1
    assert rehearsal.sequence == [TOKEN, READ]  # still not deleted
    assert left_of_the_run(rehearsal, bystanders) == left


def test_l9_cleanup_deletes_only_the_version_it_read(rehearsal: Rehearsal) -> None:
    bystanders = rehearsal.add_bystanders()
    result = run_l9(rehearsal, "changed-call-20")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert rehearsal.sequence == L9_ALL[:21]  # the deletion was refused
    left = left_of_the_run(rehearsal, bystanders)
    assert kinds(left) == {"document"}
    assert left == pending_by_kind(rehearsal)
    finish_l9(rehearsal, bystanders)


# --- failures the checks must notice --------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "check"),
    [("two-winners", "l8"), ("losers-aborted", "l8_concurrent"), ("revocation-ignored", "l5")],
)
def test_wrong_behaviour_fails_the_check_and_is_cleaned(
    rehearsal: Rehearsal, fault: str, check: str
) -> None:
    result = rehearsal.suite("-k", check, faults=fault)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert "details withheld" in result.stdout
    assert rehearsal.is_empty


# --- partial failures -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "check"), [("sign-in-answer-lost", "l2"), ("commit-answer-lost", "l8")]
)
def test_lost_answer_is_still_cleaned(rehearsal: Rehearsal, fault: str, check: str) -> None:
    result = rehearsal.suite("-x", "-k", check, faults=fault)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert ": clean" in result.stdout
    assert rehearsal.is_empty


@pytest.mark.parametrize(
    ("fault", "check", "kind"),
    [("crash-after-sign-in", "l2", "users"), ("crash-after-commit", "l8", "documents")],
)
def test_crash_is_finished_by_the_cleanup_command(
    rehearsal: Rehearsal, fault: str, check: str, kind: str
) -> None:
    bystanders = rehearsal.add_bystanders()
    assert rehearsal.suite("-k", check, faults=fault).returncode == 99
    assert len(rehearsal.google[kind]) == 2

    refused = rehearsal.suite("-k", "l5")
    assert refused.returncode == pytest.ExitCode.USAGE_ERROR
    assert "an earlier run is not cleaned up" in refused.stderr

    cleaned = rehearsal.cleanup()
    assert cleaned.returncode == 0, cleaned.stdout
    assert rehearsal.google == bystanders
    assert rehearsal.suite("-k", check).returncode == 0


@pytest.mark.parametrize(
    ("fault", "check", "kind"),
    [("delete-user-fails", "l9", "users"), ("delete-document-fails", "l9", "documents")],
)
def test_failed_deletion_is_reported_and_replayed(
    rehearsal: Rehearsal, fault: str, check: str, kind: str
) -> None:
    result = rehearsal.suite("-k", check, faults=fault)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    assert "NOT CLEAN" in result.stdout
    (left,) = rehearsal.google[kind]
    assert left.rpartition("/")[2] in result.stdout  # the exact ID, for the console
    other = "documents" if kind == "users" else "users"
    assert not rehearsal.google[other]  # one failure didn't stop the other deletion

    again = rehearsal.cleanup(faults=fault)
    assert again.returncode == 1
    assert "NOT CLEAN" in again.stdout
    assert rehearsal.cleanup().returncode == 0
    assert rehearsal.is_empty


def test_one_failed_deletion_does_not_stop_the_next_user(rehearsal: Rehearsal) -> None:
    # The first deletion is the L5 check's own; the second is the first one in cleanup.
    result = rehearsal.suite("-k", "l5", faults="second-user-delete-fails")
    assert "NOT CLEAN" in result.stdout
    assert len(rehearsal.google["users"]) == 1
    assert rehearsal.cleanup().returncode == 0
    assert rehearsal.is_empty


# --- the cleanup command has the same gate --------------------------------------------


def test_cleanup_command_needs_the_write_opt_in(rehearsal: Rehearsal) -> None:
    result = rehearsal.start("cleanup")
    assert result.returncode == 2
    assert _gate.ALLOW_WRITES in result.stdout


def test_damaged_ledger_stops_everything(rehearsal: Rehearsal) -> None:
    (rehearsal.ledgers / "live6b-0123456789ab.jsonl").write_text("not json\n", encoding="ascii")
    assert "damaged" in rehearsal.suite("-k", "l2").stderr
    cleaned = rehearsal.cleanup()
    assert cleaned.returncode == 2
    assert "damaged" in cleaned.stdout
    assert rehearsal.is_empty
