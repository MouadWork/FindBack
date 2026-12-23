"""Scam signals and masking without any AI (safety/scam_rules.py)."""

import pytest

from findback_backend.safety.scam_rules import masked, scam_signals

MONEY = "Asks for money, a fee or a deposit"
GIFT = "Mentions gift cards or prepaid codes"
CODE = "Asks for a verification code or a password"
BANK = "Asks for bank or card details"
APP = "Tries to move the conversation to another app"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Send me 20 euros first", MONEY),
        ("you must pay a small deposit before", MONEY),
        ("Envoyez les frais par virement", MONEY),
        ("use Western Union please", MONEY),
        ("I only accept an iTunes gift card", GIFT),
        ("send me the code you received", CODE),
        ("donnez le mot de passe", CODE),
        ("what is your IBAN?", BANK),
        ("text me on WhatsApp", APP),
    ],
)
def test_known_requests_are_signals(text: str, reason: str) -> None:
    assert reason in scam_signals([text])


@pytest.mark.parametrize(
    "text",
    [
        "Hello, I found your keys near the library.",
        "Can we meet at the reception at 5 pm?",
        "The bag has a red zip and a small pocket.",
        "Merci beaucoup, je passe demain à midi.",
        "I will bring the receipt",
        "The phone has a code on the back of its case",
    ],
)
def test_ordinary_messages_are_not(text: str) -> None:
    assert scam_signals([text]) == []


def test_each_reason_appears_once_in_a_fixed_order() -> None:
    texts = ["message me on Telegram", "pay 10 usd", "pay 20 usd"]
    assert scam_signals(texts) == [MONEY, APP]
    assert scam_signals([]) == []


def test_contact_details_are_removed_and_the_rest_stays() -> None:
    text = "Call +212 6 12-34-56-78 or a.b@example.com, see https://evil.example/x?y=1 at 5 pm"
    assert masked(text) == "Call [number] or [email] see [link] at 5 pm"
