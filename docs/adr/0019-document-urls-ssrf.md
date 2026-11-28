# ADR-0019: Documents by URL, fetched under SSRF rules

- Status: Accepted
- Date: 2026-11-18

## Context

Vendors often publish their terms and security summaries as web pages or
PDFs. Letting a requester paste a URL saves a download and re-upload, but it
makes the orchestrator fetch an address chosen by a user. Without care
that is server-side request forgery: a URL (or a redirect, or a DNS answer
that changes between check and connect) could reach the cloud metadata
service, the database, or the agents on the private network.

## Decision

`POST /v1/requests/upload` takes each document as a file **or** an `https`
URL (`contract_url`, `security_summary_url`). `ingest/fetch.py` fetches a URL
only if all of these hold:

- Scheme `https`, default port, no credentials in the URL.
- Every address the host resolves to is globally routable (no loopback,
  private, link-local, shared, reserved or multicast ranges; IPv4-mapped
  IPv6 is unwrapped first).
- The connection goes to the checked address; the host name is kept for the
  `Host` header and TLS verification (SNI). A later DNS answer cannot move
  the request (DNS rebinding).
- Redirects are followed by hand, at most `url_fetch_max_redirects` (3), and
  every target passes the same checks.
- One deadline (`url_fetch_timeout_s`, 15 s) for the whole fetch; the body is
  read in chunks and abandoned past `max_body_bytes`; only `application/pdf`
  and `text/plain` are accepted, and the bytes then go through the same PDF or
  UTF-8 path as an upload.

Logs record the host, never the full URL, whose query may hold a token.

## Alternatives considered

- **Let httpx follow redirects and check only the first URL.** A public
  URL that redirects to `169.254.169.254` would pass.
- **Resolve, check, then connect by name.** The second lookup can return a
  different, private address.
- **An egress proxy with its own allowlist.** The right control in a real
  deployment, and compatible with this one, but not something a local
  Compose demo can rely on.
- **A vendor-domain allowlist.** Safer still, but it needs an owner to keep
  it current; out of scope for now.

## Consequences

- The fetch happens before admission, inside the request; a slow vendor
  site makes the submit call slow, up to the deadline.
- A retried submit re-fetches the URL; with an `Idempotency-Key`, a document
  that changed in between is a conflict (409), which is the safe answer.
- In production this should sit behind an egress proxy as defence in depth.
