from pydantic import BaseModel, Field


class PageText(BaseModel):
    page: int
    text: str
    method: str


class OcrResult(BaseModel):
    text: str
    pages: list[PageText]
    engine: str
    filename: str
    mime: str
    char_count: int
    truncated: bool = False


class VisionResult(BaseModel):
    text: str
    model: str
    provider: str


class ImageGenerateRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)
    aspect_ratio: str = Field(default="1:1", pattern=r"^(1:1|16:9|9:16|4:3|3:4)$")


class ImageGenerateResponse(BaseModel):
    id: str
    prompt: str
    image_base64: str | None = None
    image_url: str | None = None
    stored: bool = False
    mime: str
    width: int
    height: int
    model: str
    provider: str = "cloudflare"
    status: str = "completed"
    created_at: str


class ImageHistoryResponse(BaseModel):
    images: list[ImageGenerateResponse]


class DocumentSummary(BaseModel):
    id: str
    filename: str
    mime: str
    page_count: int
    char_count: int
    chunk_count: int
    created_at: str


class DocumentList(BaseModel):
    documents: list[DocumentSummary]


class DocumentIngestResponse(DocumentSummary):
    engine: str
    truncated: bool = False
    duplicate: bool = False
    text: str = ""
    pages: list[PageText] = Field(default_factory=list)


class DocumentSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    document_ids: list[str] = Field(default_factory=list, max_length=20)


class DocumentHit(BaseModel):
    document_id: str
    filename: str
    page: int
    chunk_index: int
    content: str
    score: float = 0.0


class DocumentSearchResponse(BaseModel):
    hits: list[DocumentHit]
    searched_documents: int
    retrieval: str = "full_text"
