#!/usr/bin/env bash
# Run hermes-agent tests through scripts/run_tests.sh and fail only on failures
# that are not in .peter/known-failures.txt.
#
#   .peter/test-new-failures.sh                       # whole suite
#   .peter/test-new-failures.sh tests/agent/ tests/tools/test_delegate.py
#
# Env: JOBS (default 2), KEEP_LOG=1 to keep the log, HERMES_PYTHON (default: the tree's .venv or venv).
# Exit: 0 no new failures, 1 new failures, 2 the run failed without a parseable failure.
set -uo pipefail

ROOT=$(git rev-parse --show-toplevel) || exit 2
cd "$ROOT" || exit 2
LOG=$(mktemp "${TMPDIR:-/tmp}/hermes-tests.XXXXXX")

# Upstream's runner provisions a PM test environment (a tool store under ~/.hermes) unless
# HERMES_PYTHON names an interpreter with pytest; point it at this tree's venv instead.
if [ -z "${HERMES_PYTHON:-}" ]; then
  for candidate in "$ROOT/.venv/bin/python" "$ROOT/venv/bin/python"; do
    if [ -x "$candidate" ] && "$candidate" -c 'import pytest' 2>/dev/null; then
      export HERMES_PYTHON="$candidate"
      break
    fi
  done
fi
[ -n "${HERMES_PYTHON:-}" ] || { echo "no venv with pytest under $ROOT; set HERMES_PYTHON" >&2; exit 2; }

scripts/run_tests.sh -j "${JOBS:-2}" "$@" >"$LOG" 2>&1
rc=$?
grep -E '^=== Summary' "$LOG"

python3 - "$LOG" .peter/known-failures.txt "$rc" "$@" <<'PY'
import re, sys
log, known_path, rc, scope = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4:]

failed = set()
for line in open(log, encoding="utf-8", errors="replace"):
    m = re.match(r"^(?:FAILED|ERROR) (\S.*?)(?: - .*)?$", line.rstrip("\n"))
    if m:
        failed.add(m.group(1))

known = []
for line in open(known_path, encoding="utf-8"):
    if line.strip() and not line.startswith("#"):
        known.append(line.split("\t", 1)[0].rstrip())

def is_known(node):
    return any(node == k or node.startswith(k + "::") for k in known)

def in_scope(k):
    return not scope or any(k.startswith(s.rstrip("/")) for s in scope)

new = sorted(n for n in failed if not is_known(n))
fixed = sorted(k for k in known if in_scope(k)
               and not any(n == k or n.startswith(k + "::") for n in failed))

print(f"failed: {len(failed)} ({len(failed) - len(new)} known)")
if fixed:
    print(f"known failures that now pass (consider removing from {known_path}):")
    print("\n".join("  " + k for k in fixed))
if new:
    print(f"NEW failures (not in {known_path}):")
    print("\n".join("  " + n for n in new))
    sys.exit(1)
if rc != 0 and not failed:
    print("run_tests.sh failed but no FAILED/ERROR line was parsed")
    sys.exit(2)
PY
status=$?
if [ "${KEEP_LOG:-0}" = 1 ] || [ $status -ne 0 ]; then echo "log: $LOG"; else rm -f "$LOG"; fi
exit $status
