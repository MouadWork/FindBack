"""Rate limits of the AI endpoints (api/rate_limit.py)."""

import threading

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2

from findback_backend.api.actor import ApiRoute, CurrentActor
from findback_backend.api.errors import install_error_handlers
from findback_backend.api.rate_limit import (
    ADDRESS_DAY_LIMIT,
    ADDRESS_LIMIT,
    DAY_MS,
    USER_DAY_LIMIT,
    USER_LIMIT,
    WINDOW_MS,
    WRITE_LIMIT,
    WRITE_LIMITED,
    AiRateLimit,
    AiRateLimits,
    RateLimiter,
    address_key,
)
from findback_backend.auth.sessions import AuthUnavailableError
from findback_backend.domain.actor import Actor
from tests.fakes.actors import FakeVerifier, auth_headers

AMINE, SARA = Actor.create("u-amine", "Amine"), Actor.create("u-sara", "Sara")


class Ticks:
    def __init__(self) -> None:
        self.now = 5_000

    def monotonic_ms(self) -> int:
        return self.now


class OutageVerifier:
    def verify(self, token: str) -> Actor | None:
        raise AuthUnavailableError(f"certs for a token of {len(token)} characters")


def make_app(verifier: object, clock: Ticks) -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)
    app.state.verifier = verifier
    app.state.ai_rate_limits = AiRateLimits(clock)
    router = APIRouter(route_class=ApiRoute)

    @router.post("/open")
    def open_route(_limit: AiRateLimit) -> dict[str, str]:
        return {}

    @router.post("/mine")
    def mine(_actor: CurrentActor, _limit: AiRateLimit) -> dict[str, str]:
        return {}

    app.include_router(router)
    return app


def post(app: FastAPI, path: str, actor: Actor | None = None, ip: str = "203.0.113.7") -> Response:
    client = TestClient(app, client=(ip, 5000))
    response: Response = client.post(path, headers=auth_headers(actor) if actor else {})
    return response


def test_the_approved_limits() -> None:
    assert (USER_LIMIT, ADDRESS_LIMIT, WINDOW_MS) == (10, 5, 60_000)
    assert (USER_DAY_LIMIT, ADDRESS_DAY_LIMIT, DAY_MS) == (40, 60, 86_400_000)


def test_one_user_cannot_use_up_the_shared_allowance_of_a_day() -> None:
    clock = Ticks()
    app = make_app(FakeVerifier([AMINE, SARA]), clock)
    for _ in range(USER_DAY_LIMIT):
        assert post(app, "/mine", AMINE).status_code == 200
        clock.now += WINDOW_MS // USER_LIMIT
    refused = post(app, "/mine", AMINE)
    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert int(refused.headers["retry-after"]) > 80_000
    assert post(app, "/mine", SARA).status_code == 200
    clock.now += DAY_MS
    assert post(app, "/mine", AMINE).status_code == 200


def test_a_user_has_ten_requests_a_minute_over_all_ai_endpoints() -> None:
    clock = Ticks()
    app = make_app(FakeVerifier([AMINE, SARA]), clock)
    statuses = [post(app, path, AMINE).status_code for path in ("/open", "/mine") * 5]
    assert statuses == [200] * 10
    clock.now += 20_500
    refused = post(app, "/mine", AMINE, ip="198.51.100.1")  # another address does not help
    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert refused.headers["retry-after"] == "40"
    assert post(app, "/mine", SARA).status_code == 200
    clock.now += 39_500
    assert post(app, "/mine", AMINE).status_code == 200


def test_signed_out_callers_have_five_requests_a_minute_per_address() -> None:
    app = make_app(FakeVerifier([AMINE]), Ticks())
    assert [post(app, "/open").status_code for _ in range(6)] == [200] * 5 + [429]
    assert post(app, "/open", ip="203.0.113.8").status_code == 200
    assert post(app, "/open", AMINE).status_code == 200  # a signed-in user is unaffected


@pytest.mark.parametrize(
    "header", ["X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP", "True-Client-IP"]
)
def test_forwarded_headers_are_never_trusted(header: str) -> None:
    app = make_app(FakeVerifier([]), Ticks())
    client = TestClient(app, client=("203.0.113.7", 5000))
    statuses = [
        client.post("/open", headers={header: f"198.51.100.{n}"}).status_code for n in range(6)
    ]
    assert statuses == [200] * 5 + [429]


@pytest.mark.parametrize("verifier", [FakeVerifier([]), OutageVerifier()])
def test_a_token_that_proves_nothing_counts_as_signed_out(verifier: object) -> None:
    app = make_app(verifier, Ticks())
    assert [post(app, "/open", AMINE).status_code for _ in range(6)] == [200] * 5 + [429]


