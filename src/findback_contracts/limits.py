"""Validation limits.

Item, secret, claim, message and report limits are the ones enforced by the original
``firestore.rules``. Questions and answers use the stricter D5 limits from
architecture section 7.2. Lengths are counted in Unicode code points after trimming.
"""

from typing import Final

# Items (original rules)
OWNER_NAME_MIN: Final = 1
OWNER_NAME_MAX: Final = 80
TITLE_MIN: Final = 3
TITLE_MAX: Final = 120
COLOR_MIN: Final = 1
COLOR_MAX: Final = 40
DESCRIPTION_MIN: Final = 5
DESCRIPTION_MAX: Final = 1500
CAMPUS_AREA_MIN: Final = 2
CAMPUS_AREA_MAX: Final = 100
DATE_LENGTH: Final = 10  # YYYY-MM-DD

# Questions on an item (D5: stricter than the original, which only capped the count)
QUESTIONS_MAX: Final = 5
QUESTION_MIN: Final = 3
QUESTION_MAX: Final = 200

# Thumbnails (original rules; produced only by the backend redaction pipeline)
THUMBNAIL_MAX_CHARS: Final = 350_000
THUMBNAIL_PREFIXES: Final = ("data:image/jpeg;base64,", "data:image/png;base64,")

# Photo uploads (architecture section 8.4)
PHOTO_MAX_BYTES: Final = 10 * 1024 * 1024
PHOTO_MAX_PIXELS: Final = 50_000_000
PHOTO_REGIONS_MAX: Final = 50

# Item secrets (original rules)
SECRET_MAX: Final = 2000

# Claims (original rules, answers per D5)
CLAIM_ITEM_TITLE_MIN: Final = 1
CLAIM_ITEM_TITLE_MAX: Final = 120
CLAIMANT_NAME_MIN: Final = 1
CLAIMANT_NAME_MAX: Final = 80
ANSWERS_MAX: Final = 5
ANSWER_MIN: Final = 1
ANSWER_MAX: Final = 500

# Chat messages (original rules and client)
MESSAGE_MIN: Final = 1
MESSAGE_MAX: Final = 1000
MESSAGES_PAGE_MAX: Final = 200

# Reports (original rules)
REPORT_TARGET_ID_MIN: Final = 1
REPORT_TARGET_ID_MAX: Final = 200
REPORT_REASON_MIN: Final = 5
REPORT_REASON_MAX: Final = 500

# Listing and matching (original client; architecture C4 and section 7.3)
ITEMS_LIST_MAX: Final = 100
MATCH_CANDIDATES_MAX: Final = 20

# AI endpoints (Phase 8)
SEARCH_QUERY_MAX: Final = 300
SCAM_CHECK_MESSAGES_MAX: Final = 10

# Idempotency keys (architecture section 7.4)
IDEMPOTENCY_KEY_MIN: Final = 16
IDEMPOTENCY_KEY_MAX: Final = 128

# Local object detection (architecture section 8.6, amendment Y1)
DETECTIONS_MAX: Final = 25
DETECTION_ID_MAX: Final = 8
DETECTION_LABEL_MAX: Final = 40
DETECTION_MODEL_NAME_MAX: Final = 80
DETECTION_CHECKSUM_LENGTH: Final = 12  # leading hex digits of the model's SHA-256
