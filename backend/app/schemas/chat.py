from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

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
    context_scope: Literal["auto", "project", "collection", "global"] = "auto"
    collection_id: str | None = Field(default=None, max_length=64)
    use_memory: bool = True
    allow_fallback: bool = False
    response_mode: Literal["fast", "balanced", "deep"] = "balanced"
    response_length: Literal["concise", "standard", "detailed"] = "standard"
    # Phase 11.3 live web intelligence. The server decides the effective mode
    # and checks provider configuration; a manual toggle is always respected
    # when web search is available.
    web_search: bool = False
    web_search_mode: Literal["off", "manual", "automatic"] | None = None
    web_search_freshness: Literal["any", "day", "week", "month", "year", "custom"] = "any"
    web_search_depth: Literal["quick", "standard", "deep"] = "standard"
    web_search_start_date: str | None = Field(default=None, max_length=10)
    web_search_end_date: str | None = Field(default=None, max_length=10)

    @field_validator("messages")
    @classmethod
    def must_end_with_user(cls, value: list[ChatTurn]) -> list[ChatTurn]:
        if value[-1].role != "user":
            raise ValueError("The last message must come from the user.")
        if not value[-1].content.strip() and not value[-1].images:
            raise ValueError("The message is empty.")
        return value

    @field_validator("conversation_id", "request_id", "project_id", "collection_id")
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

    @field_validator("web_search_start_date", "web_search_end_date")
    @classmethod
    def valid_web_date(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Web search dates must use YYYY-MM-DD.") from exc
        return value

    @model_validator(mode="after")
    def valid_context_scope(self) -> "ChatRequest":
        if self.context_scope == "collection" and not self.collection_id:
            raise ValueError("Collection scope needs a collection_id.")
        if self.collection_id and self.context_scope not in {"auto", "collection"}:
            raise ValueError("collection_id is only valid with collection or auto scope.")
        return self

    @model_validator(mode="after")
    def valid_web_range(self) -> "ChatRequest":
        if self.web_search_freshness == "custom":
            if not (self.web_search_start_date and self.web_search_end_date):
                raise ValueError("A custom web freshness range needs both start and end dates.")
            if self.web_search_start_date > self.web_search_end_date:
                raise ValueError("The web search start date must not be after the end date.")
        return self


class WebContextRequest(BaseModel):
    """Backend web-context retrieval for browser-local dk_delta.

    This endpoint never generates an answer with a hosted model. It returns
    real retrieved evidence text that the browser-local model consumes.
    """

    query: str = Field(min_length=1, max_length=4000)
    mode: Literal["manual", "automatic"] = "manual"
    freshness: Literal["any", "day", "week", "month", "year", "custom"] = "any"
    depth: Literal["quick", "standard", "deep"] = "standard"
    start_date: str | None = Field(default=None, max_length=10)
    end_date: str | None = Field(default=None, max_length=10)
    request_id: str | None = Field(default=None, max_length=80)

    @field_validator("start_date", "end_date")
    @classmethod
    def valid_date(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Web search dates must use YYYY-MM-DD.") from exc
        return value

    @model_validator(mode="after")
    def valid_range(self) -> "WebContextRequest":
        if self.freshness == "custom":
            if not (self.start_date and self.end_date):
                raise ValueError("A custom freshness range needs both start and end dates.")
            if self.start_date > self.end_date:
                raise ValueError("The start date must not be after the end date.")
        return self


class StopRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=80)


class WebContextResponse(BaseModel):
    status: str
    mode: str = "manual"
    depth: str = "standard"
    freshness: str = "any"
    news: bool = False
    provider: str = "tavily"
    model: str = "dk_delta"
    generation: str = "browser-local"
    queries: list[str] = Field(default_factory=list)
    sources: list[dict[str, object]] = Field(default_factory=list)
    excluded_sources: list[dict[str, object]] = Field(default_factory=list)
    context_text: str = ""
    context_tokens: int = 0
    context_chars: int = 0
    usage: dict[str, object] = Field(default_factory=dict)
    error_code: str | None = None
    message: str | None = None
    limitation: str | None = None
