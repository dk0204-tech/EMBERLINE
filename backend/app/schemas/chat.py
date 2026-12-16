from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.providers.base import ChatTurn


class ChatRequest(BaseModel):
    messages: list[ChatTurn] = Field(min_length=1, max_length=60)
    model: str | None = Field(default=None, max_length=120)
    conversation_id: str | None = Field(default=None, max_length=64)
    # Deprecated: ignored. The server owns the system prompt.
    system: str | None = Field(default=None, max_length=6000)
    custom_instructions: str | None = Field(default=None, max_length=2000)
    request_id: str | None = Field(default=None, max_length=80)
    document_ids: list[str] = Field(default_factory=list, max_length=20)
    project_id: str | None = Field(default=None, max_length=64)
    use_memory: bool = True
    allow_fallback: bool = False
    response_mode: Literal["fast", "balanced", "deep"] = "balanced"
    response_length: Literal["concise", "standard", "detailed"] = "standard"

    @field_validator("messages")
    @classmethod
    def must_end_with_user(cls, value: list[ChatTurn]) -> list[ChatTurn]:
        if value[-1].role != "user":
            raise ValueError("The last message must come from the user.")
        if not value[-1].content.strip() and not value[-1].images:
            raise ValueError("The message is empty.")
        return value

    @field_validator("conversation_id", "request_id", "project_id")
    @classmethod
    def no_control_chars(cls, value: str | None) -> str | None:
        if value is not None and any(ord(c) < 32 for c in value):
            raise ValueError("The identifier contains invalid characters.")
        return value

    @field_validator("document_ids")
    @classmethod
    def document_ids_safe(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item or len(item) > 64 or any(ord(c) < 32 for c in item):
                raise ValueError("A document identifier is not valid.")
        return value


class StopRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=80)
