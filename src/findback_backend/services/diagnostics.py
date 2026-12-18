"""Development diagnostics: what is reachable and what is switched on (decision D9).

Served by ``GET /diagnostics`` in dev and test only, to signed-in users. Everything is
read from configuration and from objects the app already built, plus one short
Firestore read (the ``/ready`` probe):

* no AI model is ever run. "Available" means built and ready: for the local provider,
  its server answered and lists every configured model (``LocalProvider.ready``);
* the detector is the one the app built at startup, and it is asked nothing: it never
  sees an image. (Until 2026-12-18 each report built a new one from the settings, reading,
  hashing and loading the 36 MB model again, about 320 ms per request; it could also
  disagree with the detector actually in use if the file changed after startup.)
* failures are reduced to a status. No exception text, key, project ID, host, model
  name or environment value leaves this module, and none is logged.
"""

import logging
from collections.abc import Callable

from findback_backend.settings import Settings
from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.null import NullDetector
from findback_contracts.enums import DetectorStatus, FirestoreStatus, ProviderStatus
from findback_contracts.ops import DiagnosticsResponse

logger = logging.getLogger("findback.diagnostics")


def provider_status(*, configured: bool, built: bool) -> ProviderStatus:
    if built:
        return ProviderStatus.AVAILABLE
    return ProviderStatus.UNAVAILABLE if configured else ProviderStatus.OFF


def local_ai_configured(settings: Settings) -> bool:
    """The conditions ``OllamaProvider.from_settings`` needs, without building it."""
    models = settings.ollama_text_model or settings.ollama_vision_model
    return settings.ai_providers_active and bool(models)


def cloud_ai_configured(settings: Settings) -> bool:
    """Active and a non-blank key is set. The key is only tested, never returned."""
    key = settings.gemini_api_key
    return settings.ai_providers_active and key is not None and bool(key.get_secret_value().strip())


def detector_status(detector: ObjectDetector) -> DetectorStatus:
    """The app's own detector, which is never run here."""
    if isinstance(detector, NullDetector):
        return DetectorStatus.UNAVAILABLE
    return DetectorStatus.AVAILABLE


class DiagnosticsService:
    """Builds the diagnostics report. ``ping`` raises if Firestore cannot be read."""

    def __init__(
        self,
        settings: Settings,
        *,
        local_ai_built: bool,
        cloud_ai_built: bool,
        ping: Callable[[], None],
        detector: ObjectDetector,
        local_ai_ready: Callable[[], bool] | None = None,
    ) -> None:
        self._settings = settings
        self._detector = detector
        self._local_ai_built = local_ai_built
        self._local_ai_ready = local_ai_ready
        self._cloud_ai_built = cloud_ai_built
        self._ping = ping

    def firestore_status(self) -> FirestoreStatus:
        try:
            self._ping()
        except Exception as exc:
            # Only the type: a driver message can name the project or the host.
            logger.warning("diagnostics: Firestore unreachable (%s)", type(exc).__name__)
            return FirestoreStatus.UNREACHABLE
        return FirestoreStatus.REACHABLE

    def local_ai_usable(self) -> bool:
        if not self._local_ai_built:
            return False
        return self._local_ai_ready is None or self._local_ai_ready()

    def report(self) -> DiagnosticsResponse:
        settings = self._settings
        return DiagnosticsResponse(
            firestore=self.firestore_status(),
            local_ai=provider_status(
                configured=local_ai_configured(settings), built=self.local_ai_usable()
            ),
            cloud_ai=provider_status(
                configured=cloud_ai_configured(settings), built=self._cloud_ai_built
            ),
            detection=detector_status(self._detector),
        )
