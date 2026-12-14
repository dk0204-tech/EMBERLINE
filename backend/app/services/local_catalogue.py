"""Browser-local ONNX model catalogue.

Discovery reads only public Hugging Face metadata. It never downloads weights,
runs remote code or starts inference. A model is installable only when the
repository has a full commit SHA, a readable config, a tokenizer, a supported
causal-LM architecture and a recognised ONNX quantization. Everything else is
reported as candidate or unsupported.

All outbound hosts are fixed. Model ids, revisions, filters and artifact paths
are validated before use.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import OrderedDict
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import AppError, ProviderError

HUB_BASE = "https://huggingface.co"
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
SHA = re.compile(r"^[a-f0-9]{40}$")
SEARCH = re.compile(r"^[\w \-.:/'@+]{1,100}$", re.UNICODE)
QUANTIZATION = re.compile(r"^(q4f16|q4f32|q4|q8|int8|uint8|fp16|fp32|bnb4|int4)$")
CUSTOM_CODE = re.compile(r"^(modeling|configuration|tokenization|processing)_.+\.py$")

# Transformers.js text-generation architectures verified by the runtime path.
SUPPORTED_MODEL_TYPES = frozenset(
    {
        "llama",
        "qwen2",
        "qwen3",
        "mistral",
        "mixtral",
        "gemma",
        "gemma2",
        "gemma3_text",
        "phi",
        "phi3",
        "gpt2",
        "gpt_neo",
        "gptj",
        "opt",
        "bloom",
        "falcon",
        "stablelm",
        "olmo",
        "olmo2",
        "smollm",
        "granite",
        "cohere",
        "exaone",
        "internlm2",
        "minicpm",
    }
)
SUPPORTED_ARCHITECTURES = frozenset(
    {
        "LlamaForCausalLM",
        "Qwen2ForCausalLM",
        "Qwen3ForCausalLM",
        "MistralForCausalLM",
        "MixtralForCausalLM",
        "GemmaForCausalLM",
        "Gemma2ForCausalLM",
        "Gemma3ForCausalLM",
        "PhiForCausalLM",
        "Phi3ForCausalLM",
        "GPT2LMHeadModel",
        "GPTNeoForCausalLM",
        "GPTJForCausalLM",
        "OPTForCausalLM",
        "BloomForCausalLM",
        "FalconForCausalLM",
        "StableLmForCausalLM",
        "OlmoForCausalLM",
        "Olmo2ForCausalLM",
        "SmolLMForCausalLM",
        "GraniteForCausalLM",
        "CohereForCausalLM",
        "ExaoneForCausalLM",
        "InternLM2ForCausalLM",
    }
)
KNOWN_QUANTIZATIONS = frozenset(
    {"q4f16", "q4f32", "q4", "q8", "int8", "uint8", "fp16", "fp32", "bnb4", "int4"}
)
MAX_JSON_BYTES = 256_000
MAX_TREE_FILES = 2_000
CACHE_TTL = 300.0


def _text(value: object, limit: int = 0) -> str | None:
    if not isinstance(value, str):
        return None
    clean = value.strip()
    if not clean:
        return None
    return clean[:limit] if limit else clean


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def valid_model_id(value: str) -> bool:
    return bool(MODEL_ID.match(value or ""))


def valid_revision(value: str | None) -> bool:
    return bool(value and SHA.match(value))


def _licence(payload: dict[str, Any]) -> str | None:
    """Return a licence id only when it is a concrete value.

    Missing, empty or placeholder values such as ``unknown``, ``other``,
    ``unspecified`` or ``none`` are treated as missing so the UI never
    presents an unclear licence as a verified permissive one. Licence
    information is never invented.
    """
    UNCLEAR = {"unknown", "other", "unspecified", "none", "null", "n/a", "na"}
    card = payload.get("cardData")
    if isinstance(card, dict):
        value = _text(card.get("license"), 64)
        if value and value.lower() not in UNCLEAR:
            return value
    tags = payload.get("tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag.lower().startswith("license:"):
                candidate = tag.split(":", 1)[1].strip()[:64]
                if candidate and candidate.lower() not in UNCLEAR:
                    return candidate or None
    return None


def _parameters(payload: dict[str, Any]) -> int | None:
    safetensors = payload.get("safetensors")
    if isinstance(safetensors, dict):
        return _int(safetensors.get("total")) or None
    return None


def _safe_path(path: object) -> str | None:
    if not isinstance(path, str):
        return None
    clean = path.strip()
    if not clean or len(clean) > 240 or clean.startswith("/") or ".." in clean.split("/"):
        return None
    if re.search(r"[?#\x00-\x1f]", clean):
        return None
    return clean


def _is_text_generation_onnx(path: str) -> bool:
    """Transformers.js loads causal-LM weights from onnx/ or the repo root."""
    parts = path.split("/")
    name = parts[-1].lower()
    if not name.endswith(".onnx") or not name.startswith("model"):
        return False
    if len(parts) > 1 and parts[-2].lower() != "onnx":
        return False
    return True


def _quantization(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1].lower()
    stem = name[:-5] if name.endswith(".onnx") else name
    for candidate in ("q4f16", "q4f32", "int4", "int8", "uint8", "fp16", "fp32", "q4", "q8", "bnb4"):
        if candidate in stem:
            return candidate
    return None


def _architecture(config: dict[str, Any]) -> tuple[str | None, str | None]:
    value = config.get("architectures")
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item:
                return item[:96], _text(config.get("model_type"), 64)
    return None, _text(config.get("model_type"), 64)


def _context_length(config: dict[str, Any]) -> int | None:
    for key in (
        "max_position_embeddings",
        "n_positions",
        "max_sequence_length",
        "seq_length",
        "text_config",
    ):
        value = config.get(key)
        if key == "text_config" and isinstance(value, dict):
            nested = _context_length(value)
            if nested:
                return nested
        parsed = _int(value)
        if parsed and parsed >= 128:
            return parsed
    return None


class _Cache:
    def __init__(self, max_entries: int = 256) -> None:
        self.data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self.max_entries = max_entries

    def get(self, key: str) -> Any | None:
        item = self.data.get(key)
        if item is None:
            return None
        expires, value = item
        if time.monotonic() >= expires:
            self.data.pop(key, None)
            return None
        self.data.move_to_end(key)
        return value

    def set(self, key: str, value: Any) -> None:
        self.data[key] = (time.monotonic() + CACHE_TTL, value)
        self.data.move_to_end(key)
        while len(self.data) > self.max_entries:
            self.data.popitem(last=False)


class LocalModelCatalogue:
    """Metadata-only catalogue for browser ONNX text generation."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client
        self._owned: httpx.AsyncClient | None = None
        self._cache = _Cache()
        self._locks: dict[str, asyncio.Lock] = {}

    @property
    def timeout(self) -> float:
        return max(2.0, min(float(self.settings.hub_request_timeout_seconds), 30.0))

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned is None:
            self._owned = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=5.0), follow_redirects=False
            )
        return self._owned

    def _headers(self, accept: str = "application/json") -> dict[str, str]:
        headers = {"Accept": accept, "User-Agent": "Emberline-Local-Catalogue/1.0"}
        if self.settings.hf_token:
            headers["Authorization"] = f"Bearer {self.settings.hf_token}"
        return headers

    async def _get(self, url: str, params: list[tuple[str, str]] | None = None) -> httpx.Response:
        client = await self._get_client()
        try:
            return await client.get(url, params=params, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise ProviderError("hub_timeout", "The Hugging Face Hub did not answer in time.", 504) from exc
        except httpx.TransportError as exc:
            raise ProviderError("hub_unavailable", "The Hugging Face Hub is unreachable.", 503) from exc

    async def _read_json(self, repo: str, revision: str, name: str) -> dict[str, Any] | None:
        url = f"{HUB_BASE}/{repo}/raw/{revision}/{name}"
        try:
            response = await self._get(url, params=None)
        except ProviderError:
            return None
        try:
            if response.status_code != 200:
                return None
            length = response.headers.get("content-length")
            if length and length.isdigit() and int(length) > MAX_JSON_BYTES:
                return None
            body = response.content
            if len(body) > MAX_JSON_BYTES:
                return None
            payload = json.loads(body)
            return payload if isinstance(payload, dict) else None
        except (ValueError, UnicodeError):
            return None
        finally:
            await response.aclose()

    async def _tree(self, repo: str, revision: str) -> list[dict[str, Any]] | None:
        url = f"{HUB_BASE}/api/models/{repo}/tree/{revision}"
        response = await self._get(url, params=[("recursive", "true"), ("expand", "true")])
        try:
            if response.status_code != 200:
                if response.status_code == 404:
                    return None
                if response.status_code == 429:
                    raise ProviderError("hub_rate_limited", "The Hugging Face rate limit is reached.", 429)
                raise ProviderError("hub_error", "The Hugging Face Hub request failed.", 502)
            payload = response.json()
        except (ValueError, UnicodeError):
            return None
        finally:
            await response.aclose()
        if not isinstance(payload, list):
            return None
        files: list[dict[str, Any]] = []
        for entry in payload[:MAX_TREE_FILES]:
            if not isinstance(entry, dict) or entry.get("type") != "file":
                continue
            path = _safe_path(entry.get("path"))
            if not path:
                continue
            size = _int(entry.get("size"))
            files.append(
                {
                    "path": path,
                    "size": size,
                    "lfs": entry.get("lfs") if isinstance(entry.get("lfs"), dict) else None,
                }
            )
        return files

    async def _inspect(
        self, payload: dict[str, Any], *, deep: bool
    ) -> dict[str, Any]:
        model_id = payload.get("id")
        if not isinstance(model_id, str) or not valid_model_id(model_id):
            raise AppError("invalid_model_id", "The Hub returned an invalid model id.", 502)
        revision = _text(payload.get("sha"), 64)
        gated_value = payload.get("gated")
        gated = bool(gated_value) and gated_value not in ("false", False)
        downloads = _int(payload.get("downloads"))
        likes = _int(payload.get("likes"))
        licence = _licence(payload)
        parameters = _parameters(payload)
        task = _text(payload.get("pipeline_tag"), 64)
        base: dict[str, Any] = {
            "id": model_id,
            "author": _text(payload.get("author"), 96) or model_id.split("/", 1)[0],
            "repository_url": f"{HUB_BASE}/{model_id}",
            "downloads": downloads,
            "likes": likes,
            "last_modified": _text(payload.get("lastModified"), 40),
            "licence": licence,
            "parameters": parameters,
            "gated": gated,
            "task": task,
            "revision": revision if valid_revision(revision) else None,
            "revision_short": revision[:12] if valid_revision(revision) else None,
            "architecture": None,
            "model_type": None,
            "context_length": None,
            "quantizations": [],
            "download_bytes": None,
            "required_files": [],
            "artifacts": [],
            "custom_code_required": False,
            "compatibility": "UNKNOWN",
            "installable": False,
            "reasons": [],
            "warnings": [],
        }
        if gated:
            base["compatibility"] = "GATED"
            base["reasons"].append("The repository is gated; its licence must be accepted first.")
            return base
        if not deep:
            return base
        if not valid_revision(revision):
            base["compatibility"] = "UNKNOWN"
            base["reasons"].append("A full immutable commit SHA is required before installation.")
            return base

        tree = await self._tree(model_id, revision)
        if tree is None:
            base["compatibility"] = "UNKNOWN"
            base["reasons"].append("The repository file tree could not be verified.")
            return base
        base["artifacts"] = [
            {"path": item["path"], "size_bytes": item["size"]}
            for item in tree
            if item["size"] is not None
        ][:200]
        config = await self._read_json(model_id, revision, "config.json")
        architecture, model_type = _architecture(config or {})
        base["architecture"] = architecture
        base["model_type"] = model_type
        base["context_length"] = _context_length(config or {})
        base["custom_code_required"] = bool(
            (config or {}).get("auto_map")
            or any(CUSTOM_CODE.match(item["path"]) for item in tree)
        )
        if base["custom_code_required"]:
            base["compatibility"] = "UNSUPPORTED"
            base["reasons"].append("The repository requires custom Python code, which Emberline never runs.")
            return base

        supported_arch = bool(
            (architecture and architecture in SUPPORTED_ARCHITECTURES)
            or (model_type and model_type in SUPPORTED_MODEL_TYPES)
        )
        if not supported_arch:
            base["compatibility"] = "LOCAL_CANDIDATE"
            base["reasons"].append("The architecture is not in the verified Transformers.js text-generation set.")
            return base
        if task not in {None, "text-generation"}:
            base["compatibility"] = "UNSUPPORTED"
            base["reasons"].append("Only text-generation tasks run in the browser runtime.")
            return base

        by_path = {item["path"]: item for item in tree}
        files = [item["path"] for item in tree]
        has_config = "config.json" in by_path and (by_path["config.json"]["size"] or 0) > 0
        tokenizer_file = next((name for name in ("tokenizer.json", "tokenizer.model") if name in by_path), None)
        has_tokenizer_config = "tokenizer_config.json" in by_path
        onnx = [
            item
            for item in tree
            if item["path"].lower().endswith(".onnx") and _is_text_generation_onnx(item["path"])
        ]
        quantizations: list[dict[str, Any]] = []
        for item in onnx:
            quantization = _quantization(item["path"])
            if quantization is None:
                continue
            prefix = item["path"][: -len(".onnx")]
            data_size = sum(
                ext["size"] or 0
                for ext in tree
                if ext["path"].startswith(prefix + ".onnx_data") or ext["path"].startswith(prefix + ".onnx.data")
            )
            size = (item["size"] or 0) + data_size
            if size <= 0:
                continue
            quantizations.append(
                {
                    "name": quantization,
                    "file": item["path"],
                    "size_bytes": size,
                    "runtime_dtype": quantization if quantization in KNOWN_QUANTIZATIONS else None,
                }
            )
        # A repository can ship several files for one dtype (for example an
        # encoder and a merged decoder). Keep the smallest file per dtype so
        # the install choice is unambiguous.
        unique: dict[str, dict[str, Any]] = {}
        for item in sorted(quantizations, key=lambda entry: entry["size_bytes"]):
            unique.setdefault(item["name"], item)
        quantizations = sorted(unique.values(), key=lambda item: item["size_bytes"])
        common_bytes = (
            (by_path.get("config.json", {}).get("size") or 0)
            + (by_path.get(tokenizer_file, {}).get("size") or 0 if tokenizer_file else 0)
            + (by_path.get("tokenizer_config.json", {}).get("size") or 0)
            + (by_path.get("generation_config.json", {}).get("size") or 0)
        )
        required = []
        for name in ("config.json", tokenizer_file, "tokenizer_config.json"):
            if name and name in by_path:
                required.append({"path": name, "size_bytes": by_path[name]["size"]})
        base["required_files"] = required
        base["quantizations"] = [
            {**item, "download_bytes": common_bytes + item["size_bytes"]} for item in quantizations
        ]
        base["download_bytes"] = (
            common_bytes + quantizations[0]["size_bytes"] if quantizations else None
        )
        base["reasons"] = []
        base["warnings"] = []
        if not has_config:
            base["compatibility"] = "LOCAL_CANDIDATE"
            base["reasons"].append("config.json is missing, so runtime support cannot be verified.")
            return base
        if not tokenizer_file or not has_tokenizer_config:
            base["compatibility"] = "LOCAL_CANDIDATE"
            base["reasons"].append("A complete tokenizer is required before installation.")
            return base
        if not quantizations:
            base["compatibility"] = "LOCAL_CANDIDATE"
            base["reasons"].append("No ONNX weight file with a recognised quantization was found.")
            return base
        if any(item["runtime_dtype"] is None for item in quantizations):
            base["compatibility"] = "LOCAL_COMPATIBLE"
            base["reasons"].append("ONNX weights are present, but a runtime dtype is not confirmed.")
            return base
        declared_runtime = (
            str(payload.get("library_name") or "").lower() == "transformers.js"
            or "transformers.js" in [str(tag).lower() for tag in payload.get("tags", [])]
        )
        if not declared_runtime:
            base["compatibility"] = "LOCAL_COMPATIBLE"
            base["reasons"].append(
                "The repository does not declare the Transformers.js runtime tag."
            )
            return base
        base["compatibility"] = "LOCAL_READY"
        base["installable"] = True
        base["reasons"].append(
            "Pinned revision, supported architecture, tokenizer and ONNX quantization are confirmed."
        )
        return base

    async def _cached(self, key: str, loader):
        cached = self._cache.get(key)
        if cached is not None:
            return cached, True
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        async with lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached, True
            value = await loader()
            self._cache.set(key, value)
            return value, False

    async def discover(
        self,
        *,
        q: str | None = None,
        architecture: str | None = None,
        quantization: str | None = None,
        compatibility: str | None = None,
        max_size_mb: int | None = None,
        sort: str = "downloads",
        limit: int = 12,
    ) -> dict[str, Any]:
        search = " ".join((q or "").split())
        if search and (len(search) > 100 or not SEARCH.match(search)):
            raise AppError("invalid_search", "The search text is not valid.", 400)
        if architecture and not re.match(r"^[A-Za-z0-9_.-]{1,64}$", architecture):
            raise AppError("invalid_architecture", "Choose a known architecture.", 400)
        if quantization and quantization not in KNOWN_QUANTIZATIONS:
            raise AppError("invalid_quantization", "Choose a known ONNX quantization.", 400)
        if compatibility and compatibility not in {
            "LOCAL_READY",
            "LOCAL_COMPATIBLE",
            "LOCAL_CANDIDATE",
            "UNSUPPORTED",
            "GATED",
            "UNKNOWN",
        }:
            raise AppError("invalid_compatibility", "Choose a local compatibility state.", 400)
        if sort not in {"downloads", "likes", "last_modified", "size"}:
            raise AppError("invalid_sort", "Sort by downloads, likes, last_modified or size.", 400)
        if max_size_mb is not None and (max_size_mb < 1 or max_size_mb > 50_000):
            raise AppError("invalid_size", "The size limit is not valid.", 400)
        limit = max(1, min(int(limit), 24))
        key = json.dumps(
            {
                "q": search,
                "architecture": architecture,
                "quantization": quantization,
                "compatibility": compatibility,
                "max_size_mb": max_size_mb,
                "sort": sort,
                "limit": limit,
            },
            sort_keys=True,
        )

        async def load() -> dict[str, Any]:
            params: list[tuple[str, str]] = [
                ("filter", "onnx"),
                ("pipeline_tag", "text-generation"),
                ("sort", "downloads" if sort == "size" else sort),
                ("direction", "-1"),
                ("limit", str(min(30, max(limit * 2, 12)))),
            ]
            if search:
                params.append(("search", search))
            for field in ("author", "pipeline_tag", "library_name", "tags", "downloads", "likes", "lastModified", "gated", "cardData", "safetensors", "sha"):
                params.append(("expand", field))
            response = await self._get(f"{HUB_BASE}/api/models", params=params)
            try:
                if response.status_code != 200:
                    if response.status_code == 429:
                        raise ProviderError("hub_rate_limited", "The Hugging Face rate limit is reached.", 429)
                    raise ProviderError("hub_error", "The Hugging Face Hub request failed.", 502)
                payload = response.json()
            except (ValueError, UnicodeError) as exc:
                raise ProviderError("hub_error", "The Hugging Face Hub returned an invalid response.", 502) from exc
            finally:
                await response.aclose()
            if not isinstance(payload, list):
                raise ProviderError("hub_error", "The Hugging Face Hub returned an invalid response.", 502)

            semaphore = asyncio.Semaphore(5)

            async def inspect(entry: dict[str, Any]) -> dict[str, Any] | None:
                async with semaphore:
                    try:
                        return await self._inspect(entry, deep=True)
                    except (AppError, ProviderError):
                        return await self._inspect(entry, deep=False)

            items = [
                item
                for item in await asyncio.gather(*(inspect(entry) for entry in payload if isinstance(entry, dict)))
                if item is not None
            ]
            if architecture:
                items = [item for item in items if item["model_type"] == architecture or item["architecture"] == architecture]
            if quantization:
                items = [item for item in items if any(q["name"] == quantization for q in item["quantizations"])]
            if compatibility:
                items = [item for item in items if item["compatibility"] == compatibility]
            if max_size_mb is not None:
                items = [
                    item
                    for item in items
                    if item["download_bytes"] is not None and item["download_bytes"] <= max_size_mb * 1_000_000
                ]
            if sort == "size":
                items.sort(key=lambda item: item["download_bytes"] or 10**15)
            elif sort == "likes":
                items.sort(key=lambda item: item["likes"] or 0, reverse=True)
            elif sort == "last_modified":
                items.sort(key=lambda item: item["last_modified"] or "", reverse=True)
            else:
                items.sort(key=lambda item: item["downloads"] or 0, reverse=True)
            items = items[:limit]
            return {
                "items": items,
                "next_cursor": None,
                "page_size": len(items),
                "filters": {
                    "q": search or None,
                    "architecture": architecture,
                    "quantization": quantization,
                    "compatibility": compatibility,
                    "max_size_mb": max_size_mb,
                    "sort": sort,
                },
            }

        value, cached = await self._cached(key, load)
        return {**value, "cached": cached, "source": "huggingface"}

    async def detail(self, model_id: str) -> dict[str, Any]:
        if not valid_model_id(model_id):
            raise AppError("invalid_model_id", "Use a repository id such as org/model.", 400)
        key = f"detail:{model_id}"

        async def load() -> dict[str, Any]:
            response = await self._get(f"{HUB_BASE}/api/models/{model_id}")
            try:
                if response.status_code != 200:
                    if response.status_code == 404:
                        raise AppError("model_not_found", "That model repository does not exist.", 404)
                    raise ProviderError("hub_error", "The Hugging Face Hub request failed.", 502)
                payload = response.json()
            except (ValueError, UnicodeError) as exc:
                raise ProviderError("hub_error", "The Hugging Face Hub returned an invalid response.", 502) from exc
            finally:
                await response.aclose()
            if not isinstance(payload, dict):
                raise ProviderError("hub_error", "The Hugging Face Hub returned an invalid response.", 502)
            model = await self._inspect(payload, deep=True)
            return {
                "model": model,
                "repository_url": model["repository_url"],
                "revision": model["revision"],
                "installable": model["installable"],
                "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }

        value, cached = await self._cached(key, load)
        return {**value, "cached": cached}

    async def aclose(self) -> None:
        if self._owned is not None:
            await self._owned.aclose()
            self._owned = None
