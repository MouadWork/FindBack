"""Safety gate of the live suite: every reason to refuse is checked before any request.

Nothing here opens a connection. Messages name variables, never their values.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import SecretStr

OPT_IN = "FINDBACK_LIVE_6B"
CONFIRM_PROJECT = "FINDBACK_LIVE_CONFIRM_PROJECT"
ENV_FILE = "FINDBACK_LIVE_ENV_FILE"
# Separate opt-ins, on top of OPT_IN, so a run of L6/L7 can never do more than before.
ALLOW_READS = "FINDBACK_LIVE_ALLOW_READS"  # L1: two read-only requests
ALLOW_WRITES = "FINDBACK_LIVE_ALLOW_WRITES"  # L2-L5, L8, L9 and the cleanup command
LEDGER_DIR = "FINDBACK_LIVE_LEDGER_DIR"  # an existing folder outside the repository
# L1-L5, L8 and L9 accept this project only. It is fixed here on purpose: no
# configuration can point a check that writes at another Firebase project.
VERIFICATION_PROJECT = "findback-verification"

PROJECT_ID = "FINDBACK_LIVE_PROJECT_ID"
OAUTH_CLIENT_ID = "FINDBACK_LIVE_GOOGLE_OAUTH_CLIENT_ID"
KEY_FILE = "GOOGLE_APPLICATION_CREDENTIALS"
WEB_API_KEY = "FINDBACK_LIVE_FIREBASE_WEB_API_KEY"
OAUTH_CLIENT_SECRET = "FINDBACK_LIVE_GOOGLE_OAUTH_CLIENT_SECRET"  # noqa: S105 (a variable name)
REQUIRED = (PROJECT_ID, OAUTH_CLIENT_ID, KEY_FILE)
OPTIONAL = (WEB_API_KEY, OAUTH_CLIENT_SECRET)  # only L7 needs them

GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 (a public address)
GOOGLE_UNIVERSE = "googleapis.com"
PROXY_VARS = frozenset({"http_proxy", "https_proxy", "all_proxy", "grpc_proxy"})
SDK_LOGGING_VAR = "GOOGLE_SDK_PYTHON_LOGGING_SCOPE"  # would log tokens
FORBIDDEN_VARS = frozenset(
    {
        SDK_LOGGING_VAR,
        "GRPC_TRACE",  # can log request headers, which hold tokens
        # These change the endpoint, the project or the trusted certificates:
        "FIREBASE_CONFIG",
        "GOOGLE_API_USE_CLIENT_CERTIFICATE",
        "GOOGLE_API_USE_MTLS",
        "GOOGLE_API_USE_MTLS_ENDPOINT",
        "GOOGLE_CLOUD_ENABLE_DIRECT_PATH_XDS_OVER_INTERCONNECT",
        "GOOGLE_CLOUD_QUOTA_PROJECT",
        "GOOGLE_CLOUD_UNIVERSE_DOMAIN",
        "GOOGLE_SDK_EXPERIMENTAL_PYTHON_REGIONAL_ACCESS_BOUNDARY_LOOKUP_ENABLED",
        "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH",
    }
)


class LiveSuiteRefusedError(Exception):
    """The live suite must not run with this configuration."""


@dataclass(frozen=True)
class LiveConfig:
    project_id: str
    oauth_client_id: str
    key_file: Path
    web_api_key: SecretStr | None
    oauth_client_secret: SecretStr | None
    reads_allowed: bool = False  # set only by allow_verification_checks
    ledger_dir: Path | None = None  # set only when writing is allowed


def _read_env_file(path: Path) -> dict[str, str]:
    """Only the variables this suite knows; anything else in the file is ignored."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.strip().partition("=")
        if separator and name.strip() in REQUIRED + OPTIONAL and value.strip():
            values[name.strip()] = value.strip()
    return values


def _environment_problems(environ: Mapping[str, str], proxies: Mapping[str, str]) -> list[str]:
    problems = [
        f"{name} must not be set"
        for name in sorted(environ)
        if name.upper().endswith("_EMULATOR_HOST") or name.upper() in FORBIDDEN_VARS
    ]
    if proxies or any(name.lower() in PROXY_VARS for name in environ):
        problems.append("a proxy is configured")
    return problems


