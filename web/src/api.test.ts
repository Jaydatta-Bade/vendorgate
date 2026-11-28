import { describe, expect, it } from "vitest";

import { parseEvents } from "./api";
import type { ReviewEvent } from "./types";

function stream(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect(body: ReadableStream<Uint8Array>): Promise<ReviewEvent[]> {
  const events: ReviewEvent[] = [];
  for await (const event of parseEvents(body)) events.push(event);
  return events;
}

const STEP = 'id: 4\nevent: step_completed\ndata: {"actor": "system", "payload": {"step": "policy_review"}}\n\n';

describe("parseEvents", () => {
  it("reads id, type, actor and payload", async () => {
    expect(await collect(stream(STEP))).toEqual([
      { id: 4, type: "step_completed", actor: "system", payload: { step: "policy_review" } },
    ]);
  });

  it("joins an event split across network chunks", async () => {
    const events = await collect(stream(STEP.slice(0, 20), STEP.slice(20, 60), STEP.slice(60)));

    expect(events.map((e) => e.id)).toEqual([4]);
  });

  it("handles CRLF line endings and several events per chunk", async () => {
    const two = (STEP + STEP.replace("id: 4", "id: 5")).replace(/\n/g, "\r\n");

    expect((await collect(stream(two))).map((e) => e.id)).toEqual([4, 5]);
  });

  it("skips comments and blocks without data", async () => {
    const events = await collect(stream(": keep-alive\n\n", "id: 9\n\n", STEP));

    expect(events.map((e) => e.id)).toEqual([4]);
  });
});
