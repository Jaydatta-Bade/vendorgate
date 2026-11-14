from tests.factories import vendor_request
from vendorgate.api.schemas import SubmissionIn
from vendorgate.domain import DataCategory, ReviewDocuments, VendorRequestDraft

DOCUMENTS = ReviewDocuments(contract_text="Contract.", security_summary="Summary.")


def draft(**overrides: object) -> VendorRequestDraft:
    fields = vendor_request().model_dump(exclude={"request_id", "requester", "submitted_at"})
    return VendorRequestDraft.model_validate(fields | overrides)


def test_fingerprint_ignores_set_order() -> None:
    one = SubmissionIn(
        request=draft(data_categories=[DataCategory.PERSONAL, DataCategory.FINANCIAL]),
        documents=DOCUMENTS,
    )
    other = SubmissionIn(
        request=draft(data_categories=[DataCategory.FINANCIAL, DataCategory.PERSONAL]),
        documents=DOCUMENTS,
    )

    assert one.fingerprint() == other.fingerprint()


def test_fingerprint_changes_with_the_documents() -> None:
    one = SubmissionIn(request=draft(), documents=DOCUMENTS)
    other = SubmissionIn(
        request=draft(),
        documents=DOCUMENTS.model_copy(update={"contract_text": "Another contract."}),
    )

    assert one.fingerprint() != other.fingerprint()
