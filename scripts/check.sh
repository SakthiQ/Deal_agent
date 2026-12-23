#!/usr/bin/env bash
# Every check CI runs, all at once (about 10 seconds). Usage: bash scripts/check.sh
cd "$(dirname "$0")/.." || exit 1
logs=$(mktemp -d); pids=(); names=()
start() { names+=("$1"); ( eval "$2" ) >"$logs/$1" 2>&1 & pids+=($!); }
start ruff     "uv run ruff check . && uv run ruff format --check ."
start mypy     "uv run mypy agents backend"
start pytest-graph "uv run pytest -q tests/test_graph.py tests/test_backend.py"
start pytest-rest  "uv run pytest -q --ignore tests/test_graph.py --ignore tests/test_backend.py"
if [ -d frontend/node_modules ]; then
  start types  "cd frontend && npx tsc --noEmit"
  start vitest "cd frontend && npx vitest run"
else
  echo "frontend: SKIPPED (run: cd frontend && npm install)"
fi
fail=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then echo "${names[$i]}: ok"; else echo "${names[$i]}: FAILED"; tail -40 "$logs/${names[$i]}"; fail=1; fi
done
rm -rf "$logs"
exit $fail
