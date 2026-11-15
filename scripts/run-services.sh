#!/usr/bin/env bash
# Runs the orchestrator and the agents in the foreground; Ctrl-C stops them all.
# Binds to localhost only.
set -euo pipefail

pids=()
cleanup() {
  kill -TERM "${pids[@]}" 2>/dev/null || true
  wait "${pids[@]}" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

serve() {
  uv run uvicorn "$1" --factory --host 127.0.0.1 --port "$2" &
  pids+=($!)
}

# ClauseLens runs in a container built from the sibling checkout (ADR-0008).
docker compose --profile clauselens up -d --build --wait clauselens

# AnchorAG's MCP server runs on the host from its own checkout, using that
# repo's settings for its database. Reused if it is already up. It loads two
# models before /health answers, so allow it a while.
anchorag_health="http://127.0.0.1:8120/health"
if ! curl -fsS "$anchorag_health" >/dev/null 2>&1; then
  (
    cd "${ANCHORAG_DIR:-../anchorag}"
    MCP_ALLOWED_COLLECTIONS="${VENDORGATE_POLICY_COLLECTION:-vendorgate-policies}" \
      exec env -u VIRTUAL_ENV uv run python -m anchorag.mcp_server
  ) &
  pids+=($!)
  for _ in $(seq 1 120); do
    curl -fsS "$anchorag_health" >/dev/null 2>&1 && break
    sleep 1
  done
  curl -fsS "$anchorag_health" >/dev/null || {
    echo "AnchorAG MCP server did not become healthy at $anchorag_health" >&2
    exit 1
  }
fi

serve vendorgate.agents.contract.app:create_app 8101
serve vendorgate.agents.policy.app:create_app 8102
serve vendorgate.agents.governance.app:create_app 8103
serve vendorgate.api.app:create_app 8000

# Stop everything as soon as any service exits. A polling loop rather than
# `wait -n`, which the bash 3.2 shipped with macOS lacks.
while true; do
  for pid in "${pids[@]}"; do
    kill -0 "$pid" 2>/dev/null || exit 1
  done
  sleep 1
done
