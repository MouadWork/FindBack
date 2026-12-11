"""Static fallbacks, copied from the original ``src/lib/aiTasks.ts``."""

from typing import Final

STATIC_QUESTION_TEMPLATES: Final = (
    "What sticker, scratch, or unique mark is on the item?",
    "What exact item or note was inside it?",
    "Which exact room, table, or floor was it near?",
)

STATIC_CHAT_SAFETY_TIPS: Final = (
    'Never send money, gift cards, or a "reward deposit" before seeing your item in person.',
    "Never share SMS verification codes, passwords, or bank/card details.",
    "Meet during daylight in a public campus spot (e.g., Library front desk or Student Center).",
)
