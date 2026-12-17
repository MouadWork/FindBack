"""The object detector interface (architecture section 8.6).

A detector is not an AI provider: it does not go through the AI router, but it follows
the LOCAL_ONLY rule. It runs on this machine's CPU and never sends an image anywhere.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from PIL import Image

from findback_contracts.detections import DetectionBox, DetectionResult


@dataclass(frozen=True, slots=True)
class Inspection:
    """A detection result plus where people were seen.

    ``people`` never enters a ``DetectionResult``: person boxes may only become advisory
    blur suggestions on an original photo, and are never stored (section 8.6, privacy).
    """

    result: DetectionResult
    people: tuple[DetectionBox, ...] = ()


class ObjectDetector(ABC):
    """Finds objects in an already decoded, resized image held in memory."""

    @abstractmethod
    def detect(self, image: Image.Image) -> DetectionResult:
        """Return what was found. Never raises for a bad model: reports ``unavailable``."""

    def inspect(self, image: Image.Image) -> Inspection:
        """``detect`` plus person boxes. Detectors that cannot see people report none."""
        return Inspection(self.detect(image))