@pytest.mark.parametrize(
    ("client", "expected"),
    [
        (("203.0.113.7", 1), "203.0.113.7"),
        (("::ffff:203.0.113.7", 1), "203.0.113.7"),
        (("2001:db8:1:2:3:4:5:6", 1), "2001:db8:1:2::/64"),
        (("2001:db8:1:2:ffff::1", 1), "2001:db8:1:2::/64"),
        (("testclient", 1), "unknown"),
        (None, "unknown"),
    ],
)
def test_address_key(client: tuple[str, int] | None, expected: str) -> None:
    assert address_key(Request({"type": "http", "client": client})) == expected


def test_refused_requests_do_not_extend_the_wait() -> None:
    clock = Ticks()
    limiter = RateLimiter(1, clock)
    assert limiter.wait_ms("a") == 0
    clock.now += 30_000
    assert limiter.wait_ms("a") == 30_000
    clock.now += 29_999
    assert limiter.wait_ms("a") == 1
    clock.now += 1
    assert limiter.wait_ms("a") == 0


def test_a_full_table_refuses_new_keys_and_forgets_old_ones() -> None:
    clock = Ticks()
    limiter = RateLimiter(5, clock, max_keys=2)
    assert [limiter.wait_ms(key) for key in ("a", "b", "c")] == [0, 0, WINDOW_MS]
    clock.now += 30_000
    assert limiter.wait_ms("b") == 0
    clock.now += 30_000
    assert limiter.wait_ms("c") == 0  # "a" is forgotten
    assert set(limiter._accepted) == {"b", "c"}


def test_parallel_requests_never_exceed_the_limit() -> None:
    limiter = RateLimiter(10)
    waits: list[int] = []
    threads = [
        threading.Thread(target=lambda: waits.extend(limiter.wait_ms("a") for _ in range(20)))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert waits.count(0) == 10


# --- writes (RL-5) ---------------------------------------------------------------------


def make_write_app(clock: Ticks) -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)
    app.state.verifier = FakeVerifier([AMINE, SARA])
    app.state.write_rate_limits = RateLimiter(WRITE_LIMIT, clock)
    router = APIRouter(route_class=ApiRoute)

    @router.post("/write", dependencies=WRITE_LIMITED)
    def write(_actor: CurrentActor) -> dict[str, str]:
        return {}

    @router.post("/other-write", dependencies=WRITE_LIMITED)
    def other_write(_actor: CurrentActor) -> dict[str, str]:
        return {}

    app.include_router(router)
    return app


def test_the_write_limit() -> None:
    assert WRITE_LIMIT == 60


def test_a_user_has_sixty_writes_a_minute_over_all_write_endpoints() -> None:
    clock = Ticks()
    app = make_write_app(clock)
    statuses = [post(app, path, AMINE).status_code for path in ("/write", "/other-write") * 30]
    assert statuses == [200] * WRITE_LIMIT
    clock.now += 15_000
    refused = post(app, "/write", AMINE, ip="198.51.100.1")  # another address does not help
    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert refused.headers["retry-after"] == "45"
    assert post(app, "/write", SARA).status_code == 200  # each user has their own count
    clock.now += 45_000
    assert post(app, "/write", AMINE).status_code == 200


def test_a_signed_out_write_is_refused_before_it_is_counted() -> None:
    clock = Ticks()
    app = make_write_app(clock)
    assert post(app, "/write").status_code == 401
    limiter: RateLimiter = app.state.write_rate_limits
    assert [limiter.wait_ms(AMINE.uid) for _ in range(WRITE_LIMIT)] == [0] * WRITE_LIMIT
    assert post(app, "/write", AMINE).status_code == 429


def test_write_and_ai_limits_are_counted_apart() -> None:
    clock = Ticks()
    app = make_write_app(clock)
    app.state.ai_rate_limits = AiRateLimits(clock)
    ai_router = APIRouter(route_class=ApiRoute)

    @ai_router.post("/ai")
    def ai(_actor: CurrentActor, _limit: AiRateLimit) -> dict[str, str]:
        return {}

    app.include_router(ai_router)
    assert [post(app, "/ai", AMINE).status_code for _ in range(USER_LIMIT + 1)][-1] == 429
    assert post(app, "/write", AMINE).status_code == 200  # AI use leaves writes alone
    for _ in range(WRITE_LIMIT - 1):
        post(app, "/write", AMINE)
    assert post(app, "/write", AMINE).status_code == 429
    clock.now += WINDOW_MS
    assert post(app, "/ai", AMINE).status_code == 200
