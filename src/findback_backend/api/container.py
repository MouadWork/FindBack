"""The Phase 4 services for one app, built lazily on first use.

The Firestore client is created only when a request first needs a service, so an
app can start (and refuse unauthenticated requests) without reaching Firestore.
``build_client`` keeps its safety checks: loopback emulator and ``demo-*`` project
in dev/test, no emulator variable in prod.

AI providers come from the settings: Ollama (this machine) when a local model is named,
Gemini when an API key is set, neither otherwise. Tests pass fake providers.
"""

import threading
from collections.abc import Callable
from typing import Protocol

from google.cloud import firestore

from findback_backend.ai.limits import AICallPool, DailyCap
from findback_backend.ai.providers.gemini import GeminiProvider
from findback_backend.ai.providers.ollama import OllamaProvider
from findback_backend.ai.router import AIProviders, AIRouters
from findback_backend.domain.clock import Clock, SystemClock
from findback_backend.repositories.firestore_client import build_client
from findback_backend.security.tokens import TokenSigner
from findback_backend.services.account import AccountService
from findback_backend.services.auth_tickets import AuthTicketService, TicketConsumer
from findback_backend.services.chats import ChatService
from findback_backend.services.claims import ClaimService
from findback_backend.services.diagnostics import DiagnosticsService
from findback_backend.services.items import ItemService
from findback_backend.services.matches import MatchService
from findback_backend.services.notifications import NotificationService
from findback_backend.services.photos import PhotoService
from findback_backend.services.reports import ReportService
from findback_backend.services.safety import SafetyService
from findback_backend.services.search import SearchService
from findback_backend.settings import Settings
from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.factory import build_detector
from findback_backend.vision.null import NullDetector
from findback_contracts.ai import AiFeaturesResponse

READY_PROBE_COLLECTION = "items"
READY_PROBE_TIMEOUT_SECONDS = 2.0
SIGNING_KEY_ID = "k1"  # D7-1: a single key; no rotation setting yet


def token_signer_for(settings: Settings, clock: Clock | None = None) -> TokenSigner:
    """The signer over the configured key (P6-4; a random per-process key in dev/test)."""
    keys = {SIGNING_KEY_ID: settings.effective_token_signing_key}
    return TokenSigner(keys, SIGNING_KEY_ID, clock=clock)


class Services(Protocol):
    """What the routers use. Tests may provide their own implementation."""

    @property
    def items(self) -> ItemService: ...
    @property
    def claims(self) -> ClaimService: ...
    @property
    def chats(self) -> ChatService: ...
    @property
    def reports(self) -> ReportService: ...
    @property
    def notifications(self) -> NotificationService: ...
    @property
    def search(self) -> SearchService: ...
    @property
    def photos(self) -> PhotoService: ...
    @property
    def matches(self) -> MatchService: ...
    @property
    def safety(self) -> SafetyService: ...
    @property
    def auth_tickets(self) -> TicketConsumer: ...
    @property
    def diagnostics(self) -> DiagnosticsService: ...
    @property
    def account(self) -> AccountService: ...

    def ai_features(self) -> AiFeaturesResponse:
        """Which AI features work now. Never runs a model and never needs Firestore."""

    def ping(self) -> None:
        """Raise if Firestore cannot be reached (used by ``GET /ready``)."""


class _Built:
    def __init__(
        self,
        client: firestore.Client,
        clock: Clock,
        signer: TokenSigner,
        ai: AIRouters,
        detector: ObjectDetector,
    ) -> None:
        self.client = client
        self.items = ItemService(client, clock, signer, detector)
        self.claims = ClaimService(client, clock)
        self.chats = ChatService(client, clock)
        self.reports = ReportService(client, clock)
        self.notifications = NotificationService(client, clock)
        self.search = SearchService(client, ai)
        self.matches = MatchService(client, ai)
        self.safety = SafetyService(client, ai)
        self.auth_tickets = AuthTicketService(client, clock)
        self.account = AccountService(client, clock)


