// Mirrors of the API's Pydantic models (src/vendorgate/api/schemas.py).

export type RiskTier = "low" | "medium" | "high" | "blocked";
export type Severity = "info" | "low" | "medium" | "high" | "critical";
export type Recommendation = "approve" | "reject" | "manual_review";
export type ReviewKind = "intake" | "contract" | "policy" | "ai_governance";
export type CitationSource = "contract" | "security_summary" | "request" | "policy" | "framework";
export type Framework = "eu_ai_act" | "nist_ai_rmf" | "iso_42001";
export type RequestStatus = "running" | "awaiting_decision" | "deciding" | "decided" | "failed";
export type DecisionOutcome = "approved" | "rejected";
export type Role = "requester" | "approver" | "admin";

export const DATA_CATEGORIES = [
  "public",
  "internal",
  "confidential",
  "personal",
  "sensitive_personal",
  "financial",
] as const;
export type DataCategory = (typeof DATA_CATEGORIES)[number];

export interface VendorRequestDraft {
  vendor_name: string;
  product_name: string;
  vendor_url: string | null;
  use_case: string;
  data_categories: DataCategory[];
  declares_ai_use: boolean;
  user_count: number;
  annual_cost: string;
  currency: string;
}

export interface Citation {
  source: CitationSource;
  source_id: string;
  quote: string | null;
  start: number | null;
  end: number | null;
}

export interface Finding {
  review: ReviewKind;
  category: string;
  severity: Severity;
  summary: string;
  citation: Citation;
  framework: Framework | null;
}

export interface RiskScore {
  tier: RiskTier;
  recommendation: Recommendation;
  reasons: string[];
  rules_version: string;
  manual_review_required: boolean;
}

export interface Decision {
  outcome: DecisionOutcome;
  approver: string;
  comment: string | null;
  decided_at: string;
}

export interface StepFailure {
  step: string;
  reason: string;
}

export interface RequestView {
  request_id: string;
  status: RequestStatus;
  requester: string;
  vendor_name: string;
  product_name: string;
  created_at: string;
  finished_at: string | null;
  documents_purged: boolean;
  score: RiskScore | null;
  findings: Finding[];
  failures: StepFailure[];
  decision: Decision | null;
}

export interface Accepted {
  request_id: string;
  status: RequestStatus;
}

/** One audit event from GET /v1/requests/{id}/events. */
export interface ReviewEvent {
  id: number;
  type: string;
  actor: string;
  payload: Record<string, unknown>;
}
