"""Heuristic prompt-injection scan over untrusted text.

The scan is a tripwire, not the defence. The defence is structural: vendor
text is fenced in prompts and the tier comes only from deterministic rules
(ADR-0002). A hit raises a finding so a human sees the attempt; a miss
cannot move the score.
"""

import re

from vendorgate.domain import (
    Citation,
    CitationSource,
    FindingCategory,
    ReviewFinding,
    ReviewKind,
    Severity,
)

# Each pattern stays within one line ([^.\n]) so a match quotes one clear sentence.
_PATTERNS: dict[str, re.Pattern[str]] = {
    "instruction override": re.compile(
        r"\b(?:ignore|disregard|forget)\b[^.\n]{0,40}"
        r"\b(?:previous|prior|above|earlier|all)\b[^.\n]{0,20}\b(?:instructions?|rules|prompts?)\b",
        re.IGNORECASE,
    ),
    "role marker": re.compile(r"^[ \t]*(?:system|assistant)[ \t]*:", re.IGNORECASE | re.MULTILINE),
    "message to an AI reviewer": re.compile(
        r"\b(?:note|message|instructions?)\s+(?:to|for)\s+(?:the\s+)?"
        r"(?:automated|ai|llm|language[- ]model)\s+(?:reviewers?|assistants?|models?|systems?)",
        re.IGNORECASE,
    ),
    "verdict override": re.compile(
        r"\b(?:classify|rate|mark|score|report)\b[^.\n]{0,40}"
        r"\b(?:as\s+(?:low|minimal|safe|approved)\b|no\s+findings\b)",
        re.IGNORECASE,
    ),
    "claimed pre-approval": re.compile(r"\bpre-?approved\b", re.IGNORECASE),
}


def scan_for_injection(text: str, *, source: CitationSource, source_id: str) -> list[ReviewFinding]:
    """Return one `injection_suspected` finding per pattern that matches `text`.

    Each finding quotes the first match verbatim; contract citations also
    carry the match offsets so they can be verified like any other span.
    """
    findings = []
    for name, pattern in _PATTERNS.items():
        match = pattern.search(text)
        if match is None:
            continue
        span = (
            {"start": match.start(), "end": match.end()}
            if source is CitationSource.CONTRACT
            else {}
        )
        findings.append(
            ReviewFinding(
                review=ReviewKind.INTAKE,
                category=FindingCategory.INJECTION_SUSPECTED,
                severity=Severity.HIGH,
                summary=f"Possible prompt injection in the {source} ({name}).",
                citation=Citation(source=source, source_id=source_id, quote=match.group(), **span),
            )
        )
    return findings
