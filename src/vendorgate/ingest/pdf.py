"""Text extraction from uploaded PDFs."""

import asyncio
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError


class DocumentError(ValueError):
    """An uploaded document could not be turned into usable text."""


async def pdf_to_text(data: bytes, *, max_pages: int) -> str:
    """Extract the text of a PDF without blocking the event loop.

    The page limit is checked before any text is extracted. Scanned PDFs
    without a text layer are refused rather than passed on empty; OCR is out
    of scope.

    Raises:
        DocumentError: the file is not a readable PDF, is encrypted, has too
            many pages, or has no extractable text.
    """
    return await asyncio.to_thread(_extract, data, max_pages)


def _extract(data: bytes, max_pages: int) -> str:
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise DocumentError("encrypted PDFs are not supported")
        if len(reader.pages) > max_pages:
            raise DocumentError(f"PDF has {len(reader.pages)} pages; the limit is {max_pages}")
        text = "\n\n".join(page.extract_text() for page in reader.pages).strip()
    except PdfReadError as exc:
        raise DocumentError(f"not a readable PDF: {exc}") from exc
    if not text:
        raise DocumentError("PDF has no extractable text (scanned documents are not supported)")
    return text
