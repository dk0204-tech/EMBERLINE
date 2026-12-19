from pydantic import BaseModel, Field


class PageText(BaseModel):
    page: int
    text: str
    method: str


class DocumentPagesResponse(BaseModel):
    document_id: str
    filename: str
    indexing_status: str = "indexed"
    pages: list[PageText] = Field(default_factory=list)
    truncated: bool = False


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
    indexing_status: str = "indexed"
    indexing_error: str | None = None
    indexed_at: str | None = None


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
    mode: str = Field(default="lexical", pattern=r"^(lexical|semantic|hybrid)$")
    top_k: int | None = Field(default=None, ge=1, le=20)
    min_score: float | None = Field(default=None, ge=0.0, le=1.0)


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
    retrieval_metadata: dict[str, object] = Field(default_factory=dict)


class EmbedRequest(BaseModel):
    embedding_model_id: str | None = Field(default=None, max_length=200)


class EmbedResponse(BaseModel):
    document_id: str
    chunk_count: int
    model_id: str
    dimensions: int


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class CollectionRename(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class CollectionDocuments(BaseModel):
    document_ids: list[str] = Field(default_factory=list, max_length=100)


class CollectionSummary(BaseModel):
    id: str
    name: str
    document_ids: list[str] = Field(default_factory=list)


class CollectionList(BaseModel):
    collections: list[CollectionSummary]


class CollectionSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    mode: str = Field(default="lexical", pattern=r"^(lexical|semantic|hybrid)$")
    top_k: int | None = Field(default=None, ge=1, le=20)


class RerankPassage(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=8000)
    filename: str | None = Field(default=None, max_length=160)
    page: int | None = None


class RerankRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    passages: list[RerankPassage] = Field(min_length=1, max_length=50)


class RerankResponse(BaseModel):
    results: list[RerankPassage]
    reranked: bool = False

