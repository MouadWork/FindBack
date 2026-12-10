"""Route inventory and per-environment router mounting (architecture sections 3.3 and 4).

Every route must be either declared public in the router registry or reject
unauthenticated requests with 401. Dev-only routers must not exist in production.
"""

import re
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

from findback_backend.api.registry import (
    API_PREFIX,
    ROUTER_SPECS,
    RouterSpec,
    mount_routers,
    public_paths,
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


def test_every_route_is_public_or_requires_authentication(app: FastAPI) -> None:
    public = public_paths(ROUTER_SPECS, _env(app))
    api_routes = _api_routes(app)
    assert api_routes, "no API routes found: the route inventory would check nothing"
    with TestClient(app) as client:
        for path, methods in api_routes.items():
            if path in public:
                continue
            for method in sorted(methods):
                response = client.request(method, _concrete(path))
                assert response.status_code == 401, f"{method} {path} is not protected"


def test_every_api_route_is_under_the_api_prefix(app: FastAPI) -> None:
    api_routes = _api_routes(app)
    assert api_routes
    for path in api_routes:
        assert path.startswith(API_PREFIX + "/"), path


def test_only_documentation_routes_exist_outside_the_api(app: FastAPI) -> None:
    expected = set() if _env(app) is Environment.PROD else set(DOCS_ROUTES)
    assert _non_api_paths(app) == expected


def test_declared_public_paths_exist(app: FastAPI) -> None:
    assert public_paths(ROUTER_SPECS, _env(app)) <= set(_api_routes(app))


def test_health_is_public_and_reveals_nothing(app: FastAPI) -> None:
    with TestClient(app) as client:
        response = client.get(f"{API_PREFIX}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_documentation_is_disabled_in_production(app: FastAPI) -> None:
    expected = 404 if _env(app) is Environment.PROD else 200
    with TestClient(app) as client:
        for path in DOCS_ROUTES:
            assert client.get(path).status_code == expected, path


def test_router_names_are_unique() -> None:
    names = [spec.name for spec in ROUTER_SPECS]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("env", list(Environment), ids=lambda env: env.value)
def test_dev_only_routers_are_not_mounted_in_production(env: Environment) -> None:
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
    if env is Environment.PROD:
        assert paths == set()
    else:
        assert paths == {f"{API_PREFIX}/dev-probe"}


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
