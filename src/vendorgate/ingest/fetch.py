"""Fetching a vendor document from an HTTPS URL without opening an SSRF hole.

The URL comes from a requester, so it is untrusted (ADR-0019):

- HTTPS on the default port only, with no credentials in the URL.
- Every address the host resolves to must be public. The connection then
  goes to the address that was checked, with the host name used for TLS
  verification (SNI) and the `Host` header, so a second DNS answer cannot
  point the request somewhere else (DNS rebinding).
- Redirects are followed by hand, at most `max_redirects`, and each target
  is checked the same way.
- The body is read in chunks and abandoned past `max_bytes`; the whole
  fetch, redirects included, has one deadline.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urljoin, urlsplit

import httpx

from vendorgate.common.logging import get_logger
from vendorgate.ingest.pdf import DocumentError

log = get_logger(__name__)

type Resolver = Callable[[str], Awaitable[list[str]]]

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
ALLOWED_TYPES = frozenset({"application/pdf", "text/plain"})


class FetchError(DocumentError):
    """A document URL was refused or could not be fetched."""


async def resolve_host(host: str) -> list[str]:
    """Every address `host` resolves to, in resolver order."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


class DocumentFetcher:
    """Downloads one document per call under the rules in the module docstring."""

    def __init__(
        self,
        *,
        timeout_s: float,
        max_bytes: int,
        max_redirects: int,
        resolve: Resolver = resolve_host,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._timeout_s = timeout_s
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects
        self._resolve = resolve
        self._transport = transport

    async def fetch(self, url: str) -> bytes:
        """The body of the document at `url`.

        Raises:
            FetchError: the URL or any redirect target breaks a rule, the
                server answers with an error or a type other than PDF or
                plain text, the body is too large, or the deadline passes.
        """
        try:
            async with (
                asyncio.timeout(self._timeout_s),
                httpx.AsyncClient(transport=self._transport, follow_redirects=False) as http,
            ):
                return await self._follow(http, url)
        except TimeoutError as exc:
            raise FetchError(
                f"fetching the document took longer than {self._timeout_s:g}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise FetchError(f"could not fetch the document: {type(exc).__name__}") from exc

    async def _follow(self, http: httpx.AsyncClient, url: str) -> bytes:
        for _ in range(self._max_redirects + 1):
            host, path = _check_url(url)
            address = await self._public_address(host)
            request = http.build_request(
                "GET",
                _url_for(address, path),
                headers={"Host": host, "Accept": ", ".join(sorted(ALLOWED_TYPES))},
                extensions={"sni_hostname": host},
            )
            response = await http.send(request, stream=True)
            try:
                if response.status_code in _REDIRECTS and "location" in response.headers:
                    url = urljoin(url, response.headers["location"])
                    continue
                log.info("document_fetched", host=host, status=response.status_code)
                return await self._body(response)
            finally:
                await response.aclose()
        raise FetchError(f"more than {self._max_redirects} redirects")

    async def _public_address(self, host: str) -> str:
        try:
            addresses = await self._resolve(host)
        except OSError as exc:
            raise FetchError(f"could not resolve {host}") from exc
        if not addresses:
            raise FetchError(f"could not resolve {host}")
        for address in addresses:
            if not is_public(address):
                log.warning("document_url_refused", host=host, reason="non-public address")
                raise FetchError(f"{host} resolves to a non-public address")
        return addresses[0]

    async def _body(self, response: httpx.Response) -> bytes:
        if response.status_code != 200:
            raise FetchError(f"the server answered {response.status_code}")
        media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if media_type not in ALLOWED_TYPES:
            raise FetchError(f"content type {media_type or 'missing'} is not PDF or plain text")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > self._max_bytes:
                raise FetchError(f"the document is larger than {self._max_bytes} bytes")
        return bytes(body)


def is_public(address: str) -> bool:
    """True for a globally routable unicast address, IPv4-mapped forms included."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _check_url(url: str) -> tuple[str, str]:
    """Host and path-with-query of an allowed URL."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise FetchError("not a valid URL") from exc
    if parts.scheme != "https":
        raise FetchError("only https URLs are allowed")
    if parts.username is not None or parts.password is not None:
        raise FetchError("URLs with credentials are not allowed")
    if port not in (None, 443):
        raise FetchError("only the default https port is allowed")
    if not parts.hostname:
        raise FetchError("the URL has no host")
    path = parts.path or "/"
    return parts.hostname, f"{path}?{parts.query}" if parts.query else path


def _url_for(address: str, path: str) -> str:
    host = f"[{address}]" if ":" in address else address
    return f"https://{host}{path}"