def _key_file_problems(path: Path, project_id: str, repo_root: Path) -> list[str]:
    if not path.is_file():
        return [f"{KEY_FILE} does not name a file"]
    if path.resolve().is_relative_to(repo_root.resolve()):
        return ["the service-account key is inside the repository"]
    try:
        info = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:  # includes undecodable text
        info = None
    if not isinstance(info, dict) or info.get("type") != "service_account":
        return ["the key file is not a service-account key"]
    problems: list[str] = []
    if info.get("project_id") != project_id:
        problems.append("the service-account key belongs to another project")
    if info.get("token_uri") != GOOGLE_TOKEN_URI:
        problems.append("the key file names another token endpoint")
    if info.get("universe_domain", GOOGLE_UNIVERSE) != GOOGLE_UNIVERSE:
        problems.append("the key file names another universe_domain")
    return problems


def load_live_config(
    environ: Mapping[str, str], repo_root: Path, *, proxies: Mapping[str, str]
) -> LiveConfig:
    """The validated configuration, or ``LiveSuiteRefusedError`` listing every problem."""
    if environ.get(OPT_IN) != "1":
        raise LiveSuiteRefusedError(f"live suite refused: set {OPT_IN}=1 to opt in")
    problems = _environment_problems(environ, proxies)
    values: dict[str, str] = {}
    env_file = Path(environ.get(ENV_FILE, ""))
    if not environ.get(ENV_FILE) or not env_file.is_file():
        problems.append(f"{ENV_FILE} does not name a file")
    elif env_file.resolve().is_relative_to(repo_root.resolve()):
        problems.append("the environment file is inside the repository")
    else:
        values = _read_env_file(env_file)
        problems += [f"{name} is missing or empty" for name in REQUIRED if name not in values]
    if PROJECT_ID in values:
        project_id = values[PROJECT_ID]
        if project_id.startswith("demo-"):
            problems.append(f"{PROJECT_ID} is an emulator project")
        if environ.get(CONFIRM_PROJECT) != project_id:
            problems.append(f"{CONFIRM_PROJECT} does not repeat the project ID")
        if KEY_FILE in values:
            problems += _key_file_problems(Path(values[KEY_FILE]), project_id, repo_root)
    if problems:
        raise LiveSuiteRefusedError("live suite refused: " + "; ".join(problems))
    api_key, client_secret = (
        SecretStr(values[name]) if name in values else None for name in OPTIONAL
    )
    return LiveConfig(
        project_id=values[PROJECT_ID],
        oauth_client_id=values[OAUTH_CLIENT_ID],
        key_file=Path(values[KEY_FILE]),
        web_api_key=api_key,
        oauth_client_secret=client_secret,
    )


def allow_verification_checks(
    config: LiveConfig, environ: Mapping[str, str], repo_root: Path
) -> LiveConfig:
    """``config`` plus what the extra opt-ins allow; unchanged when neither is set.

    Refuses an unclear opt-in, any project but ``VERIFICATION_PROJECT``, and writing
    without a ledger folder.
    """
    asked = {name: environ[name] for name in (ALLOW_READS, ALLOW_WRITES) if environ.get(name)}
    if not asked:
        return config
    problems = [f"{name} must be 1 or unset" for name, value in asked.items() if value != "1"]
    if config.project_id != VERIFICATION_PROJECT:
        problems.append("these checks run only against the verification project")
    ledger_dir: Path | None = None
    if ALLOW_WRITES in asked:
        ledger_dir = Path(environ.get(LEDGER_DIR, ""))
        if not environ.get(LEDGER_DIR) or not ledger_dir.is_dir():
            problems.append(f"{LEDGER_DIR} does not name an existing folder")
        elif ledger_dir.resolve().is_relative_to(repo_root.resolve()):
            problems.append("the ledger folder is inside the repository")
    if problems:
        raise LiveSuiteRefusedError("live suite refused: " + "; ".join(problems))
    return replace(config, reads_allowed=ALLOW_READS in asked, ledger_dir=ledger_dir)