class ServiceContainer:
    """Builds the client and every service once, on first use, thread-safely.

    Whoever creates a container closes it. ``create_app`` closes only the container
    it creates itself, never one passed in.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        client_factory: Callable[[Settings], firestore.Client] = build_client,
        clock: Clock | None = None,
        token_signer: TokenSigner | None = None,
        ai_providers: AIProviders | None = None,
        detector: ObjectDetector | None = None,
    ) -> None:
        self._settings = settings
        # Built once: a model file is read, checksum-verified and loaded at most once.
        self._detector = detector if detector is not None else build_detector(settings)
        self._client_factory = client_factory
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._signer = token_signer or token_signer_for(settings, self._clock)
        self._ai_calls = AICallPool()
        # Providers built here are closed here; ones passed in belong to the caller.
        self._own_local: OllamaProvider | None = None
        if ai_providers is None:
            self._own_local = OllamaProvider.from_settings(settings)
            cloud = GeminiProvider.from_settings(settings)
            ai_providers = AIProviders(local=self._own_local, cloud=cloud)
        providers = ai_providers
        self._cloud_cap = DailyCap(settings.gemini_daily_cap, self._clock)
        self._ai = AIRouters(providers, self._ai_calls, self._cloud_cap)
        self._has_cloud_ai = providers.cloud is not None
        # A provider built from the settings has only the models named there.
        local, own = providers.local is not None, self._own_local is not None
        self._has_local_text = local and (not own or bool(settings.ollama_text_model))
        self._has_local_photo = local and (not own or bool(settings.ollama_vision_model))
        # Diagnostics (D9) learn only whether each provider exists, never the provider.
        self._diagnostics = DiagnosticsService(
            settings,
            local_ai_built=providers.local is not None,
            cloud_ai_built=providers.cloud is not None,
            ping=self.ping,
            detector=self._detector,
            local_ai_ready=None if providers.local is None else providers.local.ready,
        )
        self._photos = PhotoService(self._signer, self._ai, self._detector)
        self._lock = threading.Lock()
        self._built: _Built | None = None

    def _get(self) -> _Built:
        with self._lock:
            if self._built is None:
                self._built = _Built(
                    self._client_factory(self._settings),
                    self._clock,
                    self._signer,
                    self._ai,
                    self._detector,
                )
            return self._built

    @property
    def items(self) -> ItemService:
        return self._get().items

    @property
    def claims(self) -> ClaimService:
        return self._get().claims

    @property
    def chats(self) -> ChatService:
        return self._get().chats

    @property
    def reports(self) -> ReportService:
        return self._get().reports

    @property
    def notifications(self) -> NotificationService:
        return self._get().notifications

    @property
    def search(self) -> SearchService:
        return self._get().search

    @property
    def photos(self) -> PhotoService:
        """Never needs Firestore, so it does not build the client."""
        return self._photos

    @property
    def matches(self) -> MatchService:
        return self._get().matches

    @property
    def safety(self) -> SafetyService:
        return self._get().safety

    @property
    def auth_tickets(self) -> AuthTicketService:
        return self._get().auth_tickets

    @property
    def account(self) -> AccountService:
        return self._get().account

    @property
    def diagnostics(self) -> DiagnosticsService:
        """Builds the Firestore client only when a report is asked for."""
        return self._diagnostics

    def ai_features(self) -> AiFeaturesResponse:
        return AiFeaturesResponse(
            server_text_ai=self._has_local_text,
            server_photo_ai=self._has_local_photo,
            cloud_ai=self._has_cloud_ai,
            cloud_limit_reached=self._has_cloud_ai and self._cloud_cap.reached(),
            detection=not isinstance(self._detector, NullDetector),
        )

    def ping(self) -> None:
        """One read of at most one document, tried once, with a 2 s deadline.

        ``retry=None`` matters: the SDK's default retry for queries keeps retrying an
        unreachable Firestore for up to 300 s (audit M1), which would hold a worker
        thread for as long. Without it, an outage raises at once or after 2 s.
        """
        query = self._get().client.collection(READY_PROBE_COLLECTION).limit(1)
        list(query.stream(retry=None, timeout=READY_PROBE_TIMEOUT_SECONDS))

    def close(self) -> None:
        """Close the client. AI calls are over for good: later ones use their fallback."""
        self._ai_calls.close()
        if self._own_local is not None:
            self._own_local.close()
        with self._lock:
            if self._built is not None:
                self._built.client.close()  # type: ignore[no-untyped-call]  # untyped SDK
                self._built = None
