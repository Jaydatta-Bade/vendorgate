import type { RequestStatus, StepFailure } from "../types";

const LANES = [
  { step: "contract_review", title: "Contract terms", detail: "Clauses checked against the company's standard terms" },
  { step: "policy_review", title: "Company policy", detail: "Security, data and procurement policies, with citations" },
  { step: "ai_governance_review", title: "AI governance", detail: "EU AI Act, NIST AI RMF and ISO/IEC 42001" },
] as const;

type LaneState = "waiting" | "working" | "done" | "failed";

const STATE_TEXT: Record<LaneState, string> = {
  waiting: "Waiting",
  working: "Reviewing",
  done: "Done",
  failed: "Didn't finish",
};

interface Props {
  status: RequestStatus;
  steps: Set<string>;
  failures: StepFailure[];
}

/** The review as it runs: intake, three parallel reviewers, then the rules. */
export function Progress({ status, steps, failures }: Props) {
  const scored = steps.has("score") || status !== "running";
  const failed = new Set(failures.map((f) => f.step));
  const laneState = (step: string): LaneState => {
    if (failed.has(step)) return "failed";
    if (steps.has(step) || scored) return "done";
    return steps.has("parse_request") ? "working" : "waiting";
  };

  return (
    <section className="progress" aria-label="Review progress" aria-live="polite">
      <h2>How the review ran</h2>
      <ol className="pipeline">
        <li className={`stage ${steps.has("parse_request") || scored ? "done" : "working"}`}>
          <span className="stage-title">Read the request</span>
          <span className="stage-detail">Personal data removed, injection scan, request parsed</span>
        </li>
        <li className="lanes">
          {LANES.map((lane) => {
            const state = laneState(lane.step);
            return (
              <div key={lane.step} className={`lane ${state}`}>
                <span className="lane-state">{STATE_TEXT[state]}</span>
                <span className="stage-title">{lane.title}</span>
                <span className="stage-detail">{lane.detail}</span>
                <span className="bar" aria-hidden="true" />
              </div>
            );
          })}
        </li>
        <li className={`stage ${scored ? "done" : "waiting"}`}>
          <span className="stage-title">Apply the risk rules</span>
          <span className="stage-detail">Fixed rules turn findings into a tier. No model decides the outcome.</span>
        </li>
      </ol>
    </section>
  );
}
