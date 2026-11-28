import type { Citation, Finding, Framework, Severity } from "./types";

// Plain-language labels for what the API returns.

const FRAMEWORKS: Record<Framework, string> = {
  eu_ai_act: "EU AI Act",
  nist_ai_rmf: "NIST AI RMF",
  iso_42001: "ISO/IEC 42001",
};

const COUNTED: Severity[] = ["critical", "high", "medium"];

/** "ai_risk_management" -> "AI risk management". */
export function humanize(category: string): string {
  const words = category.replace(/_/g, " ").replace(/\bai\b/g, "AI");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Where a finding's evidence comes from, as the approver reads it. */
export function sourceLine(citation: Citation, framework: Framework | null): string {
  switch (citation.source) {
    case "contract":
      return citation.start !== null && citation.end !== null
        ? `Contract, characters ${citation.start}–${citation.end} (verified by ClauseLens)`
        : "Contract";
    case "security_summary":
      return "Vendor security summary";
    case "request":
      return "The request";
    case "policy":
      return `Policy: ${citation.source_id}`;
    case "framework":
      // Pack references read "iso_42001/certified-aims (Clauses 4-10)"; the
      // framework is already named, so drop its id prefix.
      return `${framework ? FRAMEWORKS[framework] : "Framework"}: ${citation.source_id.replace(/^[a-z0-9_]+\//, "")}`;
  }
}

/** "4 high and 6 medium findings from 3 reviews", or null when nothing is above low. */
export function summarize(findings: Finding[]): string | null {
  const parts = COUNTED.map((severity) => ({ severity, n: findings.filter((f) => f.severity === severity).length }))
    .filter(({ n }) => n > 0)
    .map(({ severity, n }) => `${n} ${severity}`);
  if (parts.length === 0) return null;
  const listed = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
  const reviews = new Set(findings.map((f) => f.review)).size;
  return `${listed} ${parts.length === 1 && parts[0]?.startsWith("1 ") ? "finding" : "findings"} from ${reviews === 1 ? "one review" : `${reviews} reviews`}.`;
}
