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

serve vendorgate.agents.contract.app:create_app 8101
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
