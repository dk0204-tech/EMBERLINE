from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. All provider keys stay server-side."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "development"
    app_name: str = "Emberline API"
    version: str = "2.0.0"
    frontend_origins: str = "http://localhost:3000"

    # xAI (Grok). Different company and API from Groq.
    xai_api_key: str = ""
    xai_model: str = "grok-4.7"
    xai_base_url: str = "https://api.x.ai/v1"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"

    groq_api_key: str = ""
    groq_text_model: str = "openai/gpt-oss-120b"
    groq_vision_model: str = "qwen/qwen3.8-27b"

    # Hugging Face Inference Providers (hosted). Off unless explicitly enabled.
    hf_token: str = ""
    hf_hosted_enabled: bool = False
    hf_hosted_allowed_models: str = ""
    hf_hosted_default_model: str = ""
    hf_hosted_request_timeout: float = 60.0
    hf_hosted_max_output_tokens: int = 4_096
    hf_hosted_temperature: float = 0.7
    hf_hosted_top_p: float = 0.95
    hf_router_base_url: str = "https://router.huggingface.co/v1"
    hf_hub_base_url: str = "https://huggingface.co"
    # Optional operator-owned JSON record of explicit hosted inference checks.
    # Empty by default, so inference is never marked verified automatically.
    hf_inference_verification_file: str = ""

    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_image_model: str = "@cf/black-forest-labs/flux-2-klein-4b"

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_storage_bucket: str = "generated-images"
    database_url: str = ""

    # Phase 9 audio. Hosted audio is separate from chat completions; every
    # provider is opt-in through its existing server-side API key. Audio bytes
    # are processed in memory and are not persisted by default.
    audio_enabled: bool = True
    audio_max_upload_mb: int = 25
    # Request-body allowance above the audio file limit for multipart framing,
    # part headers and the small text fields. Kept separate from the file cap.
    audio_multipart_overhead_bytes: int = 1_048_576
    audio_max_duration_seconds: float = 600.0
    audio_min_duration_seconds: float = 0.1
    audio_min_sample_rate: int = 8_000
    audio_max_sample_rate: int = 96_000
    audio_max_channels: int = 8
    audio_timeout_seconds: float = 120.0
    audio_rate_limit_per_minute: int = 12
    audio_speech_rate_limit_per_minute: int = 12
    audio_max_concurrent_per_user: int = 2
    audio_global_concurrent: int = 6
    audio_lease_seconds: int = 180
    audio_default_transcription_model: str = "groq/whisper-large-v3"
    audio_default_speech_model: str = "groq/canopylabs/orpheus-v1-english"
    audio_default_voice: str = "autumn"
    groq_asr_model: str = "whisper-large-v3"
    groq_tts_model: str = "canopylabs/orpheus-v1-english"
    xai_stt_model: str = "grok-voice-transcribe-2.0"
    xai_tts_language: str = "en"
    gemini_tts_model: str = "gemini-3.8-flash-tts"
    # Hugging Face hosted ASR is only enabled for an explicit allowlist of
    # audio repositories. Audio ids never enter the text chat catalogue.
    hf_audio_allowed_models: str = ""

    max_upload_mb: int = 10
    max_pdf_pages: int = 20
    max_document_chars: int = 200_000
    max_image_pixels: int = 40_000_000
    max_document_chunks: int = 400
    document_chunk_chars: int = 1400
    document_chunk_overlap: int = 150
    retrieval_chunks: int = 6
    max_docx_entries: int = 2000
    max_docx_uncompressed_mb: int = 80
    max_docx_ratio: int = 120
    max_generated_image_mb: int = 12
    request_timeout_seconds: float = 90.0
    ocr_timeout_seconds: float = 60.0
    allow_guest: bool = True
    allow_provider_fallback: bool = False
    provider_health_ttl_seconds: int = 300
    # Hugging Face Model Hub discovery. Separate from hosted inference config.
    hub_cache_ttl_seconds: int = 300
    hub_request_timeout_seconds: float = 8.0
    hub_rate_limit_per_minute: int = 30
    hub_readme_max_bytes: int = 64_000
    # Forced catalogue/health refresh: strict per-identity limit and a cooldown
    # so an explicit refresh cannot be repeated in a tight loop.
    refresh_rate_limit_per_minute: int = 2
    refresh_min_interval_seconds: float = 30.0
    guest_rate_limit_per_minute: int = 20
    user_rate_limit_per_minute: int = 60
    image_rate_limit_per_minute: int = 8
    ocr_rate_limit_per_minute: int = 20
    max_concurrent_generations_per_user: int = 2
    guest_concurrent_generations_per_ip: int = 1
    global_concurrent_generations: int = 8
    image_lease_seconds: int = 240

    # Embedding configuration (one explicit model, not auto-selected).
    # ``embedding_dimensions`` is required before production indexing.
    # When it is None the embedding service fails closed with
    # ``embedding_dimensions_not_configured`` and hybrid search falls back
    # to lexical retrieval. An unknown dimension is never treated as 384.
    # For sentence-transformers/all-MiniLM-L6-v2 the live-verified values are
    # revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41 and dimension 384;
    # an operator using that model must pin both explicitly.
    embedding_model_id: str = ""
    embedding_revision: str = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
    embedding_dimensions: int | None = None

    allowed_origins_list: list[str] = Field(default_factory=list)

    def model_post_init(self, __context: object) -> None:
        self.allowed_origins_list = [o.strip() for o in self.frontend_origins.split(",") if o.strip()]

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_anon_key)

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url)

    @property
    def storage_configured(self) -> bool:
        return bool(
            self.supabase_url
            and self.supabase_service_role_key
            and self.supabase_storage_bucket
        )

    @property
    def hf_allowed_models_list(self) -> list[str]:
        return [item.strip() for item in self.hf_hosted_allowed_models.split(",") if item.strip()]

    @property
    def hf_hosted_configured(self) -> bool:
        """Hosted inference needs the switch, a token and an explicit allowlist."""
        return bool(self.hf_hosted_enabled and self.hf_token and self.hf_allowed_models_list)

    @property
    def hf_audio_allowed_models_list(self) -> list[str]:
        return [
            item.strip() for item in self.hf_audio_allowed_models.split(",") if item.strip()
        ]

    @property
    def hf_audio_configured(self) -> bool:
        return bool(self.hf_token and self.hf_audio_allowed_models_list)

    @property
    def audio_configured(self) -> bool:
        return bool(
            self.audio_enabled
            and (
                self.groq_api_key
                or self.xai_api_key
                or self.gemini_api_key
                or self.hf_audio_configured
            )
        )

    def provider_configuration(self) -> dict[str, bool]:
        return {
            "xai": bool(self.xai_api_key),
            "gemini": bool(self.gemini_api_key),
            "groq": bool(self.groq_api_key),
            "huggingface": self.hf_hosted_configured,
        }

    def audio_configuration(self) -> dict[str, bool]:
        return {
            "groq": bool(self.groq_api_key),
            "xai": bool(self.xai_api_key),
            "gemini": bool(self.gemini_api_key),
            "huggingface": self.hf_audio_configured,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
