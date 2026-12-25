"""Fill the LOCAL demo backend with clearly labelled demonstration items.

    python scripts/seed_demo_data.py [--api http://localhost:8000] [--origin PUBLIC_ADDRESS]

Safety:
* The API address must be loopback (localhost, 127.0.0.1 or ::1) over plain http.
* It signs in through the development sign-in route, which the backend mounts only in
  its ``dev``/``test`` profiles, against the Firebase Auth emulator and a ``demo-*``
  project. A production backend has no such route, so seeding stops there.
* Every item goes through the normal API (validation, authorization, idempotency).
  The demo accounts' names start with ``[Demo]``; the app shows a "Demo data" badge.

Standard library only, like every script (tests/architecture/test_import_boundaries.py).
"""

import argparse
import datetime
import http.cookies
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

API_PREFIX: Final = "/api/v1"
CLIENT_HEADERS: Final = {"X-FindBack-Client": "streamlit"}
SESSION_COOKIE: Final = "findback_session"
LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})
TIMEOUT_SECONDS: Final = 30


class SeedError(Exception):
    """Seeding was refused or failed. The message is safe to print."""


@dataclass(frozen=True)
class Reply:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)


# (method, url, headers, body) -> Reply. Replaced in tests; never follows redirects.
Send = Callable[[str, str, Mapping[str, str], bytes | None], Reply]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 303 is the answer we want (it carries the session cookie): never follow it."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _headers_of(message: Any) -> dict[str, str]:
    """Lower-case names; of several ``Set-Cookie`` headers only the session one is kept."""
    headers = {name.lower(): value for name, value in message.items()}
    for value in message.get_all("set-cookie") or []:
        if value.startswith(f"{SESSION_COOKIE}="):
            headers["set-cookie"] = value
    return headers


def http_send(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Reply:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)  # noqa: S310 (loopback http only, checked)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            return Reply(response.status, _headers_of(response.headers), response.read())
    except urllib.error.HTTPError as error:
        return Reply(error.code, _headers_of(error.headers), error.read())


@dataclass(frozen=True)
class DemoAccount:
    name: str
    email: str


@dataclass(frozen=True)
class DemoItem:
    account: int
    type: str
    title: str
    category: str
    color: str
    area: str
    days_ago: int
    description: str
    returned: bool = False
    questions: tuple[str, ...] = ()


ACCOUNTS: Final = (
    DemoAccount("[Demo] Sara (student)", "sara.demo@example.edu"),
    DemoAccount("[Demo] Campus help desk", "helpdesk.demo@example.edu"),
)

# fmt: off
ITEMS: Final = (
    DemoItem(0, "lost", "Black wireless earbuds", "electronics", "Black",
             "Main library, 2nd floor", 1, "Small black charging case with a scratch on the lid. "
             "Lost near the quiet study tables."),
    DemoItem(1, "found", "Wireless earbuds in a black case", "electronics", "Black",
             "Main library", 0, "Found on a desk on the second floor. Handed in to the help desk.",
             questions=("What does the case look like up close?",)),
    DemoItem(0, "lost", "Blue water bottle", "other", "Blue", "Sports centre", 3,
             "Steel bottle, 750 ml, with a sticker of a mountain."),
    DemoItem(1, "found", "Set of keys with a red keyring", "keys", "Silver",
             "Engineering building, entrance", 2, "Three keys and a red plastic keyring."),
    DemoItem(0, "lost", "Grey backpack", "bags", "Grey", "Cafeteria", 5,
             "Grey backpack with a laptop sleeve and a math textbook inside."),
    DemoItem(1, "found", "Calculus textbook", "books", "White", "Lecture hall B", 4,
             "Calculus, 8th edition, with handwritten notes in pencil."),
    DemoItem(0, "lost", "Silver wristwatch", "accessories", "Silver", "Gym changing rooms", 6,
             "Analogue watch with a metal strap."),
    DemoItem(1, "found", "Navy hoodie", "clothing", "Navy", "Student union", 1,
             "University hoodie, size M, left on a chair."),
    DemoItem(0, "lost", "Football boots", "sports", "Black and white", "Sports field", 8,
             "Pair of boots in a mesh bag, size 42."),
    DemoItem(1, "found", "Phone charger (USB-C)", "electronics", "White", "Computer lab 3", 2,
             "White USB-C charger with a long cable."),
    DemoItem(0, "lost", "Student notebook", "books", "Green", "Science building", 12,
             "Green spiral notebook with chemistry notes.", returned=True),
    DemoItem(1, "found", "Umbrella", "accessories", "Black", "Main entrance", 10,
             "Black folding umbrella.", returned=True),
)
# fmt: on


