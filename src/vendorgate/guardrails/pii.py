"""PII redaction before any text reaches an LLM or a checkpoint."""

from enum import StrEnum
from typing import Protocol

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import RecognizerResult as AnonymizerSpan

SPACY_MODEL = "en_core_web_sm"
LANGUAGE = "en"

# Deterministic recognizers: checksums and formats, no language model involved.
PATTERN_ENTITIES = ("EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE", "CREDIT_CARD", "IP_ADDRESS")

# en_core_web_sm's NER labels other than PERSON. Only names are used; without
# this list Presidio logs a warning for every unmapped label on every call.
_UNUSED_SPACY_LABELS = (
    "CARDINAL", "DATE", "EVENT", "FAC", "GPE", "LANGUAGE", "LAW", "LOC", "MONEY",
    "NORP", "ORDINAL", "ORG", "PERCENT", "PRODUCT", "QUANTITY", "TIME", "WORK_OF_ART",
)  # fmt: skip


class TextKind(StrEnum):
    """Where text came from, which decides how aggressively it is redacted.

    Free text from the requester may name colleagues or candidates, so names
    are detected too. Vendor documents get pattern-based redaction only: the
    small spaCy model tags terms such as "AES-256" or "Customer" as people,
    and blanking those would destroy the evidence the reviews depend on.
    """

    FREE_TEXT = "free_text"
    VENDOR_DOCUMENT = "vendor_document"


class PiiRedactor(Protocol):
    """Replaces personal data with typed placeholders such as `<PERSON>`."""

    def redact(self, text: str, kind: TextKind) -> str:
        """Return `text` with PII replaced. Blocking; call via `asyncio.to_thread`."""
        ...


class PresidioRedactor:
    """Presidio analyzer and anonymizer over spaCy `en_core_web_sm`.

    Construction loads the spaCy model (about a second), so create one per
    process and share it.
    """

    def __init__(self) -> None:
        nlp_engine = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": LANGUAGE, "model_name": SPACY_MODEL}],
                "ner_model_configuration": {"labels_to_ignore": list(_UNUSED_SPACY_LABELS)},
            }
        ).create_engine()
        self._analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=[LANGUAGE])
        self._anonymizer = AnonymizerEngine()  # type: ignore[no-untyped-call]  # untyped upstream

    def redact(self, text: str, kind: TextKind) -> str:
        """Return `text` with detected PII replaced by `<ENTITY_TYPE>` placeholders."""
        entities = list(PATTERN_ENTITIES)
        if kind is TextKind.FREE_TEXT:
            entities.append("PERSON")
        findings = self._analyzer.analyze(text=text, language=LANGUAGE, entities=entities)
        # The anonymizer declares its own result type; convert rather than rely on duck typing.
        spans = [AnonymizerSpan(f.entity_type, f.start, f.end, f.score) for f in findings]
        return self._anonymizer.anonymize(text=text, analyzer_results=spans).text
