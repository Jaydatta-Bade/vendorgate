import { describe, expect, it } from "vitest";

import { humanize, sourceLine, summarize } from "./format";
import type { Citation, Finding, Severity } from "./types";

const citation = (overrides: Partial<Citation>): Citation => ({
  source: "contract",
  source_id: "contract",
  quote: null,
  start: null,
  end: null,
  ...overrides,
});

const finding = (severity: Severity, review: Finding["review"] = "contract"): Finding => ({
  review,
  category: "liability_cap",
  severity,
  summary: "s",
  citation: citation({}),
  framework: null,
});

describe("humanize", () => {
  it("writes categories as words and keeps AI in capitals", () => {
    expect(humanize("ai_risk_management")).toBe("AI risk management");
    expect(humanize("data_retention")).toBe("Data retention");
  });
});

describe("sourceLine", () => {
  it("names verified contract spans", () => {
    expect(sourceLine(citation({ start: 10, end: 42 }), null)).toBe(
      "Contract, characters 10–42 (verified by ClauseLens)",
    );
    expect(sourceLine(citation({}), null)).toBe("Contract");
  });

  it("names the policy section and the framework reference", () => {
    expect(sourceLine(citation({ source: "policy", source_id: "Procurement Policy § 2. Spend" }), null)).toBe(
      "Policy: Procurement Policy § 2. Spend",
    );
    expect(sourceLine(citation({ source: "framework", source_id: "iso_42001/certified-aims (Clauses 4-10)" }), "iso_42001")).toBe(
      "ISO/IEC 42001: certified-aims (Clauses 4-10)",
    );
  });
});

describe("summarize", () => {
  it("counts findings above low, most severe first", () => {
    const findings = [finding("medium"), finding("high", "policy"), finding("high"), finding("low")];

    expect(summarize(findings)).toBe("2 high and 1 medium findings from 2 reviews.");
  });

  it("uses the singular for one finding", () => {
    expect(summarize([finding("critical")])).toBe("1 critical finding from one review.");
  });

  it("says nothing when every finding is low or info", () => {
    expect(summarize([finding("low"), finding("info")])).toBeNull();
  });
});
