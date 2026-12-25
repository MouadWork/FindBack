"""Route inventory and per-environment router mounting (architecture sections 3.3 and 4).

Every route must be either declared public in the router registry or reject
unauthenticated requests with 401. Dev-only routers must not exist in production.
Public routes are declared by method and path (decision P5-5).
"""

import re
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

from findback_backend.api.rate_limit import limit_ai_requests, limit_writes
from findback_backend.api.registry import (
    API_PREFIX,
    ROUTER_SPECS,
    RouterSpec,
    mount_routers,
    public_routes,
)
from findback_backend.main import DOCS_PATH, OPENAPI_PATH, create_app
from findback_backend.settings import EMULATOR_PROFILES, Environment
from tests._factories import settings_for

DOCS_ROUTES = frozenset({DOCS_PATH, OPENAPI_PATH})


@pytest.fixture(params=list(Environment), ids=lambda env: env.value)
def app(request: pytest.FixtureRequest) -> FastAPI:
    env: Environment = request.param
    if env in EMULATOR_PROFILES:
        request.getfixturevalue("emulator_env")
    return create_app(settings_for(env))


def _env(app: FastAPI) -> Environment:
    env: Environment = app.state.settings.env
    return env


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def _api_routes(app: FastAPI) -> dict[str, frozenset[str]]:
    """Full path -> HTTP methods of every API route, including those of included routers.

    FastAPI 0.166 keeps each included router as one lazy entry in ``app.routes``, so
    ``app.routes`` alone holds none of their ``APIRoute`` objects. ``iter_route_contexts``
    expands those entries into the routes that are actually served, with their prefixes.
    """
    routes: dict[str, frozenset[str]] = {}
    for context in iter_route_contexts(app.routes):
        if isinstance(context.original_route, APIRoute):
            assert context.path is not None
            routes[context.path] = routes.get(context.path, frozenset()) | frozenset(
                context.methods or ()
            )
    return routes


def _non_api_paths(app: FastAPI) -> set[str | None]:
    """Paths of every served route that is not an API route."""
    return {
        context.path
        for context in iter_route_contexts(app.routes)
        if not isinstance(context.original_route, APIRoute)
    }


def _non_public(app: FastAPI) -> list[tuple[str, str]]:
    public = public_routes(ROUTER_SPECS, _env(app))
    return [
        (method, path)
        for path, methods in _api_routes(app).items()
        for method in sorted(methods)
        if (method, path) not in public
    ]


def test_every_route_is_public_or_requires_authentication(app: FastAPI) -> None:
    api_routes = _api_routes(app)
    assert api_routes, "no API routes found: the route inventory would check nothing"
    protected = _non_public(app)
    assert protected
    with TestClient(app) as client:
        for method, path in protected:
            response = client.request(method, _concrete(path))
            assert response.status_code == 401, f"{method} {path} is not protected"
            assert response.json()["code"] == "unauthenticated"


def test_authentication_is_checked_before_the_body_is_parsed(app: FastAPI) -> None:
    """FastAPI decodes JSON before dependencies run; ApiRoute must answer 401 first (P5-4)."""
    with TestClient(app) as client:
        for method, path in _non_public(app):
            for body in ('{"broken": ', '{"unknownField": 1}', "[]"):
                response = client.request(
                    method,
                    _concrete(path),
                    content=body,
                    headers={"content-type": "application/json"},
                )
                assert response.status_code == 401, f"{method} {path} parsed {body!r} first"


def test_any_bearer_token_is_refused_by_the_default_verifier(app: FastAPI) -> None:
    """Until Phase 6 no token is accepted, in any environment."""
    headers = {"Authorization": "Bearer anything", "X-FindBack-Client": "streamlit"}
    with TestClient(app) as client:
        for method, path in _non_public(app):
            response = client.request(method, _concrete(path), headers=headers)
            assert response.status_code == 401, f"{method} {path} accepted a token"


def test_every_api_route_is_under_the_api_prefix(app: FastAPI) -> None:
    api_routes = _api_routes(app)
    assert api_routes
    for path in api_routes:
        assert path.startswith(API_PREFIX + "/"), path


