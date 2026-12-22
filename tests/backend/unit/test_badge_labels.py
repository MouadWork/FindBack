"""Inference badge labels (architecture section 8.2, decision P2-2).

The original tests checked "Processed on your device" and "Processed in the cloud".
Section 8.2 replaces that wording (an approved [CHANGE]), so the ported assertions
use the new labels.
"""

from findback_contracts.ai import INFERENCE_BADGE_LABELS
from findback_contracts.enums import InferenceSource


def test_original_formats_on_device_accurately() -> None:
    """Ported from src/lib/ai.test.ts: formatInferenceSourceLabel > formats ON_DEVICE
    accurately."""
    assert (
        INFERENCE_BADGE_LABELS[InferenceSource.LOCAL_SERVER]
        == "Processed on the FindBack server (local AI)"
    )


def test_original_formats_in_cloud_accurately() -> None:
    """Ported from src/lib/ai.test.ts: formatInferenceSourceLabel > formats IN_CLOUD
    accurately."""
    assert (
        INFERENCE_BADGE_LABELS[InferenceSource.CLOUD_GEMINI]
        == "Processed in the cloud by Google Gemini"
    )


def test_original_handles_undefined_safely() -> None:
    """Ported from src/lib/ai.test.ts: formatInferenceSourceLabel > handles undefined safely."""
    assert INFERENCE_BADGE_LABELS[None] == "Inference source unavailable"


def test_every_source_has_a_label_and_none_claims_on_device_processing() -> None:
    assert set(INFERENCE_BADGE_LABELS) == {*InferenceSource, None}
    assert not any("your device" in label for label in INFERENCE_BADGE_LABELS.values())


def test_label_table_is_read_only() -> None:
    assert not hasattr(INFERENCE_BADGE_LABELS, "__setitem__")
