import { useId } from "react";

import type { DocumentSource } from "../api";

const KINDS = [
  { kind: "text", label: "Paste text" },
  { kind: "file", label: "Upload a file" },
  { kind: "url", label: "Link" },
] as const;

const EMPTY: Record<DocumentSource["kind"], DocumentSource> = {
  text: { kind: "text", text: "" },
  file: { kind: "file", file: null },
  url: { kind: "url", url: "" },
};

interface Props {
  label: string;
  hint: string;
  value: DocumentSource;
  onChange: (value: DocumentSource) => void;
}

/** One vendor document, given as pasted text, a PDF or text file, or an https link. */
export function DocumentInput({ label, hint, value, onChange }: Props) {
  const id = useId();
  return (
    <fieldset className="document">
      <legend>{label}</legend>
      <p className="hint">{hint}</p>
      <div className="segmented" role="radiogroup" aria-label={`${label} source`}>
        {KINDS.map(({ kind, label: kindLabel }) => (
          <label key={kind} className={value.kind === kind ? "on" : undefined}>
            <input
              type="radio"
              name={id}
              checked={value.kind === kind}
              onChange={() => onChange(EMPTY[kind])}
            />
            {kindLabel}
          </label>
        ))}
      </div>
      {value.kind === "text" && (
        <textarea
          aria-label={label}
          value={value.text}
          onChange={(e) => onChange({ kind: "text", text: e.target.value })}
          rows={8}
          required
        />
      )}
      {value.kind === "file" && (
        <input
          aria-label={label}
          type="file"
          accept=".pdf,.txt,.md,application/pdf,text/plain"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onChange({ kind: "file", file });
          }}
          required
        />
      )}
      {value.kind === "url" && (
        <>
          <input
            aria-label={`${label} link`}
            type="url"
            pattern="https://.*"
            placeholder="https://vendor.example/terms.pdf"
            value={value.url}
            onChange={(e) => onChange({ kind: "url", url: e.target.value })}
            required
          />
          <p className="hint">Public https links to a PDF or plain-text file. VendorGate won't fetch internal addresses.</p>
        </>
      )}
    </fieldset>
  );
}
