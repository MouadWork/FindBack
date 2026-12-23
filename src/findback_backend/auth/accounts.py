"""Checks of the email sign-in forms. Messages are fixed and never echo the input."""

import re
import unicodedata
from typing import Final

EMAIL_MAX: Final = 254
NAME_MAX: Final = 80
PASSWORD_MIN: Final = 8  # Firebase itself asks for 6
PASSWORD_MAX: Final = 128
_EMAIL: Final = re.compile(r"[^\s@<>\"',;:()\[\]\\]+@[a-z0-9-]+(\.[a-z0-9-]+)+", re.IGNORECASE)


class InvalidAccountError(ValueError):
    """A form was filled in wrongly. ``str()`` is a fixed, safe message."""


def checked_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > EMAIL_MAX or _EMAIL.fullmatch(email) is None:
        raise InvalidAccountError("Enter an email address such as amine@example.com.")
    return email


def checked_name(value: str) -> str:
    name = " ".join(value.split())
    if not 1 <= len(name) <= NAME_MAX or any(unicodedata.category(c) == "Cc" for c in name):
        raise InvalidAccountError(f"Enter a display name of 1 to {NAME_MAX} characters.")
    return name


def checked_new_password(value: str) -> str:
    if not PASSWORD_MIN <= len(value) <= PASSWORD_MAX:
        raise InvalidAccountError(
            f"Choose a password of {PASSWORD_MIN} to {PASSWORD_MAX} characters."
        )
    return value
