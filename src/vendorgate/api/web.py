"""Serving the built web UI (web/dist) from the API's own origin (ADR-0020)."""

from pathlib import Path

from fastapi import FastAPI
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from vendorgate.common.logging import get_logger

log = get_logger(__name__)

# The UI loads nothing from other origins and runs no inline script, so a
# 'self'-only policy holds. Vendor text is rendered as text, never as HTML.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)
_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class WebFiles(StaticFiles):
    """Static files with the UI's security headers and cache rules.

    Vite fingerprints everything under assets/, so those are cached for good;
    index.html is revalidated so a new build is picked up at once.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.update(_HEADERS)
        immutable = path.startswith("assets/")
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if immutable else "no-cache"
        )
        return response


def mount_web(app: FastAPI, directory: Path) -> None:
    """Serve the UI at / if it has been built; the API works without it."""
    if not (directory / "index.html").is_file():
        log.info("web_ui_not_built", directory=str(directory))
        return
    app.mount("/", WebFiles(directory=directory, html=True), name="web")
