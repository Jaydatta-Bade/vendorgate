# ADR-0020: A small React + TypeScript UI, built by Vite and served by the API

- Status: Accepted
- Date: 2026-11-18

## Context

Until Phase 8 the only interface was the HTTP API, which hides the parts
that make VendorGate worth showing: three reviewers running in parallel,
findings with verbatim quotes, and an approver who decides. The UI has to
submit a request, show progress live, show cited findings and record a
decision. It must not weaken the security model: vendor text is untrusted,
and tokens identify people.

## Decision

- **React 19 + TypeScript (strict), built by Vite**, in `web/`. No UI kit,
  CSS framework or state library: six components and one stylesheet with
  design tokens, light and dark.
- **Served by the orchestrator at `/`** from `web/dist` (`api/web.py`), so
  the UI and API share one origin. No CORS, and a `'self'`-only
  Content-Security-Policy with no inline script or style. Fonts are bundled,
  not fetched from a CDN. Fingerprinted assets are cached for good,
  `index.html` is revalidated.
- **Tokens stay in `sessionStorage` and in the `Authorization` header**,
  never in a URL. The live progress stream is read with `fetch`, because
  `EventSource` cannot send headers; it resumes with `Last-Event-ID`.
- **Untrusted text is rendered as text.** React escapes it; the UI never
  uses `dangerouslySetInnerHTML`.
- **The UI shows what the API allows; the API enforces it.** Roles decoded
  from the token only decide which buttons appear.
- The Docker image builds the UI in a Node stage and copies only `dist/`;
  the runtime image has no Node. CI type-checks, tests and builds it, and
  audits its npm dependencies.

## Alternatives considered

- **Streamlit.** Fast to start, but a second Python server, awkward with
  bearer tokens and streaming, and every Streamlit app looks the same.
- **Plain HTML and JavaScript.** No build step, but the live view is
  stateful enough that untyped DOM code would be the hardest part of the
  repo to change.
- **Next.js or a component kit (MUI, shadcn/ui).** More than four screens
  need, and a server runtime or a large dependency tree for no gain here.
- **Server-rendered templates with HTMX.** Light, but streaming progress
  and role-dependent actions would end up as JavaScript anyway.

## Consequences

- A Node toolchain (`web/package.json`, lockfile, Dependabot) beside the
  Python one; `make web` builds the UI, and the API runs without it.
- Sign-in is by pasting a token from `make dev-token`; a real deployment
  would put an identity provider's login in front (README limitations).
- Unit tests (Vitest) cover the stream parser, token decoding and the
  labels; there are no browser tests, so screens are checked by hand
  against the API tests behind them.
