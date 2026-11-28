import type { Accepted, DecisionOutcome, RequestView, ReviewEvent, VendorRequestDraft } from "./types";

/** An RFC 9457 problem from the API, or a network failure. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly title: string,
    detail: string,
  ) {
    super(detail);
  }
}

export type DocumentSource =
  | { kind: "text"; text: string }
  | { kind: "file"; file: File | null }
  | { kind: "url"; url: string };

export class Api {
  constructor(private readonly token: string) {}

  async submit(
    request: VendorRequestDraft,
    contract: DocumentSource,
    securitySummary: DocumentSource,
    idempotencyKey: string,
  ): Promise<Accepted> {
    const form = new FormData();
    form.set("request", JSON.stringify(request));
    addDocument(form, "contract", contract);
    addDocument(form, "security_summary", securitySummary);
    return this.call<Accepted>("/v1/requests/upload", {
      method: "POST",
      body: form,
      headers: { "Idempotency-Key": idempotencyKey },
    });
  }

  get(requestId: string): Promise<RequestView> {
    return this.call<RequestView>(`/v1/requests/${encodeURIComponent(requestId)}`);
  }

  decide(requestId: string, outcome: DecisionOutcome, comment: string | null): Promise<RequestView> {
    return this.call<RequestView>(`/v1/requests/${encodeURIComponent(requestId)}/decision`, {
      method: "POST",
      body: JSON.stringify({ outcome, comment }),
      headers: { "Content-Type": "application/json" },
    });
  }

  /**
   * Follow the request's audit events until the server ends the stream.
   *
   * EventSource cannot send an Authorization header, so this reads the SSE
   * stream with fetch. After a dropped connection it resumes from the last
   * event id it saw.
   */
  async follow(requestId: string, onEvent: (event: ReviewEvent) => void, signal: AbortSignal): Promise<void> {
    let lastId = 0;
    for (let attempt = 0; attempt < 5 && !signal.aborted; attempt++) {
      try {
        const response = await fetch(`/v1/requests/${encodeURIComponent(requestId)}/events`, {
          headers: { ...this.auth(), Accept: "text/event-stream", ...(lastId ? { "Last-Event-ID": String(lastId) } : {}) },
          signal,
        });
        if (!response.ok || !response.body) throw await toError(response);
        for await (const event of parseEvents(response.body)) {
          lastId = event.id;
          onEvent(event);
        }
        return;
      } catch (error) {
        if (signal.aborted || (error instanceof ApiError && error.status < 500)) throw error;
        await new Promise((resolve) => setTimeout(resolve, 1000 * (attempt + 1)));
      }
    }
  }

  private auth(): Record<string, string> {
    return { Authorization: `Bearer ${this.token}` };
  }

  private async call<T>(path: string, init: RequestInit = {}): Promise<T> {
    let response: Response;
    try {
      response = await fetch(path, { ...init, headers: { ...this.auth(), ...(init.headers ?? {}) } });
    } catch {
      throw new ApiError(0, "Can't reach VendorGate", "Check that the API is running on this address.");
    }
    if (!response.ok) throw await toError(response);
    return (await response.json()) as T;
  }
}

function addDocument(form: FormData, field: string, source: DocumentSource): void {
  if (source.kind === "url") form.set(`${field}_url`, source.url);
  else if (source.kind === "file") {
    if (!source.file) throw new ApiError(0, "Choose a file", `Pick a file for the ${field.replace("_", " ")}.`);
    form.set(field, source.file);
  }
  else form.set(field, new Blob([source.text], { type: "text/plain" }), `${field}.txt`);
}

async function toError(response: Response): Promise<ApiError> {
  try {
    const problem = (await response.json()) as { title?: string; detail?: string; errors?: { loc: unknown[]; msg: string }[] };
    const detail = problem.errors?.length
      ? problem.errors.map((e) => `${e.loc.slice(1).join(".")}: ${e.msg}`).join("; ")
      : (problem.detail ?? "");
    return new ApiError(response.status, problem.title ?? response.statusText, detail);
  } catch {
    return new ApiError(response.status, response.statusText || "Request failed", "");
  }
}

/** Parse a text/event-stream body into events (the subset the API sends). */
export async function* parseEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ReviewEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const fields: Record<string, string> = {};
      for (const line of block.split("\n")) {
        const colon = line.indexOf(":");
        if (colon <= 0) continue;
        const name = line.slice(0, colon);
        fields[name] = (fields[name] ? fields[name] + "\n" : "") + line.slice(colon + 1).replace(/^ /, "");
      }
      if (!fields.data || !fields.id) continue;
      const data = JSON.parse(fields.data) as { actor: string; payload: Record<string, unknown> };
      yield { id: Number(fields.id), type: fields.event ?? "message", actor: data.actor, payload: data.payload };
    }
  }
}
