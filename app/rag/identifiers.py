"""Find names and codes that must match exactly: ORB-4091, get_user, fetchPage, v1.2, SLA."""

import re

_TOKEN = re.compile(r"\w[\w.:/-]*\w|\w")
# Digits, snake_case, dotted names and paths, camelCase or an abbreviation.
_IDENTIFIER = re.compile(r"\d|_|\w[.:/]+\w|[a-zа-яё][A-ZА-ЯЁ]|^[A-ZА-ЯЁ-]{2,}$")


def find_identifiers(text: str) -> list[str]:
    return [token for token in dict.fromkeys(_TOKEN.findall(text)) if _IDENTIFIER.search(token)]
