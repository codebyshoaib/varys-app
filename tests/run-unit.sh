#!/usr/bin/env bash
# run-unit.sh — every Python and shell test of both skills, each in its own sandbox (tests/sandbox.sh).
#
#   tests/run-unit.sh            all of them
#   tests/run-unit.sh gate wake  only the tests whose file name contains one of the words
#
# The browser tests (*.mjs) need playwright-core and a Chromium: tests/run-ui.sh.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
pass=0; fail=0; failed=()
for t in "$ROOT"/skills/godfather/scripts/tests/test_*.py "$ROOT"/skills/godfather/scripts/tests/test_*.sh \
         "$ROOT"/skills/session-tools/scripts/tests/test_*.sh "$ROOT"/tests/unit/test_*.py "$ROOT"/tests/unit/test_*.sh; do
  [ -f "$t" ] || continue
  name=$(basename "$t")
  if [ $# -gt 0 ]; then
    keep=0; for w in "$@"; do case "$name" in *"$w"*) keep=1 ;; esac; done
    [ "$keep" = 1 ] || continue
  fi
  case "$t" in *.py) run=(python3 "$t") ;; *) run=(bash "$t") ;; esac
  start=$(date +%s)
  if out=$("$ROOT/tests/sandbox.sh" "${run[@]}" 2>&1); then
    pass=$((pass + 1)); printf 'ok    %-28s %3ss\n' "$name" "$(( $(date +%s) - start ))"
  else
    fail=$((fail + 1)); failed+=("$name"); printf 'FAIL  %-28s %3ss\n' "$name" "$(( $(date +%s) - start ))"
    printf '%s\n' "$out" | tail -25 | sed 's/^/      /'
  fi
done
echo "unit tests: $pass passed, $fail failed${failed[*]:+ (${failed[*]})}"
[ "$fail" = 0 ]