def check_api_url(value: str) -> str:
    url = value.strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in LOOPBACK_HOSTS or parts.path:
        raise SeedError(
            "Seeding is allowed only against a local backend, e.g. http://localhost:8000"
        )
    return url


class Seeder:
    def __init__(self, api_url: str, send: Send = http_send, origin: str | None = None) -> None:
        self._base = api_url + API_PREFIX
        # The address the backend knows itself by; another one behind a proxy (demo/start.sh).
        self._origin = origin or api_url
        self._send = send

    def sign_in(self, account: DemoAccount) -> str:
        """The development sign-in form, exactly as a browser posts it."""
        form = urllib.parse.urlencode({"display_name": account.name, "email": account.email})
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Origin": self._origin}
        reply = self._send("POST", f"{self._base}/auth/dev/login", headers, form.encode())
        if reply.status == 404:
            raise SeedError("This backend has no development sign-in: it is not a local demo.")
        cookie = http.cookies.SimpleCookie(reply.headers.get("set-cookie", ""))
        morsel = cookie.get(SESSION_COOKIE)
        if reply.status != 303 or morsel is None or not morsel.value:
            raise SeedError(f"Demo sign-in failed (HTTP {reply.status}).")
        return morsel.value

    def _call(self, method: str, path: str, session: str, body: object, **extra: str) -> Reply:
        headers = {
            "Authorization": f"Bearer {session}",
            "Content-Type": "application/json",
            **CLIENT_HEADERS,
            **extra,
        }
        return self._send(method, f"{self._base}{path}", headers, json.dumps(body).encode())

    def create(self, session: str, item: DemoItem, today: datetime.date) -> str:
        body = {
            "type": item.type,
            "title": item.title,
            "category": item.category,
            "color": item.color,
            "description": item.description,
            "campusArea": item.area,
            "date": (today - datetime.timedelta(days=item.days_ago)).isoformat(),
            "questions": list(item.questions),
        }
        reply = self._call(
            "POST", "/items", session, body, **{"Idempotency-Key": str(uuid.uuid4())}
        )
        if reply.status != 201:
            raise SeedError(f"Creating '{item.title}' failed (HTTP {reply.status}).")
        return str(reply.json()["id"])

    def mark_returned(self, session: str, item_id: str) -> None:
        current = self._send("GET", f"{self._base}/items/{item_id}", {}, None).json()
        fields = ("title", "category", "color", "description", "campusArea", "date", "questions")
        body = {name: current[name] for name in fields} | {"status": "returned"}
        reply = self._call("PUT", f"/items/{item_id}", session, body)
        if reply.status != 200:
            raise SeedError(f"Marking '{current['title']}' returned failed (HTTP {reply.status}).")

    def seed(self, today: datetime.date) -> int:
        sessions = [self.sign_in(account) for account in ACCOUNTS]
        for item in ITEMS:
            session = sessions[item.account]
            item_id = self.create(session, item, today)
            if item.returned:
                self.mark_returned(session, item_id)
        return len(ITEMS)


def main(argv: Sequence[str] | None = None, send: Send = http_send) -> int:
    parser = argparse.ArgumentParser(description="Seed the LOCAL demo backend.")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--origin", help="FINDBACK_BACKEND_PUBLIC_URL, if it is not --api")
    args = parser.parse_args(argv)
    try:
        seeder = Seeder(check_api_url(args.api), send, args.origin)
        count = seeder.seed(datetime.date.today())
    except SeedError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    except OSError:
        print(
            "The backend cannot be reached. Start scripts/run_backend.ps1 first.", file=sys.stderr
        )
        return 1
    print(f"Created {count} demo items (labelled [Demo]).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
