import pytest

from tests.pdfs import blank_pdf, text_pdf
from vendorgate.ingest import DocumentError, pdf_to_text


async def test_extracts_text_from_every_page() -> None:
    text = await pdf_to_text(text_pdf("Liability is capped.", "Data stays in the EU."), max_pages=5)

    assert "Liability is capped." in text
    assert "Data stays in the EU." in text


async def test_refuses_more_pages_than_the_limit() -> None:
    with pytest.raises(DocumentError, match="3 pages; the limit is 2"):
        await pdf_to_text(blank_pdf(3), max_pages=2)


async def test_refuses_a_pdf_without_a_text_layer() -> None:
    with pytest.raises(DocumentError, match="no extractable text"):
        await pdf_to_text(blank_pdf(1), max_pages=5)


async def test_refuses_an_encrypted_pdf() -> None:
    with pytest.raises(DocumentError, match="encrypted"):
        await pdf_to_text(blank_pdf(1, password="secret"), max_pages=5)  # noqa: S106


async def test_refuses_bytes_that_are_not_a_pdf() -> None:
    with pytest.raises(DocumentError, match="not a readable PDF"):
        await pdf_to_text(b"%PDF-1.4 truncated", max_pages=5)
