import { type FormEvent, useState } from "react";

import { type Api, ApiError, type DocumentSource } from "../api";
import { SAMPLES } from "../samples";
import type { Identity } from "../session";
import { DATA_CATEGORIES, type DataCategory, type VendorRequestDraft } from "../types";
import { DocumentInput } from "./DocumentInput";

const CATEGORY_LABELS: Record<DataCategory, string> = {
  public: "Public information",
  internal: "Internal information",
  confidential: "Confidential business data",
  personal: "Personal data",
  sensitive_personal: "Sensitive personal data (health, biometrics…)",
  financial: "Financial data",
};

const BLANK: VendorRequestDraft = {
  vendor_name: "",
  product_name: "",
  vendor_url: null,
  use_case: "",
  data_categories: [],
  declares_ai_use: false,
  user_count: 1,
  annual_cost: "",
  currency: "EUR",
};

export function NewRequest({ api, identity }: { api: Api; identity: Identity }) {
  const [draft, setDraft] = useState<VendorRequestDraft>(BLANK);
  const [contract, setContract] = useState<DocumentSource>({ kind: "text", text: "" });
  const [summary, setSummary] = useState<DocumentSource>({ kind: "text", text: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  // One key per form fill, so a double-click or a retry can't start two reviews.
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());

  const set = <K extends keyof VendorRequestDraft>(key: K, value: VendorRequestDraft[K]) => {
    setDraft((d) => ({ ...d, [key]: value }));
    setIdempotencyKey(crypto.randomUUID());
  };

  const applySample = (id: string) => {
    const sample = SAMPLES.find((s) => s.id === id);
    if (!sample) return;
    setDraft(sample.request);
    setContract({ kind: "text", text: sample.contract });
    setSummary({ kind: "text", text: sample.securitySummary });
    setIdempotencyKey(crypto.randomUUID());
    setError(null);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (draft.data_categories.length === 0) {
      setError(new ApiError(0, "Choose the data", "Tick at least one kind of data the tool will handle."));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const accepted = await api.submit(draft, contract, summary, idempotencyKey);
      window.location.hash = `#/requests/${accepted.request_id}`;
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "Couldn't start the review", String(e)));
      setBusy(false);
    }
  };

  if (!identity.roles.includes("requester")) {
    return (
      <section className="narrow">
        <h1>Open a request</h1>
        <p className="lede">Approvers open requests from the link the requester shares with them.</p>
      </section>
    );
  }

  return (
    <form className="request-form" onSubmit={submit}>
      <div className="form-head">
        <div>
          <h1>Request a new tool</h1>
          <p className="lede">
            Describe the tool and attach the vendor's contract and security summary. Three reviewers check them at
            the same time, and an approver makes the decision.
          </p>
        </div>
        <label className="field sample">
          <span>Start from a sample vendor</span>
          <select defaultValue="" onChange={(e) => applySample(e.target.value)}>
            <option value="" disabled>
              Choose one of ten
            </option>
            {SAMPLES.map((s) => (
              <option key={s.id} value={s.id}>
                {s.request.vendor_name}: {s.request.product_name}
              </option>
            ))}
          </select>
        </label>
      </div>

      <fieldset className="grid">
        <legend>The tool</legend>
        <label className="field">
          <span>Vendor</span>
          <input value={draft.vendor_name} onChange={(e) => set("vendor_name", e.target.value)} required maxLength={200} />
        </label>
        <label className="field">
          <span>Product</span>
          <input value={draft.product_name} onChange={(e) => set("product_name", e.target.value)} required maxLength={200} />
        </label>
        <label className="field wide">
          <span>Vendor website (optional)</span>
          <input
            type="url"
            value={draft.vendor_url ?? ""}
            onChange={(e) => set("vendor_url", e.target.value || null)}
            placeholder="https://"
          />
        </label>
        <label className="field wide">
          <span>What will your team use it for?</span>
          <textarea
            value={draft.use_case}
            onChange={(e) => set("use_case", e.target.value)}
            rows={3}
            required
            minLength={10}
            maxLength={4000}
          />
        </label>
      </fieldset>

      <fieldset className="grid">
        <legend>Data, people and cost</legend>
        <div className="field wide">
          <span id="data-label">What data will it handle?</span>
          <div className="checks" role="group" aria-labelledby="data-label">
            {DATA_CATEGORIES.map((category) => (
              <label key={category}>
                <input
                  type="checkbox"
                  checked={draft.data_categories.includes(category)}
                  onChange={(e) =>
                    set(
                      "data_categories",
                      e.target.checked
                        ? [...draft.data_categories, category]
                        : draft.data_categories.filter((c) => c !== category),
                    )
                  }
                />
                {CATEGORY_LABELS[category]}
              </label>
            ))}
          </div>
        </div>
        <div className="field">
          <span id="ai-label">Does the tool use AI?</span>
          <div className="segmented" role="radiogroup" aria-labelledby="ai-label">
            {[true, false].map((answer) => (
              <label key={String(answer)} className={draft.declares_ai_use === answer ? "on" : undefined}>
                <input type="radio" name="ai" checked={draft.declares_ai_use === answer} onChange={() => set("declares_ai_use", answer)} />
                {answer ? "Yes" : "No"}
              </label>
            ))}
          </div>
        </div>
        <label className="field">
          <span>How many people will use it?</span>
          <input
            type="number"
            min={1}
            max={1000000}
            value={draft.user_count}
            onChange={(e) => set("user_count", Number(e.target.value))}
            required
          />
        </label>
        <div className="field cost">
          <label htmlFor="cost">Annual cost</label>
          <div className="joined">
            <input
              id="cost"
              inputMode="decimal"
              pattern="\d{1,10}(\.\d{1,2})?"
              value={draft.annual_cost}
              onChange={(e) => set("annual_cost", e.target.value)}
              required
            />
            <input
              aria-label="Currency"
              className="currency"
              value={draft.currency}
              onChange={(e) => set("currency", e.target.value.toUpperCase())}
              pattern="[A-Z]{3}"
              maxLength={3}
              required
            />
          </div>
        </div>
      </fieldset>

      <DocumentInput
        label="Contract"
        hint="The vendor's terms of service or master agreement."
        value={contract}
        onChange={(v) => {
          setContract(v);
          setIdempotencyKey(crypto.randomUUID());
        }}
      />
      <DocumentInput
        label="Security summary"
        hint="The vendor's security overview: certifications, hosting, breach notice."
        value={summary}
        onChange={(v) => {
          setSummary(v);
          setIdempotencyKey(crypto.randomUUID());
        }}
      />

      {error && (
        <div role="alert" className="notice error">
          <strong>{error.title}.</strong> {error.message}
        </div>
      )}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Starting review…" : "Start review"}
        </button>
        <span className="hint">Takes about a minute. You can share the review link with an approver.</span>
      </div>
    </form>
  );
}
