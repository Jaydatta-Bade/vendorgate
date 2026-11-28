import { humanize, sourceLine } from "../format";
import type { Finding, ReviewKind, StepFailure } from "../types";

const GROUPS: { review: ReviewKind; title: string; step: string | null }[] = [
  { review: "intake", title: "Intake checks", step: null },
  { review: "contract", title: "Contract terms", step: "contract_review" },
  { review: "policy", title: "Company policy", step: "policy_review" },
  { review: "ai_governance", title: "AI governance", step: "ai_governance_review" },
];

interface Props {
  findings: Finding[];
  failures: StepFailure[];
  purged: boolean;
}

export function Findings({ findings, failures, purged }: Props) {
  if (purged) {
    return (
      <section className="findings">
        <h2>Findings</h2>
        <p className="muted">The documents and findings were deleted after the retention period. The score and decision are kept.</p>
      </section>
    );
  }
  return (
    <section className="findings">
      <h2>Findings</h2>
      <p className="hint">
        Written by AI reviewers. Every quote was checked against its source, but the reading can be wrong: the decision
        is yours.
      </p>
      {GROUPS.map(({ review, title, step }) => {
        const items = findings.filter((f) => f.review === review);
        const failure = failures.find((f) => f.step === step);
        if (review === "intake" && items.length === 0) return null;
        return (
          <section key={review} className="finding-group">
            <h3>
              {title} <span className="count">{items.length}</span>
            </h3>
            {failure && (
              <p className="notice warn">
                This review didn't finish ({failure.reason}). Check this part by hand.
              </p>
            )}
            {items.length === 0 && !failure && <p className="muted">Nothing to flag.</p>}
            <ul>
              {items.map((finding, index) => (
                <li key={index} className={`finding severity-${finding.severity}`}>
                  <p className="finding-meta">
                    <span className="severity">{finding.severity}</span>
                    {humanize(finding.category)}
                  </p>
                  <p className="summary">{finding.summary}</p>
                  {finding.citation.quote && <blockquote>{finding.citation.quote}</blockquote>}
                  <p className="source">{sourceLine(finding.citation, finding.framework)}</p>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </section>
  );
}
