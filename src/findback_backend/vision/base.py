"""The object detector interface (architecture section 8.6).

A detector is not an AI provider: it does not go through the AI router, but it follows
the LOCAL_ONLY rule. It runs on this machine's CPU and never sends an image anywhere.
"""

from abc import ABC, abstractmethod

from PIL import Image

from findback_contracts.detections import DetectionResult


class ObjectDetector(ABC):
    """Finds objects in an already decoded, resized image held in memory."""

    @abstractmethod
    def detect(self, image: Image.Image) -> DetectionResult:
        """Return what was found. Never raises for a bad model: reports ``unavailable``."""
