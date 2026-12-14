"""API-layer architecture rules (architecture sections 5.2, 5.3, 7.3; Phase 5 plan).

* Routers only translate HTTP: they never import repositories, policies, Firestore
  or Google libraries, so no business rule can be duplicated in a route.
* Every router uses ``ApiRoute`` (authentication before body parsing, P5-4).
* CORS is not configured, and the default verifier is the Firebase session verifier,
  which accepts raw ID tokens in ``test`` only (P6-3).
* Every policy rule ID is a dotted name that error responses never contain (S5).
"""

import ast
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from starlette.middleware.cors import CORSMiddleware

from findback_backend.api.actor import ApiRoute
from findback_backend.api.registry import ROUTER_SPECS
from findback_backend.auth.sessions import SessionVerifier
from findback_backend.main import create_app
from findback_backend.settings import EMULATOR_PROFILES, Environment
from tests._factories import settings_for
from tests._rule_ids import policy_rule_ids

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "src" / "findback_backend"
ROUTERS = BACKEND / "api" / "routers"
FORBIDDEN_IN_ROUTERS = (
    "findback_backend.repositories",
    "findback_backend.policies",
    "findback_backend.services",
    "google",
)


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_routers_never_reach_past_the_services() -> None:
    files = sorted(ROUTERS.glob("*.py"))
    assert len(files) >= 6
    for path in files:
        for module in _imports(path):
            assert not module.startswith(FORBIDDEN_IN_ROUTERS), f"{path.name} imports {module}"


def test_every_registered_router_uses_the_auth_first_route_class() -> None:
    for spec in ROUTER_SPECS:
        assert spec.router.route_class is ApiRoute, spec.name
        for route in spec.router.routes:
            assert isinstance(route, APIRoute)
            assert isinstance(route, ApiRoute), f"{spec.name}: {route.path}"


@pytest.mark.parametrize("env", list(Environment), ids=lambda env: env.value)
def test_cors_is_not_configured_and_the_session_verifier_is_the_default(
    env: Environment, request: pytest.FixtureRequest
) -> None:
    if env in EMULATOR_PROFILES:
        request.getfixturevalue("emulator_env")
    app = create_app(settings_for(env))
    names = {getattr(m.cls, "__name__", "") for m in app.user_middleware}
    assert CORSMiddleware.__name__ not in names
    assert isinstance(app.state.verifier, SessionVerifier)
    assert app.state.verifier.accepts_id_tokens is (env is Environment.TEST)


def test_rule_ids_are_found_by_the_leak_check() -> None:
    ids = policy_rule_ids()
    assert {"items.update.owner", "idempotency.key_reused", "messages.read.cursor"} <= ids
