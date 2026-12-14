"""Hugging Face Model Hub discovery.

This service is deliberately separate from the executable model catalogue.
It reads public Hub metadata and the Inference Providers model list. It never
calls chat, never downloads weights and never changes the provider registry.

Security rules:
- outbound hosts are fixed (huggingface.co and router.huggingface.co);
- model ids, filters, sorts, limits and cursors are validated before use;
- the HF token is sent only to those hosts and never returned or logged;
- upstream error bodies are not returned to the caller.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from app.core.config import Settings
from app.core.errors import AppError, ProviderError

logger = logging.getLogger("emberline.model_hub")

HUB_BASE = "https://huggingface.co"
ROUTER_BASE = "https://router.huggingface.co"

MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
AUTHOR = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
CURSOR = re.compile(r"^[A-Za-z0-9_=+%/-]{1,2048}$")
LICENSE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,48}$")
SEARCH = re.compile(r"^[\w \-.:/'@+]{1,100}$", re.UNICODE)

# Pipeline tags the existing Emberline chat adapter can actually route.
CHAT_TASKS = frozenset(
    {"text-generation", "text2text-generation", "conversational", "image-text-to-text"}
)
# Audio pipeline tags Emberline can discover. They never enter the text-chat
# selector. Hosted ASR is executable only for the operator allowlist; TTS and
# audio understanding remain discovery-only in this release.
AUDIO_ASR_TASKS = frozenset({"automatic-speech-recognition"})
AUDIO_TASKS = frozenset(
    {
        "automatic-speech-recognition",
        "text-to-speech",
        "text-to-audio",
        "audio-classification",
        "audio-to-audio",
        "voice-activity-detection",
        "audio-text-to-text",
    }
)
# Model families Emberline has no execution path for.
UNSUPPORTED_TASKS = frozenset(
    {
        "feature-extraction",
        "sentence-similarity",
        "text-classification",
        "token-classification",
        "fill-mask",
        "zero-shot-classification",
        "table-question-answering",
        "question-answering",
        "summarization",
        "translation",
        "text-to-image",
        "image-to-image",
        "image-to-video",
        "text-to-video",
        "video-classification",
        "unconditional-image-generation",
        "image-classification",
        "image-segmentation",
        "object-detection",
        "depth-estimation",
        "mask-generation",
        "zero-shot-image-classification",
        "zero-shot-object-detection",
        "image-feature-extraction",
        "keypoint-detection",
        "visual-question-answering",
        "document-question-answering",
        "video-text-to-text",
        "reinforcement-learning",
        "robotics",
        "tabular-classification",
        "tabular-regression",
        "time-series-forecasting",
        "graph-ml",
    }
)
ALL_TASKS = CHAT_TASKS | AUDIO_TASKS | UNSUPPORTED_TASKS | frozenset(
    {"any-to-any", "image-text-to-text"}
)
LIBRARIES = frozenset(
    {
        "transformers",
        "diffusers",
        "sentence-transformers",
        "timm",
        "gguf",
        "onnx",
        "safetensors",
        "peft",
        "keras",
        "mlx",
        "tf-keras",
        "spacy",
        "fairseq",
        "speechbrain",
        "asteroid",
        "espnet",
        "paddlepaddle",
        "open_clip",
        "graphcore",
        "joblib",
        "stanza",
        "mindspore",
        "tensorflowtts",
    }
)
# Provider names present in the public Inference Providers model list.
PROVIDER_NAMES = frozenset(
    {
        "all",
        "hf-inference",
        "amazon-bedrock",
        "azure",
        "baseten",
        "cerebras",
        "cloudflare",
        "cohere",
        "coreweave",
        "crusoe",
        "decart",
        "deepinfra",
        "digitalocean",
        "doubleword",
        "featherless-ai",
        "fireworks-ai",
        "friendli",
        "google-vertex",
        "groq",
        "inceptron",
        "inferact-vllm",
        "inference-net",
        "io-net",
        "ionstream",
        "liquid",
        "makora",
        "mistral",
        "modal",
        "modelrun",
        "morph",
        "near-ai",
        "nebius",
        "nextbit",
        "novita",
        "nscale",
        "open-inference",
        "parasail",
        "pareto-inference",
        "particle-ai",
        "pearl-research",
        "primalabs",
        "primeintellect",
        "reka",
        "relace",
        "replicate",
        "river",
        "sail-research",
        "sambanova",
        "scaleway",
        "tenstorrent",
        "together",
        "venice",
        "wafer",
        "hyperbolic",
        "fal-ai",
        "black-forest-labs",
    }
)
SORTS = {
    "downloads": "downloads",
    "likes": "likes",
    "trending": "trendingScore",
    "trending_score": "trendingScore",
    "last_modified": "lastModified",
    "lastModified": "lastModified",
    "created": "createdAt",
    "created_at": "createdAt",
    "createdAt": "createdAt",
}
LIST_EXPANDS = (
    "author",
    "pipeline_tag",
    "library_name",
    "tags",
    "downloads",
    "likes",
    "trendingScore",
    "createdAt",
    "lastModified",
    "gated",
    "cardData",
    "safetensors",
    "inferenceProviderMapping",
    "sha",
)
UNSUPPORTED_LICENCES = frozenset({"", "unknown", "other", "unspecified"})
LOCAL_MAX_PARAMETERS = 4_000_000_000
LOCAL_LIBRARIES = frozenset({"transformers", "onnx"})
ROUTER_TTL = 600.0
MAX_CACHE_ENTRIES = 256


def valid_model_id(value: str) -> bool:
    return bool(MODEL_ID.match(value or ""))


def _text(value: object, limit: int = 0) -> str | None:
    if not isinstance(value, str):
        return None
    clean = value.strip()
    if not clean:
        return None
    return clean[:limit] if limit else clean


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, float) and value >= 0:
        return int(value)
    return None


def _licence(payload: dict[str, Any]) -> str | None:
    card = payload.get("cardData")
    if isinstance(card, dict):
        value = _text(card.get("license"), 64)
        if value:
            return value
    tags = payload.get("tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag.lower().startswith("license:"):
                value = tag.split(":", 1)[1].strip()
                if value:
                    return value[:64]
    return None


def _parameters(payload: dict[str, Any]) -> int | None:
    safetensors = payload.get("safetensors")
    if isinstance(safetensors, dict):
        total = safetensors.get("total")
        if isinstance(total, int) and total > 0:
            return total
    return None


def _provider_entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalise a Hub inferenceProviderMapping into a safe list."""
    mapping = payload.get("inferenceProviderMapping")
    entries: list[dict[str, Any]] = []
    if isinstance(mapping, dict):
        iterable = mapping.items()
    elif isinstance(mapping, list):
        iterable = ((entry.get("provider"), entry) for entry in mapping if isinstance(entry, dict))
    else:
        return entries
    for name, entry in iterable:
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        status = _text(entry.get("status"), 20) or "unknown"
        entries.append(
            {
                "name": name[:40],
                "status": status,
                "provider_model_id": _text(entry.get("providerId"), 200),
                "task": _text(entry.get("task"), 64),
                "context_length": _positive_int(entry.get("context_length")),
                "max_completion_tokens": _positive_int(entry.get("max_completion_tokens")),
                "pricing": None,
                "supported_parameters": [],
                "supports_tools": None,
                "is_free": None,
            }
        )
    return entries


