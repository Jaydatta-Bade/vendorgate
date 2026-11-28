import { useCallback, useEffect, useState } from "react";

import { type Api, ApiError } from "../api";
import type { Identity } from "../session";
import type { RequestView, ReviewEvent } from "../types";
import { DecisionPanel } from "./DecisionPanel";
import { Findings } from "./Findings";
import { Progress } from "./Progress";
import { Verdict } from "./Verdict";

// Events after which the stored view has something new to show.
const REFRESH_ON = new Set(["awaiting_decision", "decision_recorded", "run_failed", "documents_purged"]);

interface Props {
  api: Api;
  identity: Identity;
  requestId: string;
  onExpired: () => void;
}

export function RequestPage({ api, identity, requestId, onExpired }: Props) {
  const [view, setView] = useState<RequestView | null>(null);
  const [steps, setSteps] = useState<Set<string>>(new Set());
  const [error, setError] = useState<ApiError | null>(null);

  const fail = useCallback(
    (e: unknown) => {
      if (e instanceof DOMException && e.name === "AbortError") return;
      if (e instanceof ApiError && e.status === 401) return onExpired();
      setError(e instanceof ApiError ? e : new ApiError(0, "Something went wrong", String(e)));
    },
    [onExpired],
  );

  const refresh = useCallback(() => api.get(requestId).then(setView, fail), [api, requestId, fail]);

  useEffect(() => {
    const controller = new AbortController();
    void refresh();
    const onEvent = (event: ReviewEvent) => {
      if (event.type === "step_completed" && typeof event.payload.step === "string") {
        const step = event.payload.step;
        setSteps((done) => new Set(done).add(step));
      }
      if (REFRESH_ON.has(event.type)) void refresh();
    };
    api.follow(requestId, onEvent, controller.signal).catch(fail);
    return () => controller.abort();
  }, [api, requestId, refresh, fail]);

  if (error) {
    return (
      <section className="narrow">
        <h1>{error.status === 404 ? "No such request" : error.title}</h1>
        <p className="lede">
          {error.status === 404
            ? "Either the link is wrong or this request belongs to someone else."
            : error.message}
        </p>
        <a href="#/">Request a new tool</a>
      </section>
    );
  }
  if (!view) return <p className="loading">Loading the request…</p>;

  const submitted = new Date(view.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  return (
    <article className="request">
      <header className="request-head">
        <h1>
          {view.vendor_name} <span className="product">{view.product_name}</span>
        </h1>
        <p className="muted">
          Requested by {view.requester} on {submitted}
        </p>
      </header>

      {view.score ? (
        <Verdict score={view.score} findings={view.findings} />
      ) : view.status === "failed" ? (
        <div className="notice error">The review stopped before it could be scored. An administrator can see why in the logs.</div>
      ) : null}

      <Progress status={view.status} steps={steps} failures={view.failures} />

      {view.score && <Findings findings={view.findings} failures={view.failures} purged={view.documents_purged} />}

      <DecisionPanel api={api} identity={identity} view={view} onDecided={setView} />
    </article>
  );
}
