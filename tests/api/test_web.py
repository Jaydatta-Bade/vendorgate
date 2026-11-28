"""The built UI is served from the API's origin with its security headers."""

from pathlib import Path

import httpx
from fastapi import FastAPI

from vendorgate.api.web import CONTENT_SECURITY_POLICY, mount_web


def app_with_ui(directory: Path) -> FastAPI:
    app = FastAPI()

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    mount_web(app, directory)
    return app


def built_ui(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>VendorGate</title>")
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)")
    return tmp_path


async def get(app: FastAPI, path: str) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(path)


async def test_serves_the_page_with_a_self_only_content_security_policy(tmp_path: Path) -> None:
    response = await get(app_with_ui(built_ui(tmp_path)), "/")

    assert response.status_code == 200
    assert "VendorGate" in response.text
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert "script-src 'self'" in CONTENT_SECURITY_POLICY
    assert "unsafe-inline" not in CONTENT_SECURITY_POLICY
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-cache"


async def test_fingerprinted_assets_are_cached_for_good(tmp_path: Path) -> None:
    response = await get(app_with_ui(built_ui(tmp_path)), "/assets/index-abc123.js")

    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


async def test_api_routes_win_over_the_ui(tmp_path: Path) -> None:
    response = await get(app_with_ui(built_ui(tmp_path)), "/healthz")

    assert response.json() == {"status": "ok"}


async def test_without_a_build_the_api_runs_alone(tmp_path: Path) -> None:
    app = app_with_ui(tmp_path / "missing")

    assert (await get(app, "/")).status_code == 404
    assert (await get(app, "/healthz")).status_code == 200
