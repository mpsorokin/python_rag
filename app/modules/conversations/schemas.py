from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.search.schemas import AnswerUsage, AskResponse

Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$"),
]


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title


class CreateConversation(Rename):
    title: Title = "New conversation"


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    title: str
    created_at: datetime


class Rating(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=2000, pattern=r"^[^\x00]*$")


class SourceSnapshot(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: int
    document_id: UUID | None
    chunk_id: UUID | None
    filename: str
    section: str | None
    page: int | None
    excerpt: str


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correction: str | None = Field(
        default=None, min_length=1, max_length=8000, pattern=r"^[^\x00]+$"
    )


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    position: int
    variant: int
    role: Literal["user", "assistant"]
    content: str
    reviewed_content: str | None
    reviewed_at: datetime | None
    status: str
    sources: list[SourceSnapshot]
    usage: AnswerUsage | None
    feedback: Rating | None
    created_at: datetime


class ChatAnswer(AskResponse):
    message_id: UUID
