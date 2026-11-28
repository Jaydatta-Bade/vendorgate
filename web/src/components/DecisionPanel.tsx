import { type FormEvent, useState } from "react";

import { type Api, ApiError } from "../api";
import type { Identity } from "../session";
import type { DecisionOutcome, RequestView } from "../types";

interface Props {
  api: Api;
  identity: Identity;
  view: RequestView;
  onDecided: (view: RequestView) => void;
}

export function DecisionPanel({ api, identity, view, onDecided }: Props) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<DecisionOutcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  if (view.decision) {
    const { outcome, approver, comment: note, decided_at } = view.decision;
    const when = new Date(decided_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    return (
      <section className={`decision decided ${outcome}`}>
        <h2>{outcome === "approved" ? "Approved" : "Rejected"}</h2>
        <p>
          By {approver} on {when}.
        </p>
        {note && <blockquote className="plain">{note}</blockquote>}
      </section>
    );
  }
  if (view.status !== "awaiting_decision") return null;

  const isApprover = identity.roles.includes("approver");
  const ownRequest = identity.sub === view.requester;
  if (!isApprover || ownRequest) {
    const share = async () => {
      try {
        await navigator.clipboard.writeText(window.location.href);
        setCopied(true);
      } catch {
        setCopied(false);
      }
    };
    return (
      <section className="decision waiting">
        <h2>Waiting for an approver</h2>
        <p>
          {ownRequest && isApprover
            ? "You can't approve your own request. Send this link to another approver."
            : "Send this link to an approver. They'll see the same findings and make the decision."}
        </p>
        <button type="button" onClick={share}>
          {copied ? "Link copied" : "Copy link"}
        </button>
      </section>
    );
  }

  const decide = async (outcome: DecisionOutcome) => {
    if (outcome === "rejected" && !comment.trim()) {
      setError("Say why you're rejecting it; the requester will see this.");
      return;
    }
    setBusy(outcome);
    setError(null);
    try {
      onDecided(await api.decide(view.request_id, outcome, comment.trim() || null));
    } catch (e) {
      setError(e instanceof ApiError ? `${e.title}. ${e.message}` : String(e));
      setBusy(null);
    }
  };

  return (
    <form className="decision" onSubmit={(e: FormEvent) => e.preventDefault()}>
      <h2>Your decision</h2>
      <label className="field">
        <span>Comment (required to reject)</span>
        <textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={3} maxLength={2000} />
      </label>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="button" className="primary" disabled={busy !== null} onClick={() => decide("approved")}>
          {busy === "approved" ? "Approving…" : "Approve"}
        </button>
        <button type="button" className="danger" disabled={busy !== null} onClick={() => decide("rejected")}>
          {busy === "rejected" ? "Rejecting…" : "Reject"}
        </button>
      </div>
    </form>
  );
}
