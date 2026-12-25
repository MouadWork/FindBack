"""Tests for scripts/seed_demo_data.py: local-only seeding through the normal API."""

import datetime
import json
from collections.abc import Mapping
from email.message import Message

import pytest

from scripts import seed_demo_data as seed

TODAY = datetime.date(2026, 12, 15)
COOKIE = "findback_session=sess-{n}; HttpOnly; Path=/; SameSite=lax"


class FakeApi:
    """Answers like the dev backend; records every call."""

    def __init__(self, login_status: int = 303, cookie: bool = True) -> None:
        self.login_status = login_status
        self.cookie = cookie
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
        self.items: dict[str, dict[str, object]] = {}
        self.logins = 0

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> seed.Reply:
        self.calls.append((method, url, dict(headers), body))
        path = url.removeprefix("http://localhost:8000/api/v1")
        if path == "/auth/dev/login":
            self.logins += 1
            headers_out = {"set-cookie": COOKIE.format(n=self.logins)} if self.cookie else {}
            return seed.Reply(self.login_status, headers_out, b"")
        if method == "POST" and path == "/items":
            item_id = f"i{len(self.items)}"
            self.items[item_id] = json.loads(body or b"{}")
            return seed.Reply(201, {}, json.dumps({"id": item_id}).encode())
        if method == "GET":
            return seed.Reply(200, {}, json.dumps(self.items[path.split("/")[2]]).encode())
        if method == "PUT":
            return seed.Reply(200, {}, b"{}")
        return seed.Reply(500, {}, b"")


@pytest.mark.parametrize(
    "url",
    [
        "https://localhost:8000",
        "http://findback.example.edu",
        "http://10.0.0.5:8000",
        "http://localhost:8000/api",
    ],
)
def test_only_a_local_http_backend_can_be_seeded(url: str) -> None:
    with pytest.raises(seed.SeedError):
        seed.check_api_url(url)


@pytest.mark.parametrize(
    "url", ["http://localhost:8000/", "http://127.0.0.1:8000", "http://[::1]:8000"]
)
def test_loopback_addresses_are_accepted(url: str) -> None:
    assert seed.check_api_url(url) == url.rstrip("/")


def test_behind_a_proxy_the_sign_in_names_the_public_address() -> None:
    api = FakeApi()
    seed.Seeder("http://localhost:8000", api, "https://demo.example").seed(TODAY)
    logins = [call for call in api.calls if call[1].endswith("/auth/dev/login")]
    assert {(call[1].split("/api/")[0], call[2]["Origin"]) for call in logins} == {
        ("http://localhost:8000", "https://demo.example")
    }


def test_seeding_creates_every_labelled_item_through_the_api() -> None:
    api = FakeApi()
    assert seed.Seeder("http://localhost:8000", api).seed(TODAY) == len(seed.ITEMS)
    logins = [call for call in api.calls if call[1].endswith("/auth/dev/login")]
    assert [call[2]["Origin"] for call in logins] == ["http://localhost:8000"] * 2
    assert all(account.name.startswith("[Demo]") for account in seed.ACCOUNTS)
    creates = [call for call in api.calls if call[0] == "POST" and call[1].endswith("/items")]
    assert len(creates) == len(seed.ITEMS)
    for _, _, headers, _ in creates:
        assert headers["Authorization"].startswith("Bearer sess-")
        assert headers["X-FindBack-Client"] == "streamlit"
        assert len(headers["Idempotency-Key"]) == 36
    returned = [call for call in api.calls if call[0] == "PUT"]
    assert len(returned) == sum(item.returned for item in seed.ITEMS)
    assert all(json.loads(call[3] or b"")["status"] == "returned" for call in returned)
    assert api.items["i0"]["date"] == "2026-12-14"


def test_a_backend_without_dev_sign_in_is_refused() -> None:
    with pytest.raises(seed.SeedError, match="not a local demo"):
        seed.Seeder("http://localhost:8000", FakeApi(login_status=404)).seed(TODAY)


@pytest.mark.parametrize("api", [FakeApi(login_status=403), FakeApi(cookie=False)])
def test_a_failed_sign_in_stops_seeding(api: FakeApi) -> None:
    with pytest.raises(seed.SeedError, match="sign-in failed"):
        seed.Seeder("http://localhost:8000", api).seed(TODAY)
    assert not [call for call in api.calls if call[0] != "POST" or "/items" in call[1]]


def test_a_refused_item_stops_seeding() -> None:
    def refuse(
        _method: str, url: str, _headers: Mapping[str, str], _body: bytes | None
    ) -> seed.Reply:
        if url.endswith("/auth/dev/login"):
            return seed.Reply(303, {"set-cookie": COOKIE.format(n=1)}, b"")
        return seed.Reply(400, {}, b"{}")

    with pytest.raises(seed.SeedError, match="Creating"):
        seed.Seeder("http://localhost:8000", refuse).seed(TODAY)


def test_a_refused_status_change_stops_seeding() -> None:
    api = FakeApi()
    seeder = seed.Seeder("http://localhost:8000", api)
    session = seeder.sign_in(seed.ACCOUNTS[0])
    item_id = seeder.create(session, seed.ITEMS[0], TODAY)

    def refuse_put(
        method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> seed.Reply:
        return seed.Reply(403, {}, b"") if method == "PUT" else api(method, url, headers, body)

    with pytest.raises(seed.SeedError, match="returned failed"):
        seed.Seeder("http://localhost:8000", refuse_put).mark_returned(session, item_id)


def test_main_reports_success_and_refusals(capsys: pytest.CaptureFixture[str]) -> None:
    assert seed.main([], send=FakeApi()) == 0
    assert "Created 12 demo items" in capsys.readouterr().out
    assert seed.main(["--api", "http://example.com"], send=FakeApi()) == 1
    assert "only against a local backend" in capsys.readouterr().err


def test_main_explains_an_unreachable_backend(capsys: pytest.CaptureFixture[str]) -> None:
    def down(*_args: object) -> seed.Reply:
        raise ConnectionRefusedError

    assert seed.main([], send=down) == 1
    assert "cannot be reached" in capsys.readouterr().err


def test_only_the_session_cookie_header_is_kept() -> None:
    message = Message()
    message["Content-Type"] = "text/html"
    message["Set-Cookie"] = "other=1; Path=/"
    message["Set-Cookie"] = "findback_session=abc; HttpOnly"
    headers = seed._headers_of(message)
    assert headers["set-cookie"] == "findback_session=abc; HttpOnly"
    assert headers["content-type"] == "text/html"