def test_only_documentation_routes_exist_outside_the_api(app: FastAPI) -> None:
    expected = set(DOCS_ROUTES) if _env(app) in EMULATOR_PROFILES else set()
    assert _non_api_paths(app) == expected


def test_declared_public_routes_exist(app: FastAPI) -> None:
    served = {(m, path) for path, methods in _api_routes(app).items() for m in methods}
    declared = public_routes(ROUTER_SPECS, _env(app))
    assert declared
    assert declared <= served


# The only public write: the dev login form (section 5.5, P6-7), which exists in
# dev/test only. Every other public route must be a GET.
DEV_ONLY_PUBLIC_WRITES = frozenset({("auth_dev", "POST", "/auth/dev/login")})


# Public POST requests that change nothing (section 7.1 and A2, approved for Phase 8): they
# carry a search text or start an AI ranking, and are rate limited. Nothing else is allowed.
PUBLIC_AI_QUERIES = frozenset(
    {
        ("search", "POST", "/search/intent"),
        ("matches", "POST", "/items/{item_id}/matches"),
    }
)


# The email account forms: nobody is signed in yet. They are accepted from the backend's own
# origin only (Origin guard) and have their own attempt limits (``EmailLimits``).
SIGN_IN_FORMS = frozenset(
    ("auth_email", "POST", path) for path in ("/auth/login", "/auth/register", "/auth/reset")
)


def test_writes_are_never_public() -> None:
    for spec in ROUTER_SPECS:
        for method, path in spec.public_routes:
            if (spec.name, method, path) in PUBLIC_AI_QUERIES | SIGN_IN_FORMS:
                continue
            if (spec.name, method, path) in DEV_ONLY_PUBLIC_WRITES:
                assert spec.environments == EMULATOR_PROFILES, spec.name
                continue
            assert method == "GET", f"{spec.name}: {method} {path} must not be public"


@pytest.mark.parametrize("env", [Environment.PREVIEW, Environment.PROD])
def test_no_other_public_write_exists_with_a_real_project(env: Environment) -> None:
    allowed = PUBLIC_AI_QUERIES | SIGN_IN_FORMS
    queries = {(method, API_PREFIX + path) for _, method, path in allowed}
    public = public_routes(ROUTER_SPECS, env)
    assert queries <= public
    assert all(method == "GET" for method, _ in public - queries)


AI_ROUTES = frozenset(
    {
        "/photos/check",
        "/photos/describe",
        "/search/intent",
        "/ai/ownership-questions",
        "/items/{item_id}/matches",
        "/chats/{chat_id}/scam-check",
    }
)


def test_exactly_the_ai_routes_are_rate_limited() -> None:
    limited = {
        route.path
        for spec in ROUTER_SPECS
        for route in spec.router.routes
        if isinstance(route, APIRoute)
        and any(sub.call is limit_ai_requests for sub in route.dependant.dependencies)
    }
    assert limited == AI_ROUTES


# RL-5: every signed-in write outside the AI routes. Logout and marking notifications read
# are left out on purpose: a limit must never stop someone signing out or clearing a badge.
WRITE_ROUTES = frozenset(
    {
        ("POST", "/items"),
        ("PUT", "/items/{item_id}"),
        ("DELETE", "/items/{item_id}"),
        ("PUT", "/items/{item_id}/secret"),
        ("POST", "/items/{item_id}/claims"),
        ("POST", "/claims/{claim_id}/decision"),
        ("POST", "/chats/{chat_id}/messages"),
        ("POST", "/chats/{chat_id}/block"),
        ("POST", "/chats/{chat_id}/return"),
        ("POST", "/reports"),
        ("POST", "/photos/redact"),
        ("POST", "/me/delete"),
    }
)


