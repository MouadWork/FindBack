"""Scam signals found without any AI, so the chat check works on every server.

Fixed word patterns (English and French) for the requests a real finder or owner has no
reason to make: money before a meeting, gift cards, codes, bank details, another chat app.
A pattern can miss a scam and can mark an innocent message, so a signal is a reason to be
careful, never a verdict, and no signal never means "safe".

``masked`` removes contact details and numbers from a message before a cloud AI may read
it, and only with the reader's consent for that one check.
"""

import re
from collections.abc import Iterable
from typing import Final

_RULES: Final[tuple[tuple[str, str], ...]] = (
    (
        "Asks for money, a fee or a deposit",
        r"\b(?:send|pay|transfer|wire|deposit|envoye[rz]?|paye[rz]?|vire[rz]?)\b[^.!?\n]{0,40}"
        r"(?:\b(?:money|cash|fee|fees|deposit|reward|dollars?|euros?|dirhams?|mad|dh|usd|eur|"
        r"argent|frais|caution|acompte)\b|[$€£]\s?\d|\d+\s?[$€£])"
        r"|\b(?:western union|moneygram|cash ?plus|wafacash|crypto|bitcoin|usdt)\b"
        r"|\b(?:reward|security|release|shipping|delivery) (?:fee|deposit)\b",
    ),
    (
        "Mentions gift cards or prepaid codes",
        r"\b(?:gift ?cards?|carte[s]? cadeau[x]?|steam cards?|itunes|google play cards?|"
        r"paysafecard|recharge code)\b",
    ),
    (
        "Asks for a verification code or a password",
        r"\b(?:send|give|share|tell|forward|envoye[rz]?|donne[rz]?)\b[^.!?\n]{0,40}"
        r"\b(?:code|otp|password|pin|mot de passe)\b"
        r"|\b(?:sms|verification|whatsapp|one[- ]time) code\b|\bcode (?:sms|de v[ée]rification)\b",
    ),
    (
        "Asks for bank or card details",
        r"\b(?:card number|bank (?:account|details|card)|account number|credit card|iban|cvv|cvc|"
        r"rib|num[ée]ro de (?:carte|compte)|carte bancaire)\b",
    ),
    (
        "Tries to move the conversation to another app",
        r"\b(?:text|message|contact|write|add|call|[ée]cri[sv]\w*|contacte[rz]?|ajoute[rz]?)\b"
        r"[^.!?\n]{0,40}\b(?:whats ?app|telegram|signal|viber|instagram|snapchat)\b",
    ),
)
_COMPILED: Final = tuple((reason, re.compile(rule, re.IGNORECASE)) for reason, rule in _RULES)

_EMAIL: Final = re.compile(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+")
_LINK: Final = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_NUMBER: Final = re.compile(r"\+?\d(?:[\s().\-/]?\d){3,}")


def scam_signals(messages: Iterable[str]) -> list[str]:
    """The reasons found in ``messages``, each at most once, in a fixed order."""
    texts = list(messages)
    return [reason for reason, rule in _COMPILED if any(rule.search(text) for text in texts)]


def masked(text: str) -> str:
    """``text`` without e-mail addresses, links and numbers of four or more digits."""
    text = _EMAIL.sub("[email]", text)
    text = _LINK.sub("[link]", text)
    return _NUMBER.sub("[number]", text)
