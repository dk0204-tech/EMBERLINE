"""SSRF and URL safety controls (OWASP guidance, Phase 11.3).

Emberline prefers the search provider's controlled extraction service and does
not fetch arbitrary pages directly in the default chat path. Any URL passed to
extraction or to the guarded direct fetcher is validated first:

- only http and https schemes;
- no embedded credentials or control characters;
- reject localhost, private, loopback, link-local, multicast, reserved,
  unspecified and cloud-metadata destinations (including hostnames and DNS);
- redirects are disabled/validated hop by hop with a finite limit;
- strict timeout, content-type and response-size limits for direct fetches.

DNS rebinding: the provider extraction path resolves on Tavily's network, not
ours, and the direct fetcher is not used by default. ``SafeFetcher`` re-resolves
and re-validates the host before every hop and disables automatic redirects;
residual rebinding risk for direct fetching is documented as a limitation.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.errors import AppError

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
    "instance-data",
    "metadata.azure.internal",
    "169.254.169.254",
    "fd00:ec2::254",
}
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".localdomain")
ALLOWED_SCHEMES = {"http", "https"}
DIRECT_FETCH_CONTENT_TYPES = {"text/html", "text/plain", "application/xhtml+xml"}
MAX_URL_LENGTH = 2048
MAX_DIRECT_FETCH_BYTES = 512_000
MAX_REDIRECTS = 3


class UnsafeUrlError(AppError):
    def __init__(self, message: str = "The URL is not a public HTTP or HTTPS address."):
        super().__init__("web_search_url_blocked", message, 400)


def _host_blocked(host: str) -> bool:
    lowered = host.strip().lower().rstrip(".")
    if lowered in BLOCKED_HOSTNAMES:
        return True
    return any(lowered.endswith(suffix) for suffix in BLOCKED_HOST_SUFFIXES)


def is_public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        return False
    if isinstance(address, ipaddress.IPv4Address) and address in ipaddress.ip_network("100.64.0.0/10"):
        return False
    if isinstance(address, ipaddress.IPv6Address):
        mapped = address.ipv4_mapped
        if mapped is not None and not is_public_ip(str(mapped)):
            return False
    return bool(address.is_global)


def validate_url_syntax(url: str) -> str:
    """Validate scheme, host, credentials and IP literals without DNS."""
    if not isinstance(url, str):
        raise UnsafeUrlError()
    value = url.strip()
    if not value or len(value) > MAX_URL_LENGTH:
        raise UnsafeUrlError()
    if any(ord(ch) < 32 or ch.isspace() for ch in value):
        raise UnsafeUrlError()
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise UnsafeUrlError() from exc
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeUrlError("Only public HTTP and HTTPS URLs are allowed.")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("URLs with credentials are not allowed.")
    host = parsed.hostname
    if not host:
        raise UnsafeUrlError()
    if _host_blocked(host):
        raise UnsafeUrlError()
    # Reject ambiguous numeric host forms (decimal, hex, octal, shorthand)
    # that resolvers may interpret as private IPv4 addresses.
    if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", host, re.IGNORECASE):
        raise UnsafeUrlError()
    labels = host.split(".")
    if len(labels) > 1 and all(
        re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", label, re.IGNORECASE) for label in labels
    ):
        try:
            ipaddress.ip_address(host)
        except ValueError as exc:
            raise UnsafeUrlError() from exc
    try:
        port = parsed.port
    except ValueError as exc:
        raise UnsafeUrlError() from exc
    if port is not None and not (1 <= port <= 65535):
        raise UnsafeUrlError()
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None and not is_public_ip(str(literal)):
        raise UnsafeUrlError()
    return value


async def resolve_public_host(host: str) -> list[str]:
    """Resolve a hostname and reject it if any address is non-public."""
    host = host.strip().strip("[]")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not is_public_ip(str(literal)):
            raise UnsafeUrlError()
        return [str(literal)]
    try:
        infos = await asyncio.to_thread(
            socket.getaddrinfo, host, None, type=socket.SOCK_STREAM
        )
    except (socket.gaierror, OSError) as exc:
        raise AppError("web_search_url_unresolved", "The source host could not be resolved.", 400) from exc
    addresses: list[str] = []
    for info in infos:
        address = info[4][0]
        if not is_public_ip(str(address)):
            raise UnsafeUrlError()
        addresses.append(str(address))
    if not addresses:
        raise AppError("web_search_url_unresolved", "The source host could not be resolved.", 400)
    return list(dict.fromkeys(addresses))


async def validate_public_url(url: str) -> str:
    """Validate syntax and resolved addresses before any extraction/fetch."""
    value = validate_url_syntax(url)
    host = urlsplit(value).hostname or ""
    await resolve_public_host(host)
    return value


async def validate_redirect_target(original: str, location: str) -> str:
    """Resolve and validate a redirect target. Redirects are never trusted."""
    target = urljoin(original, location)
    return await validate_public_url(target)


async def filter_safe_urls_syntax(urls: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """Keep syntactically public URLs; return rejected (url, reason) pairs."""
    safe: list[str] = []
    rejected: list[tuple[str, str]] = []
    for url in urls:
        try:
            safe.append(validate_url_syntax(url))
        except UnsafeUrlError as exc:
            rejected.append((str(url)[:200], exc.message))
    return safe, rejected


@dataclass
class DirectFetchResult:
    url: str
    text: str
    content_type: str
    redirects: int = 0


class SafeFetcher:
    """Guarded direct fetcher (not used by default; provider extraction is preferred)."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 5.0,
        max_bytes: int = MAX_DIRECT_FETCH_BYTES,
        max_redirects: int = MAX_REDIRECTS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 20.0))
        self.max_bytes = max(1, int(max_bytes))
        self.max_redirects = max(0, min(int(max_redirects), MAX_REDIRECTS))
        self.transport = transport

    async def fetch(self, url: str) -> DirectFetchResult:
        current = await validate_public_url(url)
        redirects = 0
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout_seconds),
            follow_redirects=False,
            transport=self.transport,
            headers={"User-Agent": "EmberlineWebResearch/1.0", "Accept": "text/html, text/plain"},
        ) as client:
            while True:
                # Re-validate every hop before connecting.
                await validate_public_url(current)
                async with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location or redirects >= self.max_redirects:
                            raise AppError(
                                "web_search_redirect_blocked",
                                "The source redirected too many times or to an invalid location.",
                                502,
                            )
                        redirects += 1
                        current = await validate_redirect_target(current, location)
                        continue
                    if response.status_code >= 400:
                        raise AppError(
                            "web_search_extract_failed",
                            "The source page could not be retrieved.",
                            502,
                        )
                    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if content_type not in DIRECT_FETCH_CONTENT_TYPES:
                        raise AppError(
                            "web_search_unsupported_content",
                            "Only public text and HTML pages can be read.",
                            400,
                        )
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > self.max_bytes:
                            raise AppError(
                                "web_search_content_too_large",
                                "The source page is too large to process.",
                                413,
                            )
                        chunks.append(chunk)
                    text = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
                    return DirectFetchResult(
                        url=current, text=text, content_type=content_type, redirects=redirects
                    )
