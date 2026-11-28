"""Turning a document's bytes into review text."""

from vendorgate.ingest.pdf import DocumentError, pdf_to_text

_PDF_MAGIC = b"%PDF-"


async def document_text(data: bytes, *, max_pages: int, name: str) -> str:
    """Text of a PDF or UTF-8 document, chosen by content, not by declared type.

    Raises:
        DocumentError: the bytes are an unusable PDF or neither PDF nor UTF-8.
    """
    if data.startswith(_PDF_MAGIC):
        return await pdf_to_text(data, max_pages=max_pages)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentError(f"{name} is neither a PDF nor UTF-8 text") from exc
