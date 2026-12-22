"""COCO class labels and their FindBack category hints (architecture section 8.6).

``COCO_LABELS`` lists the 80 COCO classes in the order YOLOX models number them, so a
class index maps to its label. ``COCO_CATEGORIES`` gives each label a FindBack category,
or ``None`` when the class is not something a student loses on campus (vehicles, animals,
food, furniture, appliances) or must never be reported (people).

COCO misses many belongings (keys, wallets, ID cards, earbuds, glasses, chargers,
jewellery; of clothing only ties), so the absence of a detection means nothing.
"""

from collections.abc import Iterable
from types import MappingProxyType
from typing import Final

from findback_contracts.detections import PERSON_LABEL, DetectedObject
from findback_contracts.enums import ItemCategory

_E = ItemCategory.ELECTRONICS
_B = ItemCategory.BAGS
_C = ItemCategory.CLOTHING
_K = ItemCategory.BOOKS
_A = ItemCategory.ACCESSORIES
_S = ItemCategory.SPORTS
_O = ItemCategory.OTHER

# Reviewed mapping, in COCO class order. None: no category hint is ever suggested.
_REVIEWED: Final[tuple[tuple[str, ItemCategory | None], ...]] = (
    (PERSON_LABEL, None),  # never stored or reported as an object
    ("bicycle", _O),
    ("car", None),
    ("motorcycle", None),
    ("airplane", None),
    ("bus", None),
    ("train", None),
    ("truck", None),
    ("boat", None),
    ("traffic light", None),
    ("fire hydrant", None),
    ("stop sign", None),
    ("parking meter", None),
    ("bench", None),
    ("bird", None),
    ("cat", None),
    ("dog", None),
    ("horse", None),
    ("sheep", None),
    ("cow", None),
    ("elephant", None),
    ("bear", None),
    ("zebra", None),
    ("giraffe", None),
    ("backpack", _B),
    ("umbrella", _A),
    ("handbag", _B),
    ("tie", _C),
    ("suitcase", _B),
    ("frisbee", _S),
    ("skis", _S),
    ("snowboard", _S),
    ("sports ball", _S),
    ("kite", _S),
    ("baseball bat", _S),
    ("baseball glove", _S),
    ("skateboard", _S),
    ("surfboard", _S),
    ("tennis racket", _S),
    ("bottle", _O),
    ("wine glass", None),
    ("cup", _O),
    ("fork", None),
    ("knife", None),
    ("spoon", None),
    ("bowl", None),
    ("banana", None),
    ("apple", None),
    ("sandwich", None),
    ("orange", None),
    ("broccoli", None),
    ("carrot", None),
    ("hot dog", None),
    ("pizza", None),
    ("donut", None),
    ("cake", None),
    ("chair", None),
    ("couch", None),
    ("potted plant", None),
    ("bed", None),
    ("dining table", None),
    ("toilet", None),
    ("tv", None),
    ("laptop", _E),
    ("mouse", _E),
    ("remote", _E),
    ("keyboard", _E),
    ("cell phone", _E),
    ("microwave", None),
    ("oven", None),
    ("toaster", None),
    ("sink", None),
    ("refrigerator", None),
    ("book", _K),
    ("clock", None),
    ("vase", None),
    ("scissors", _O),
    ("teddy bear", _O),
    ("hair drier", _E),
    ("toothbrush", _O),
)

COCO_LABELS: Final[tuple[str, ...]] = tuple(label for label, _ in _REVIEWED)
COCO_CATEGORIES: Final = MappingProxyType(dict(_REVIEWED))
# Labels that are dropped before anything is reported or stored.
NEVER_REPORTED: Final = frozenset({PERSON_LABEL})


def label_for_class(index: int) -> str:
    """The COCO label for a model's class index. Raises ``IndexError`` if out of range."""
    if not 0 <= index < len(COCO_LABELS):
        raise IndexError(f"no COCO class {index}")
    return COCO_LABELS[index]


def category_hint(label: str) -> ItemCategory | None:
    """The FindBack category a label suggests, or ``None``. Raises for unknown labels."""
    return COCO_CATEGORIES[label]


def suggest_category(objects: Iterable[DetectedObject]) -> ItemCategory | None:
    """The hint of the most confident object that has one; the first wins a tie."""
    best: DetectedObject | None = None
    for found in objects:
        if found.category_hint is not None and (best is None or found.confidence > best.confidence):
            best = found
    return None if best is None else best.category_hint