def test_exactly_the_writes_have_the_write_limit() -> None:
    limited = {
        (method, route.path)
        for spec in ROUTER_SPECS
        for route in spec.router.routes
        if isinstance(route, APIRoute)
        and any(sub.call is limit_writes for sub in route.dependant.dependencies)
        for method in route.methods or ()
    }
    assert limited == WRITE_ROUTES
    assert not {path for _, path in WRITE_ROUTES} & AI_ROUTES  # never counted twice


def test_dev_login_does_not_exist_in_production() -> None:
    prod_app = create_app(settings_for(Environment.PROD))
    paths = set(_api_routes(prod_app))
    assert not any("/auth/dev" in path for path in paths)
    with TestClient(prod_app) as client:
        assert client.get(f"{API_PREFIX}/auth/dev/login").status_code == 404
        assert client.post(f"{API_PREFIX}/auth/dev/login").status_code == 404


DIAGNOSTICS = f"{API_PREFIX}/diagnostics"


def test_diagnostics_do_not_exist_in_production() -> None:
    """D9: the route is absent from the production app, not merely refused."""
    prod_app = create_app(settings_for(Environment.PROD))
    assert not any("diagnostics" in path for path in _api_routes(prod_app))
    assert all(
        "diagnostics" not in path for _, path in public_routes(ROUTER_SPECS, Environment.PROD)
    )
    with TestClient(prod_app) as client:
        assert client.get(DIAGNOSTICS).status_code == 404
        assert client.get(DIAGNOSTICS, headers={"Authorization": "Bearer x"}).status_code == 404


def test_diagnostics_are_mounted_exactly_where_the_settings_enable_them() -> None:
    """``Settings.diagnostics_enabled`` is ``env in EMULATOR_PROFILES`` (test_settings)."""
    [spec] = [spec for spec in ROUTER_SPECS if spec.name == "diagnostics"]
    assert spec.environments == EMULATOR_PROFILES
    assert Environment.PROD not in spec.environments
    assert spec.public_routes == frozenset()  # sign-in required


def test_diagnostics_require_sign_in(app: FastAPI) -> None:
    if _env(app) not in EMULATOR_PROFILES:
        return  # not mounted at all (previous tests)
    assert DIAGNOSTICS in _api_routes(app)
    with TestClient(app) as client:
        response = client.get(DIAGNOSTICS)
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


def test_health_is_public_and_reveals_nothing(app: FastAPI) -> None:
    with TestClient(app) as client:
        response = client.get(f"{API_PREFIX}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_documentation_exists_with_the_emulators_only(app: FastAPI) -> None:
    expected = 200 if _env(app) in EMULATOR_PROFILES else 404
    with TestClient(app) as client:
        for path in DOCS_ROUTES:
            assert client.get(path).status_code == expected, path


def test_router_names_are_unique() -> None:
    names = [spec.name for spec in ROUTER_SPECS]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("env", list(Environment), ids=lambda env: env.value)
def test_dev_only_routers_are_not_mounted_with_a_real_project(env: Environment) -> None:
    dev_router = APIRouter()

    @dev_router.get("/dev-probe")
    def dev_probe() -> dict[str, str]:
        return {"probe": "ok"}

    spec = RouterSpec(
        name="dev-probe", router=dev_router, environments=frozenset(EMULATOR_PROFILES)
    )
    probe_app = FastAPI()
    mount_routers(probe_app, (spec,), env)
    paths = set(_api_routes(probe_app))
    if env in EMULATOR_PROFILES:
        assert paths == {f"{API_PREFIX}/dev-probe"}
    else:
        assert paths == set()


def test_create_app_without_settings_reads_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, emulator_env: dict[str, str]
) -> None:
    del emulator_env  # the fixture sets the process environment
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FINDBACK_ENV", "dev")
    monkeypatch.setenv("FINDBACK_FIREBASE_PROJECT_ID", "demo-findback-dev")
    app = create_app()
    assert _env(app) is Environment.DEV


def test_create_app_refuses_unsafe_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FINDBACK_ENV", "dev")
    monkeypatch.setenv("FINDBACK_FIREBASE_PROJECT_ID", "findback-campus-prod")
    with pytest.raises(ValueError, match="unsafe configuration refused"):
        create_app()