def _router_entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalise one router /v1/models provider list."""
    providers = payload.get("providers")
    if not isinstance(providers, list):
        return []
    entries: list[dict[str, Any]] = []
    for entry in providers[:40]:
        if not isinstance(entry, dict):
            continue
        name = _text(entry.get("provider"), 40)
        if not name:
            continue
        pricing = entry.get("pricing")
        price: dict[str, float] | None = None
        if isinstance(pricing, dict):
            price = {
                key: float(pricing[key])
                for key in ("input", "output")
                if isinstance(pricing.get(key), (int, float))
                and not isinstance(pricing.get(key), bool)
            } or None
        parameters = entry.get("supported_parameters")
        entries.append(
            {
                "name": name,
                "status": _text(entry.get("status"), 20) or "unknown",
                "provider_model_id": None,
                "task": None,
                "context_length": _positive_int(entry.get("context_length")),
                "max_completion_tokens": _positive_int(entry.get("max_completion_tokens")),
                "pricing": price,
                "supported_parameters": [
                    item[:40] for item in parameters[:24] if isinstance(item, str)
                ]
                if isinstance(parameters, list)
                else [],
                "supports_tools": entry.get("supports_tools")
                if isinstance(entry.get("supports_tools"), bool)
                else None,
                "is_free": entry.get("is_free") if isinstance(entry.get("is_free"), bool) else None,
            }
        )
    return entries


def _merge_providers(
    hub_entries: list[dict[str, Any]], router_entries: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    by_name = {entry["name"]: entry for entry in hub_entries}
    for entry in router_entries:
        current = by_name.get(entry["name"])
        if current is None:
            by_name[entry["name"]] = entry
            continue
        merged = dict(current)
        for key, value in entry.items():
            if value not in (None, [], {}):
                merged[key] = value
        by_name[entry["name"]] = merged
    return list(by_name.values())


def _local_candidate(
    task: str | None,
    gated: bool,
    parameters: int | None,
    library: str | None,
    licence_supported: bool,
) -> bool:
    """A candidate only. It is not installed, downloaded or declared compatible."""
    if gated or not licence_supported:
        return False
    if task not in {"text-generation", "text2text-generation"}:
        return False
    if parameters is None or parameters > LOCAL_MAX_PARAMETERS:
        return False
    return (library or "").lower() in LOCAL_LIBRARIES


def _audio_local_candidate(
    task: str | None,
    gated: bool,
    parameters: int | None,
    library: str | None,
    licence_supported: bool,
) -> bool:
    """Audio weights that are plausible for a browser-local runtime.

    Emberline does not ship a local audio worker in this release, so this is
    only a candidate signal. It never claims LOCAL READY and never makes a
    model executable.
    """
    if gated or not licence_supported or task not in AUDIO_TASKS:
        return False
    if parameters is None or parameters > LOCAL_MAX_PARAMETERS:
        return False
    return (library or "").lower() in LOCAL_LIBRARIES


def _parameter_bound(value: int) -> str:
    """Hub `num_parameters` bounds use compact units such as 500M or 4B."""
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:g}B"
    if value >= 1_000_000:
        return f"{value / 1_000_000:g}M"
    if value >= 1_000:
        return f"{value / 1_000:g}K"
    return str(value)


def extract_cursor(link_header: str | None) -> str | None:
    """Read only the cursor from a Link header. Never follow an arbitrary URL."""
    if not link_header:
        return None
    for part in link_header.split(","):
        match = re.search(r'<([^>]+)>\s*;\s*rel="next"', part)
        if not match:
            continue
        url = urlsplit(match.group(1))
        if url.scheme != "https" or url.hostname != "huggingface.co":
            return None
        values = parse_qs(url.query).get("cursor")
        if values and CURSOR.match(values[0]):
            return values[0]
        return None
    return None


def _safe_summary(text: str, limit: int = 700) -> str | None:
    """Turn a model card into bounded plain text. Remote content is untrusted."""
    body = text.replace("\r\n", "\n")
    if body.startswith("---"):
        end = body.find("\n---", 3)
        if end != -1:
            body = body[end + 4 :]
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", body)  # images
    body = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", body)  # links keep their label
    # Remove script/style bodies before stripping tags, so their text never
    # reaches the client either.
    body = re.sub(
        r"<(script|style)[^>]*>.*?</\1>",
        " ",
        body,
        flags=re.DOTALL | re.IGNORECASE,
    )
    body = re.sub(r"<[^>]+>", " ", body)  # never pass HTML through
    body = re.sub(r"^[ \t]*#{1,6}[ \t]*", "", body, flags=re.MULTILINE)
    body = re.sub(r"[`*_>|]+", " ", body)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    if not clean_text(body):
        return None
    return body[:limit].strip()


def clean_text(value: str) -> bool:
    return bool(value and any(character.isalnum() for character in value))


class _TTLCache:
    def __init__(self, max_entries: int = MAX_CACHE_ENTRIES) -> None:
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._max = max_entries

    def get(self, key: str, ttl: float) -> Any | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if time.monotonic() >= expires:
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: Any, ttl: float) -> None:
        self._data[key] = (time.monotonic() + ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)


class ModelHubService:
    """Public discovery. Reads metadata only; no inference and no weights."""

    def __init__(
        self, settings: Settings, client: httpx.AsyncClient | None = None
    ) -> None:
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None
        self._cache = _TTLCache()
        self._locks: dict[str, asyncio.Lock] = {}

    @property
    def cache_ttl(self) -> float:
        return max(30.0, float(self.settings.hub_cache_ttl_seconds))

    @property
    def timeout(self) -> float:
        return max(2.0, min(float(self.settings.hub_request_timeout_seconds), 30.0))

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=5.0),
                follow_redirects=False,
            )
        return self._owned_client

    def _headers(self, *, accept: str = "application/json") -> dict[str, str]:
        headers = {"Accept": accept, "User-Agent": "Emberline-Model-Hub/1.0"}
        if self.settings.hf_token:
            headers["Authorization"] = f"Bearer {self.settings.hf_token}"
        return headers

    async def _cached(self, key: str, loader) -> tuple[Any, bool]:
        cached = self._cache.get(key, self.cache_ttl)
        if cached is not None:
            return cached, True
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        async with lock:
            cached = self._cache.get(key, self.cache_ttl)
            if cached is not None:
                return cached, True
            value = await loader()
            self._cache.set(key, value, self.cache_ttl)
            if len(self._locks) > MAX_CACHE_ENTRIES * 2:
                self._locks = {k: v for k, v in self._locks.items() if v.locked()}
            return value, False

    # ------------------------------ validation ------------------------------

    def _validate_query(
        self,
        q: str | None,
        task: str | None,
        author: str | None,
        provider: str | None,
        library: str | None,
        licence: str | None,
        sort: str,
        limit: int,
        cursor: str | None,
        min_parameters: int | None = None,
        max_parameters: int | None = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if q is not None and q.strip():
            clean = " ".join(q.split())
            if len(clean) > 100 or not SEARCH.match(clean):
                raise AppError("invalid_search", "The search text is not valid.", 400)
            query["q"] = clean
        if task:
            if task not in ALL_TASKS:
                raise AppError("invalid_task", "Choose a supported pipeline task.", 400)
            query["task"] = task
        if author:
            if not AUTHOR.match(author):
                raise AppError("invalid_author", "The author filter is not valid.", 400)
            query["author"] = author
        if provider:
            if provider not in PROVIDER_NAMES:
                raise AppError("invalid_provider", "Choose a known inference provider.", 400)
            query["provider"] = provider
        if library:
            if library not in LIBRARIES:
                raise AppError("invalid_library", "Choose a supported library.", 400)
            query["library"] = library
        if licence:
            if not LICENSE.match(licence):
                raise AppError("invalid_licence", "The licence filter is not valid.", 400)
            query["licence"] = licence
        chosen_sort = SORTS.get(sort)
        if chosen_sort is None:
            raise AppError(
                "invalid_sort",
                "Sort by downloads, likes, trending, last_modified or created.",
                400,
            )
        if min_parameters is not None:
            if min_parameters < 0 or min_parameters > 10**13:
                raise AppError("invalid_parameters", "The parameter size filter is not valid.", 400)
            query["min_parameters"] = int(min_parameters)
        if max_parameters is not None:
            if max_parameters < 0 or max_parameters > 10**13:
                raise AppError("invalid_parameters", "The parameter size filter is not valid.", 400)
            query["max_parameters"] = int(max_parameters)
        if (
            "min_parameters" in query
            and "max_parameters" in query
            and query["min_parameters"] > query["max_parameters"]
        ):
            raise AppError(
                "invalid_parameters", "The minimum size exceeds the maximum size.", 400
            )
        query["sort"] = chosen_sort
        query["limit"] = max(1, min(int(limit), 50))
        if cursor:
            if not CURSOR.match(cursor):
                raise AppError("invalid_cursor", "The page cursor is not valid.", 400)
            query["cursor"] = cursor
        return query

    # -------------------------------- upstream -------------------------------

    async def _request(self, url: str, *, params: list[tuple[str, str]] | None = None,
                       headers: dict[str, str] | None = None) -> httpx.Response:
        """GET with one bounded retry for transient failures."""
        client = await self._get_client()
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = await client.get(
                    url, params=params, headers=headers or self._headers()
                )
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt == 0:
                    continue
                raise ProviderError(
                    "hub_timeout", "The Hugging Face Hub did not answer in time.", 504
                ) from exc
            except httpx.TransportError as exc:
                last_error = exc
                if attempt == 0:
                    continue
                raise ProviderError(
                    "hub_unavailable", "The Hugging Face Hub is unreachable.", 503
                ) from exc
            if response.status_code in (502, 503, 504) and attempt == 0:
                await response.aclose()
                continue
            return response
        raise ProviderError("hub_unavailable", "The Hugging Face Hub is unreachable.", 503) from last_error

    async def _router_models(self) -> dict[str, dict[str, Any]]:
        cached = self._cache.get("router:models", ROUTER_TTL)
        if cached is not None:
            return cached
        try:
            response = await self._request(f"{ROUTER_BASE}/v1/models")
            if response.status_code != 200:
                logger.warning("hub_router_models_failed status=%s", response.status_code)
                await response.aclose()
                return {}
            payload = response.json()
        except (ProviderError, ValueError):
            return {}
        models: dict[str, dict[str, Any]] = {}
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list):
            for entry in data:
                if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                    models[entry["id"]] = entry
        self._cache.set("router:models", models, ROUTER_TTL)
        return models

    # ------------------------------ normalisation ----------------------------

    def _normalise(
        self, payload: dict[str, Any], router_entry: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        model_id = payload.get("id")
        if not isinstance(model_id, str) or not valid_model_id(model_id):
            return None
        task = _text(payload.get("pipeline_tag"), 64)
        library = _text(payload.get("library_name"), 64)
        licence = _licence(payload)
        gated_value = payload.get("gated")
        gated = bool(gated_value) and gated_value not in ("false", False)
        parameters = _parameters(payload)
        providers = _merge_providers(
            _provider_entries(payload),
            _router_entries(router_entry or {}),
        )
        hosted_available = any(p.get("status") == "live" for p in providers)
        licence_supported = bool(licence) and licence.lower() not in UNSUPPORTED_LICENCES
        hosted_ready = (
            not gated
            and task in CHAT_TASKS
            and hosted_available
            and licence_supported
        )
        audio_allowlisted = model_id in self.settings.hf_audio_allowed_models_list
        audio_hosted_ready = (
            not gated
            and task in AUDIO_ASR_TASKS
            and audio_allowlisted
            and hosted_available
            and licence_supported
            and self.settings.hf_audio_configured
        )
        local_candidate = _local_candidate(
            task, gated, parameters, library, licence_supported
        )
        audio_local_candidate = _audio_local_candidate(
            task, gated, parameters, library, licence_supported
        )

        if gated:
            compatibility = "GATED"
        elif task in AUDIO_TASKS:
            if audio_hosted_ready:
                compatibility = "HOSTED READY"
            elif audio_local_candidate:
                compatibility = "LOCAL CANDIDATE"
            else:
                compatibility = "DISCOVERABLE"
        elif task in UNSUPPORTED_TASKS or (task and task not in CHAT_TASKS):
            compatibility = "UNSUPPORTED"
        elif hosted_ready:
            compatibility = "HOSTED READY"
        elif local_candidate:
            compatibility = "LOCAL CANDIDATE"
        elif task in CHAT_TASKS:
            compatibility = "DISCOVERABLE"
        else:
            compatibility = "UNKNOWN"

        tags = payload.get("tags")
        safe_tags = [tag[:64] for tag in tags[:30] if isinstance(tag, str)] if isinstance(tags, list) else []
        return {
            "id": model_id,
            "author": _text(payload.get("author"), 96) or model_id.split("/", 1)[0],
            "task": task,
            "library": library,
            "licence": licence,
            "gated": gated,
            "downloads": _positive_int(payload.get("downloads")),
            "likes": _positive_int(payload.get("likes")),
            "trending_score": _positive_int(payload.get("trendingScore")),
            "created_at": _text(payload.get("createdAt"), 40),
            "last_modified": _text(payload.get("lastModified"), 40),
            "parameters": parameters,
            "revision": _text(payload.get("sha"), 64),
            "tags": safe_tags,
            "repository_url": f"{HUB_BASE}/{model_id}",
            "providers": providers,
            "provider_count": sum(1 for p in providers if p.get("status") == "live"),
            "hosted_available": hosted_available,
            "hosted_ready": hosted_ready,
            "audio_hosted_ready": audio_hosted_ready,
            "audio_allowlisted": audio_allowlisted,
            "audio_local_candidate": audio_local_candidate,
            "audio_task": task in AUDIO_TASKS,
            "executable_audio": audio_hosted_ready,
            "local_candidate": local_candidate,
            "licence_supported": licence_supported,
            "compatibility": compatibility,
        }

    async def _load_page(self, query: dict[str, Any]) -> dict[str, Any]:
        params: list[tuple[str, str]] = []
        if query.get("q"):
            params.append(("search", query["q"]))
        if query.get("author"):
            params.append(("author", query["author"]))
        if query.get("task"):
            params.append(("pipeline_tag", query["task"]))
        if query.get("library"):
            params.append(("library", query["library"]))
        if query.get("provider"):
            params.append(("inference_provider", query["provider"]))
        if query.get("licence"):
            params.append(("filter", f"license:{query['licence']}"))
        bounds: list[str] = []
        if "min_parameters" in query:
            bounds.append(f"min:{_parameter_bound(query['min_parameters'])}")
        if "max_parameters" in query:
            bounds.append(f"max:{_parameter_bound(query['max_parameters'])}")
        if bounds:
            params.append(("num_parameters", ",".join(bounds)))
        params.append(("sort", query["sort"]))
        params.append(("direction", "-1"))
        params.append(("limit", str(query["limit"])))
        if query.get("cursor"):
            params.append(("cursor", query["cursor"]))
        for field in LIST_EXPANDS:
            params.append(("expand", field))

        response = await self._request(f"{HUB_BASE}/api/models", params=params)
        if response.status_code != 200:
            logger.warning("hub_search_failed status=%s", response.status_code)
            await response.aclose()
            if response.status_code == 429:
                raise ProviderError(
                    "hub_rate_limited", "The Hugging Face rate limit is reached.", 429
                )
            if response.status_code in (401, 403):
                raise ProviderError(
                    "hub_auth_failed", "The Hugging Face Hub rejected the request.", 502
                )
            if response.status_code >= 500:
                raise ProviderError(
                    "hub_unavailable", "The Hugging Face Hub is temporarily unavailable.", 503
                )
            raise ProviderError("hub_error", "The Hugging Face Hub request failed.", 502)
        try:
            raw = response.json()
        except ValueError as exc:
            raise ProviderError(
                "hub_error", "The Hugging Face Hub returned an invalid response.", 502
            ) from exc
        finally:
            await response.aclose()
        if not isinstance(raw, list):
            raise ProviderError(
                "hub_error", "The Hugging Face Hub returned an invalid response.", 502
            )

        router_models = await self._router_models()
        items = [
            normalised
            for normalised in (
                self._normalise(entry, router_models.get(entry.get("id")))
                for entry in raw
                if isinstance(entry, dict)
            )
            if normalised is not None
        ]
        return {
            "items": items,
            "next_cursor": extract_cursor(response.headers.get("link")),
            "page_size": len(items),
            "total": None,
            "sort": query["sort"],
            "filters": {
                key: query.get(key)
                for key in (
                    "q",
                    "task",
                    "author",
                    "provider",
                    "library",
                    "licence",
                    "min_parameters",
                    "max_parameters",
                )
            },
        }

    async def discover(
        self,
        *,
        q: str | None = None,
        task: str | None = None,
        author: str | None = None,
        provider: str | None = None,
        library: str | None = None,
        licence: str | None = None,
        sort: str = "downloads",
        limit: int = 20,
        cursor: str | None = None,
        min_parameters: int | None = None,
        max_parameters: int | None = None,
    ) -> dict[str, Any]:
        query = self._validate_query(
            q,
            task,
            author,
            provider,
            library,
            licence,
            sort,
            limit,
            cursor,
            min_parameters,
            max_parameters,
        )
        key = "search:" + json.dumps(query, sort_keys=True, ensure_ascii=True)
        value, cached = await self._cached(key, lambda: self._load_page(query))
        return {**value, "cached": cached}

    async def model_detail(self, model_id: str) -> dict[str, Any]:
        if not valid_model_id(model_id):
            raise AppError(
                "invalid_model_id", "Use a repository id such as org/model.", 400
            )
        key = f"detail:{model_id}"

        async def load() -> dict[str, Any]:
            return await self._load_detail(model_id)

        value, cached = await self._cached(key, load)
        return {**value, "cached": cached}

    async def _readme(self, model_id: str) -> str | None:
        client = await self._get_client()
        try:
            async with client.stream(
                "GET",
                f"{HUB_BASE}/{model_id}/raw/main/README.md",
                headers=self._headers(accept="text/plain"),
            ) as response:
                if response.status_code != 200:
                    return None
                limit = max(4_000, int(self.settings.hub_readme_max_bytes))
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= limit:
                        break
        except (httpx.TimeoutException, httpx.TransportError, ValueError):
            return None
        return b"".join(chunks)[:limit].decode("utf-8", "replace")

    async def _load_detail(self, model_id: str) -> dict[str, Any]:
        response = await self._request(f"{HUB_BASE}/api/models/{model_id}")
        if response.status_code != 200:
            logger.warning("hub_detail_failed status=%s", response.status_code)
            await response.aclose()
            if response.status_code == 404:
                raise AppError(
                    "hub_model_not_found", "That model repository does not exist.", 404
                )
            if response.status_code == 429:
                raise ProviderError(
                    "hub_rate_limited", "The Hugging Face rate limit is reached.", 429
                )
            if response.status_code in (401, 403):
                raise ProviderError(
                    "hub_auth_failed", "The Hugging Face Hub rejected the request.", 502
                )
            raise ProviderError("hub_error", "The Hugging Face Hub request failed.", 502)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                "hub_error", "The Hugging Face Hub returned an invalid response.", 502
            ) from exc
        finally:
            await response.aclose()
        if not isinstance(payload, dict):
            raise ProviderError(
                "hub_error", "The Hugging Face Hub returned an invalid response.", 502
            )

        router_entry = (await self._router_models()).get(model_id)
        model = self._normalise(payload, router_entry)
        if model is None:
            raise ProviderError(
                "hub_error", "The Hugging Face Hub returned an invalid model.", 502
            )

        raw_text = await self._readme(model_id)
        config = payload.get("config")
        safe_config: dict[str, Any] = {}
        if isinstance(config, dict):
            architectures = config.get("architectures")
            if isinstance(architectures, list):
                safe_config["architectures"] = [
                    item[:96] for item in architectures[:8] if isinstance(item, str)
                ]
            for key in ("model_type", "max_position_embeddings", "torch_dtype"):
                value = config.get(key)
                if isinstance(value, str):
                    safe_config[key] = value[:64]
                elif isinstance(value, int) and not isinstance(value, bool):
                    safe_config[key] = value
        info = payload.get("transformersInfo")
        if isinstance(info, dict):
            auto_model = _text(info.get("auto_model"), 96)
            if auto_model:
                safe_config["auto_model"] = auto_model

        files = payload.get("siblings")
        names = [
            item.get("rfilename")[:200]
            for item in files[:60]
            if isinstance(item, dict) and isinstance(item.get("rfilename"), str)
        ] if isinstance(files, list) else []

        model["description"] = _safe_summary(raw_text) if raw_text else None
        model["config"] = safe_config
        model["files"] = names
        model["file_count"] = len(files) if isinstance(files, list) else 0
        model["used_storage"] = _positive_int(payload.get("usedStorage"))
        model["disabled"] = payload.get("disabled") is True
        model["private"] = payload.get("private") is True
        return {"model": model, "repository_url": model["repository_url"]}

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None
