"""Document URLs: what is refused, and that a fetch goes where it was checked."""

import asyncio
from collections.abc import Callable

import httpx
import pytest

from vendorgate.ingest import DocumentFetcher, FetchError
from vendorgate.ingest.fetch import is_public

PUBLIC = "93.184.215.14"
DNS = {"vendor.example": [PUBLIC], "docs.vendor.example": [PUBLIC]}

type Handler = Callable[[httpx.Request], httpx.Response]


def fetcher(
    handler: Handler, dns: dict[str, list[str]] | None = None, **limits: float
) -> DocumentFetcher:
    table = DNS | (dns or {})

    async def resolve(host: str) -> list[str]:
        if host not in table:
            raise OSError("no such host")
        return table[host]

    return DocumentFetcher(
        timeout_s=limits.get("timeout_s", 5),
        max_bytes=int(limits.get("max_bytes", 1_000)),
        max_redirects=int(limits.get("max_redirects", 2)),
        resolve=resolve,
        transport=httpx.MockTransport(handler),
    )


def pdf(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"%PDF-1.7 ...", headers={"content-type": "application/pdf"})


async def test_fetches_from_the_checked_address_with_the_original_host() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return pdf(request)

    body = await fetcher(handler).fetch("https://vendor.example/msa.pdf?v=2")

    assert body.startswith(b"%PDF-")
    assert seen[0].url.host == PUBLIC
    assert seen[0].url.raw_path == b"/msa.pdf?v=2"
    assert seen[0].headers["host"] == "vendor.example"
    assert seen[0].extensions["sni_hostname"] == "vendor.example"


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://vendor.example/msa.pdf", "only https"),
        ("ftp://vendor.example/msa.pdf", "only https"),
        ("https://user:pw@vendor.example/msa.pdf", "credentials"),
        ("https://vendor.example:8443/msa.pdf", "default https port"),
        ("https:///msa.pdf", "no host"),
        ("https://vendor.example:99999/", "not a valid URL"),
        ("https://unknown.example/msa.pdf", "could not resolve"),
    ],
)
async def test_refuses_urls_that_break_the_rules(url: str, reason: str) -> None:
    with pytest.raises(FetchError, match=reason):
        await fetcher(pdf).fetch(url)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",  # noqa: S104 - an address to refuse, not to bind
        "224.0.0.1",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
    ],
)
async def test_refuses_hosts_that_resolve_to_non_public_addresses(address: str) -> None:
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return pdf(request)

    with pytest.raises(FetchError, match="non-public address"):
        await fetcher(handler, {"internal.example": [address]}).fetch("https://internal.example/")
    assert called == []


async def test_one_non_public_address_among_public_ones_is_enough_to_refuse() -> None:
    with pytest.raises(FetchError, match="non-public"):
        await fetcher(pdf, {"mixed.example": [PUBLIC, "10.0.0.1"]}).fetch("https://mixed.example/")


async def test_ip_literal_hosts_are_checked_too() -> None:
    with pytest.raises(FetchError, match="non-public"):
        await fetcher(pdf, {"169.254.169.254": ["169.254.169.254"]}).fetch(
            "https://169.254.169.254/latest/meta-data/"
        )


async def test_follows_a_redirect_and_checks_its_target() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(302, headers={"location": "https://docs.vendor.example/new"})
        return pdf(request)

    assert (await fetcher(handler).fetch("https://vendor.example/old")).startswith(b"%PDF-")


async def test_refuses_a_redirect_to_an_internal_host() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://internal.example/admin"})

    with pytest.raises(FetchError, match="non-public"):
        await fetcher(handler, {"internal.example": ["10.0.0.5"]}).fetch("https://vendor.example/")


async def test_refuses_a_redirect_to_plain_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "http://vendor.example/msa.pdf"})

    with pytest.raises(FetchError, match="only https"):
        await fetcher(handler).fetch("https://vendor.example/")


async def test_stops_after_too_many_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/again"})

    with pytest.raises(FetchError, match="more than 2 redirects"):
        await fetcher(handler).fetch("https://vendor.example/")


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(404), "answered 404"),
        (
            httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}),
            "text/html",
        ),
        (httpx.Response(200, content=b"x"), "missing"),
    ],
)
async def test_refuses_errors_and_other_content_types(
    response: httpx.Response, reason: str
) -> None:
    with pytest.raises(FetchError, match=reason):
        await fetcher(lambda _: response).fetch("https://vendor.example/msa.pdf")


async def test_stops_reading_past_the_size_limit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"a" * 2_000, headers={"content-type": "text/plain"})

    with pytest.raises(FetchError, match="larger than 1000 bytes"):
        await fetcher(handler).fetch("https://vendor.example/terms.txt")


async def test_gives_up_at_the_deadline() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1)
        return pdf(request)

    slow_fetcher = DocumentFetcher(
        timeout_s=0.05,
        max_bytes=1_000,
        max_redirects=0,
        resolve=lambda _: _resolved([PUBLIC]),
        transport=httpx.MockTransport(slow),
    )
    with pytest.raises(FetchError, match=r"longer than 0\.05s"):
        await slow_fetcher.fetch("https://vendor.example/msa.pdf")


async def test_connection_failures_are_fetch_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(FetchError, match="ConnectError"):
        await fetcher(handler).fetch("https://vendor.example/msa.pdf")


def test_garbage_is_not_a_public_address() -> None:
    assert not is_public("not-an-ip")
    assert is_public(PUBLIC)
    assert is_public("2606:4700::1111")


async def _resolved(addresses: list[str]) -> list[str]:
    return addresses
