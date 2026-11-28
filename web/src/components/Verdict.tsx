import { summarize } from "../format";
import type { Finding, Recommendation, RiskScore, RiskTier } from "../types";

const TIER_TEXT: Record<RiskTier, string> = {
  low: "Low risk",
  medium: "Medium risk",
  high: "High risk",
  blocked: "Blocked",
};

const RECOMMENDATION_TEXT: Record<Recommendation, string> = {
  approve: "Recommended for approval.",
  manual_review: "An approver needs to review the findings in full.",
  reject: "Recommended for rejection.",
};

/** The one loud element: tier, recommendation, and why in a sentence. */
export function Verdict({ score, findings }: { score: RiskScore; findings: Finding[] }) {
  const why = summarize(findings);
  return (
    <section className={`verdict tier-${score.tier}`} aria-label="Result">
      <p className="tier">{TIER_TEXT[score.tier]}</p>
      <p className="recommendation">{RECOMMENDATION_TEXT[score.recommendation]}</p>
      {why && <p className="why">{why}</p>}
      <details className="reasons">
        <summary>Rules that fired ({score.reasons.length})</summary>
        <ul>
          {score.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
        <p className="hint">Rules version {score.rules_version}</p>
      </details>
    </section>
  );
}
