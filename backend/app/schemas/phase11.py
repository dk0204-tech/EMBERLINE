"""Pydantic schemas for Phase 11 (workspace, projects, prompts, workflows, memory, Forge)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.services.forge import artifact_uri_valid


def _clean_name(value: str) -> str:
    clean = " ".join(value.split())
    if not clean:
        raise ValueError("The name cannot be empty.")
    return clean


# ---------------------------------------------------------------- profile


class PreferencesUpdate(BaseModel):
    theme: Literal["dark", "light"] | None = None
    default_response_mode: Literal["fast", "balanced", "deep"] | None = None
    default_model: str | None = Field(default=None, max_length=120)
    memory_enabled: bool | None = None


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    onboarding_completed: bool | None = None
    workspace_name: str | None = Field(default=None, min_length=1, max_length=120)
    preferences: PreferencesUpdate | None = None

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = " ".join(value.split())
        return clean or None

    @field_validator("workspace_name")
    @classmethod
    def clean_workspace(cls, value: str | None) -> str | None:
        return _clean_name(value) if value is not None else None


class WorkspaceUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _clean_name(value)


# ---------------------------------------------------------------- projects


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    icon: str = Field(default="folder", max_length=32)
    instructions: str = Field(default="", max_length=4000)
    preferred_model: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _clean_name(value)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    icon: str | None = Field(default=None, max_length=32)
    instructions: str | None = Field(default=None, max_length=4000)
    preferred_model: str | None = Field(default=None, max_length=120)
    archived: bool | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        return _clean_name(value) if value is not None else None


class ProjectDocumentsUpdate(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=50)


class ProjectCollectionsUpdate(BaseModel):
    collection_ids: list[str] = Field(min_length=1, max_length=50)


# ---------------------------------------------------------------- memory


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    scope: Literal["global", "project"] = "global"
    project_id: str | None = Field(default=None, max_length=64)
    source: str = Field(default="manual", max_length=160)

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise ValueError("Memory content cannot be empty.")
        return clean


class MemoryUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise ValueError("Memory content cannot be empty.")
        return clean


# ---------------------------------------------------------------- prompts


class PromptCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    body: str = Field(min_length=1, max_length=20000)
    category: str = Field(default="general", max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=20)
    favorite: bool = False

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("body")
    @classmethod
    def clean_body(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The prompt body cannot be empty.")
        return value

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for tag in value:
            clean = " ".join(tag.split())[:40]
            if clean and clean not in seen:
                seen.append(clean)
        return seen[:20]


class PromptUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    body: str | None = Field(default=None, min_length=1, max_length=20000)
    category: str | None = Field(default=None, max_length=80)
    tags: list[str] | None = Field(default=None, max_length=20)
    favorite: bool | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        return _clean_name(value) if value is not None else None

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return PromptCreate.clean_tags(value)


class PromptDuplicateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)


class PromptRenderRequest(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------- workflows

MAX_WORKFLOW_STEPS = 8


class WorkflowStepInput(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    instruction: str = Field(min_length=1, max_length=8000)
    model: str | None = Field(default=None, max_length=120)
    input_from: int | None = Field(default=None, ge=0, le=MAX_WORKFLOW_STEPS - 1)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("instruction")
    @classmethod
    def clean_instruction(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The step instruction cannot be empty.")
        return value.strip()


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    steps: list[WorkflowStepInput] = Field(min_length=1, max_length=MAX_WORKFLOW_STEPS)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _clean_name(value)


class WorkflowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    steps: list[WorkflowStepInput] | None = Field(default=None, min_length=1, max_length=MAX_WORKFLOW_STEPS)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        return _clean_name(value) if value is not None else None


class WorkflowRunCreate(BaseModel):
    input: str = Field(default="", max_length=20000)


# ---------------------------------------------------------------- search


class SearchResponse(BaseModel):
    query: str
    results: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------- Forge

MAX_DATASET_ROWS = 5000


class DatasetValidateRequest(BaseModel):
    entries: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_DATASET_ROWS)
    license: str | None = Field(default=None, max_length=120)
    source: str | None = Field(default=None, max_length=300)


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    source: str = Field(min_length=1, max_length=300)
    license: str = Field(min_length=1, max_length=120)
    license_url: str | None = Field(default=None, max_length=400)
    license_confirmed: bool = False
    task_category: str = Field(default="general", max_length=80)
    language: str = Field(default="en", max_length=32)
    entries: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_DATASET_ROWS)
    redact_pii: bool = False

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _clean_name(value)


class DatasetVersionCreate(BaseModel):
    entries: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_DATASET_ROWS)
    source: str | None = Field(default=None, max_length=300)
    license: str | None = Field(default=None, max_length=120)
    license_url: str | None = Field(default=None, max_length=400)
    license_confirmed: bool = False
    redact_pii: bool = False


class ExperimentCreate(BaseModel):
    run_id: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,99}$")
    name: str = Field(min_length=1, max_length=160)
    base_model: str = Field(min_length=3, max_length=200)
    base_revision: str = Field(min_length=7, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    dataset_id: str | None = Field(default=None, max_length=64)
    dataset_version: int | None = Field(default=None, ge=1)
    dataset_hash: str | None = Field(default=None, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    library_versions: dict[str, Any] = Field(default_factory=dict)
    hardware: dict[str, Any] = Field(default_factory=dict)
    status: Literal["planned", "running", "completed", "failed", "cancelled"] = "planned"
    loss_history: list[Any] | None = None
    validation_metrics: dict[str, Any] | None = None
    checkpoint_paths: list[str] | None = None
    error: str | None = Field(default=None, max_length=2000)


class EvaluationCreate(BaseModel):
    experiment_id: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    base_model: str = Field(min_length=3, max_length=200)
    candidate_model: str = Field(min_length=3, max_length=200)
    dataset_version: str | None = Field(default=None, max_length=64)
    status: Literal["pending", "completed", "failed"] = "pending"
    results: dict[str, Any] = Field(default_factory=dict)
    category_results: dict[str, Any] = Field(default_factory=dict)
    regression_flags: list[str] = Field(default_factory=list, max_length=100)


class ArtifactCreate(BaseModel):
    experiment_id: str | None = Field(default=None, max_length=64)
    evaluation_id: str | None = Field(default=None, max_length=64)
    identity: str = Field(
        min_length=12,
        max_length=160,
        pattern=r"^emberline:[a-z0-9][a-z0-9._-]{2,140}$",
    )
    kind: Literal["adapter", "merged", "quantized", "onnx", "gguf"] = "adapter"
    version: str = Field(default="0.1.0", min_length=1, max_length=40)
    base_model: str = Field(min_length=3, max_length=200)
    base_revision: str = Field(min_length=7, max_length=64)
    artifact_uri: str = Field(min_length=1, max_length=500)
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    license: str = Field(min_length=1, max_length=120)
    license_verified: bool = False
    lineage: dict[str, Any] = Field(default_factory=dict)
    model_card: str = Field(default="", max_length=20000)
    validation_state: Literal["unvalidated", "validated", "failed"] = "unvalidated"
    runtime_compatible: bool = False
    browser_compatible: bool = False
    inference_format: Literal["adapter", "merged", "onnx", "gguf", "unknown"] = "unknown"

    @field_validator("artifact_uri")
    @classmethod
    def validate_artifact_uri(cls, value: str) -> str:
        clean = value.strip()
        if not artifact_uri_valid(clean):
            raise ValueError(
                "Use a metadata URI with scheme s3://, gs://, https:// or local://artifacts/... "
                "and no credentials, whitespace or traversal segments."
            )
        return clean

    @field_validator("base_revision")
    @classmethod
    def validate_base_revision(cls, value: str) -> str:
        clean = value.strip()
        if len(clean) not in {40, 64} or any(ch not in "0123456789abcdef" for ch in clean):
            raise ValueError("Use a full lowercase git commit revision.")
        return clean


class PromotionRequest(BaseModel):
    approved_by: str = Field(min_length=2, max_length=200)
    confirm: bool = False
    note: str = Field(default="", max_length=1000)


class RollbackRequest(BaseModel):
    approved_by: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=1, max_length=1000)


class ArtefactOut(BaseModel):
    id: str
    identity: str
    kind: str
    version: str
    base_model: str
    base_revision: str
    artifact_uri: str
    checksum_sha256: str
    license: str
    license_verified: bool
    validation_state: str
    release_state: str
    runtime_compatible: bool
    browser_compatible: bool
    inference_format: str
    model_card: str
    created_at: datetime
    updated_at: datetime
