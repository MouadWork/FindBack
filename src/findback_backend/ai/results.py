"""AI result types that are not API responses, and the parse error."""

from dataclasses import dataclass

from findback_contracts.enums import InferenceSource


class AIParseError(ValueError):
    """A model reply could not be used. Callers apply the task's documented fallback."""


@dataclass(frozen=True)
class SensitiveCheckResult:
    """Photo privacy check (LOCAL_ONLY). Feeds the signed check token in Phase 7."""

    has_sensitive_data: bool
    is_id_or_bank_card: bool
    detected_items: tuple[str, ...]
    advice: str
    source: InferenceSource | None
    model: str | None = None
    latency_ms: int | None = None
