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

# ClauseLens and AnchorAG run in containers built from their sibling checkouts
# (ADR-0008, ADR-0021); --wait returns once both answer their health checks.
docker compose --profile clauselens --profile anchorag up -d --build --wait clauselens anchorag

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
