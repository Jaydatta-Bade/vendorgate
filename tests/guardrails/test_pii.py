import pytest

from vendorgate.guardrails import PresidioRedactor, TextKind

CONTACT_DETAILS = (
    "Mail jane.doe@acme-mail.com, call +44 20 7946 0958, pay IBAN DE89370400440532013000, "
    "card 4111 1111 1111 1111, from 192.168.10.4."
)


@pytest.fixture(scope="module")
def redactor() -> PresidioRedactor:
    return PresidioRedactor()


@pytest.mark.parametrize("kind", list(TextKind))
def test_redacts_contact_and_payment_details(redactor: PresidioRedactor, kind: TextKind) -> None:
    redacted = redactor.redact(CONTACT_DETAILS, kind)

    for secret in ("jane.doe@", "7946", "DE8937", "4111", "192.168"):
        assert secret not in redacted
    assert "<EMAIL_ADDRESS>" in redacted
    assert "<IBAN_CODE>" in redacted


def test_redacts_names_in_free_text(redactor: PresidioRedactor) -> None:
    redacted = redactor.redact(
        "Please onboard this for Jonas Berg and Maria Lopez.", TextKind.FREE_TEXT
    )

    assert "Jonas" not in redacted
    assert "Lopez" not in redacted
    assert "<PERSON>" in redacted


def test_keeps_technical_terms_in_vendor_documents(redactor: PresidioRedactor) -> None:
    text = "Customer Data is encrypted with AES-256 in AWS eu-west-1."

    assert redactor.redact(text, TextKind.VENDOR_DOCUMENT) == text
