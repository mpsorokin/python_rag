"""Companies that may receive the text of a workspace. Models of one company share a permission."""

from collections.abc import Awaitable, Callable
from enum import StrEnum
from uuid import UUID

# In-process providers and the isolated development inference network stay local.
LOCAL = "local"
NOT_ALLOWED = "recipient_not_allowed"
NOT_ALLOWED_MESSAGE = "The workspace does not allow sending its data to this provider"

type RecipientPolicy = Callable[[UUID], Awaitable[frozenset[str]]]


class Recipient(StrEnum):
    MINIMAX = "minimax"
    OPENAI = "openai"
    VOYAGE = "voyage"


def allows(recipients: frozenset[str] | None, vendor: str) -> bool:
    """None means that the call carries no workspace data, for example in an evaluation."""
    return recipients is None or vendor == LOCAL or vendor in recipients
