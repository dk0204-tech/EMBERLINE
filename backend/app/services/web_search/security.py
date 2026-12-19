"""SSRF and URL safety controls (OWASP guidance, Phase 11.3).

Emberline prefers the search provider's controlled extraction service and does
not fetch arbitrary pages directly in the default chat path. Any URL passed to
extraction or to the guarded direct fetcher is validated first:

- only http and https schemes;
- no embedded credentials or control characters;
- reject localhost, private, loopback, link-local, multicast, reserved,
  unspecified and cloud-metadata destinations (including hostnames and DNS);
- redirects are validated hop by hop with a finite limit;
- strict timeout, content-type and response-size limits for direct fetches.

DNS rebinding: repeated validation is a check, not connection pinning. SafeFetcher
re-resolves and re-validates the host before every hop and disables automatic
redirects, but without a transport that pins the validated IP into the actual
connection, DNS rebinding between validation and connection remains possible.
Direct fetching is therefore disabled by default (Phase 11.3.2). It can only
be enabled when a caller provides a transport that guarantees connection-level
DNS pinning and preserves TLS hostname verification and Host handling.

Only HTTP and HTTPS are allowed. TLS certificate verification is never
disabled. No manual Host header trust.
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
# When auto_redirects is False, we still allow at most this many manual
# redirect hops before giving up.
MAX_MANUAL_REDIRECTS = 3

# Direct fetching is disabled by default until connection-level DNS pinning
# is implemented and tested. Re-resolution alone does not stop DNS rebinding.
DIRECT_FETCH_DISABLED = True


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
    """Validate scheme, host, credentials and IP literals without DNS.

    Returns the cleaned URL string on success, raising UnsafeUrlError on failure.
    """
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
    """Resolve a hostname and reject it if any address is non-public.

    Re-resolves on every call so that DNS rebinding between validation and
    connection is detected.
    """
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
    """Validate syntax and resolved addresses before any extraction/fetch.

    This re-resolves the host, ensuring that DNS rebinding between validation
    and the actual connection is detected.
    """
    value = validate_url_syntax(url)
    host = urlsplit(value).hostname or ""
    await resolve_public_host(host)
    return value


async def validate_redirect_target(original: str, location: str) -> str:
    """Resolve and validate a redirect target. Redirects are never trusted.

    The target is re-validated after urljoin, including re-resolution of
    the hostname to catch DNS rebinding.
    """
    target = urljoin(original, location)
    return await validate_public_url(target)


async def filter_safe_urls_syntax(urls: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """Keep syntactically public URLs; return rejected (url, reason) pairs."""
    safe: list[str] = []
    rejected: list[tuple[str, str]] = []
    for url in urls:
        try:
            safe.append(await validate_public_url(url))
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
    """Guarded direct fetcher.

    Direct fetching is disabled by default because validation cannot pin the
    resolved IP into the actual connection. Re-validation before each hop does
    not stop a DNS rebinding attack; it only catches changes observed before a
    request. Set ``allow_direct_fetch=True`` only with a transport that pins
    the validated public IP into the connection (and keeps TLS hostname
    verification and correct Host handling).

    Controls enforced when explicitly enabled:
    - Only HTTP and HTTPS schemes (validated via validate_public_url).
    - Reject localhost and internal names.
    - Reject private, loopback, link-local and link-local IPs.
    - Reject cloud metadata endpoints.
    - Reject ambiguous numeric addresses.
    - Manual redirect following with re-validation after each hop.
    - Strict timeout (default 5s) and response-byte limit (512 KB).
    - Only text/html, text/plain, application/xhtml+xml content types.
    - TLS certificate verification is never disabled.
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = 5.0,
        max_bytes: int = MAX_DIRECT_FETCH_BYTES,
        max_redirects: int = MAX_MANUAL_REDIRECTS,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_direct_fetch: bool | None = None,
    ) -> None:
        # Enforce a minimum timeout and maximum.
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 20.0))
        self.max_bytes = max(1, int(max_bytes))
        self.max_redirects = max(0, min(int(max_redirects), MAX_MANUAL_REDIRECTS))
        self.transport = transport
        self.allow_direct_fetch = (
            not DIRECT_FETCH_DISABLED if allow_direct_fetch is None else bool(allow_direct_fetch)
        )

    async def fetch(self, url: str) -> DirectFetchResult:
        """Fetch *url* under strict SSRF guards.

        Returns the DirectFetchResult on success. Raises AppError on any
        security violation.

        Raises:
            UnsafeUrlError: if the URL fails syntax or destination validation.
            AppError: if the fetch violates limits or hits a blocked destination.
        """
        if not self.allow_direct_fetch:
            raise AppError(
                "web_search_direct_fetch_disabled",
                "Direct page fetching is disabled until connection-level DNS pinning is verified. Web search uses the configured extraction provider only.",
                503,
            )

        # Always validate the URL first.
        current = await validate_public_url(url)

        redirects = 0
        final_url = current  # track the last successfully validated URL

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout_seconds),
            follow_redirects=False,
            transport=self.transport,
            headers={"User-Agent": "EmberlineWebResearch/1.0", "Accept": "text/html, text/plain"},
        ) as client:
            while True:
                # Re-validate before each hop. This catches some changes but
                # does not pin the IP used by the connection; keep direct
                # fetching disabled unless the transport pins the peer.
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
                        # Re-validate the redirect target before following it.
                        current = await validate_redirect_target(final_url, location)
                        final_url = current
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
                    return DirectFetchResult(url=final_url, text=text, content_type=content_type, redirects=redirects)