#!/usr/bin/env bash
# run-ui.sh — the browser tests (skills/godfather/scripts/tests/*.mjs), each in its own sandbox (tests/sandbox.sh).
#
#   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core tests/run-ui.sh [words…]
#
# Each test starts a throwaway dashboard on a port of its own and drives it in Chromium (playwright's, from
# ~/.cache/ms-playwright). Words limit the run to test files whose name contains one of them.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -z "${PLAYWRIGHT_CORE:-}" ]; then
  PLAYWRIGHT_CORE=$(node -e "console.log(require.resolve('playwright-core').replace(/\/index\.js$/, ''))" 2>/dev/null || true)
fi
[ -n "$PLAYWRIGHT_CORE" ] || { echo "run-ui: set PLAYWRIGHT_CORE to a playwright-core folder (npm i playwright-core)" >&2; exit 2; }
export PLAYWRIGHT_CORE
pass=0; fail=0; failed=()
for t in "$ROOT"/skills/godfather/scripts/tests/*.mjs; do
  name=$(basename "$t")
  if [ $# -gt 0 ]; then
    keep=0; for w in "$@"; do case "$name" in *"$w"*) keep=1 ;; esac; done
    [ "$keep" = 1 ] || continue
  fi
  start=$(date +%s)
  run=(node "$t")
  # These two read a dashboard at http://localhost:8775 (the live one, run by hand): in the sandbox, a throwaway one.
  case "$name" in chat_view.mjs|ui_weight.mjs)
    run=(bash -c 'mkdir -p "$HOME/.config/varys"; echo PRESET=engineer >> "$HOME/.config/varys/config"  # today'"'"'s words, no "Who are you?" (#59)
      python3 "$1" >/dev/null 2>&1 & for _ in $(seq 1 40); do curl -fs http://localhost:8775/api/state >/dev/null && break; sleep 0.5; done; node "$2"; r=$?; kill %1; exit $r' _ "$ROOT/skills/godfather/scripts/godfather-ui" "$t") ;;
  esac
  if out=$("$ROOT/tests/sandbox.sh" "${run[@]}" 2>&1); then
    pass=$((pass + 1)); printf 'ok    %-24s %3ss\n' "$name" "$(( $(date +%s) - start ))"
  else
    fail=$((fail + 1)); failed+=("$name"); printf 'FAIL  %-24s %3ss\n' "$name" "$(( $(date +%s) - start ))"
    printf '%s\n' "$out" | grep -E "FAIL|Error|error" | head -12 | sed 's/^/      /'
  fi
done
echo "browser tests: $pass passed, $fail failed${failed[*]:+ (${failed[*]})}"
[ "$fail" = 0 ]
