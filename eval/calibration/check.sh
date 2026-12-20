#!/usr/bin/env bash
# Self-check for run.sh. A stub `uv` stands in for the audit: no network, no real site.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

work="$tmp/eval/calibration"
mkdir -p "$work" "$tmp/bin"
cp "$here/run.sh" "$work/run.sh"
cat > "$tmp/bin/uv" <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "$UV_LOG"
case "$*" in *broken*) echo "stub failure" >&2; exit 1 ;; esac
echo '{"stub": true}'
STUB
chmod +x "$tmp/bin/uv"
export PATH="$tmp/bin:$PATH" UV_LOG="$tmp/uv.log" CALIBRATION_DELAY=0 CALIBRATION_PAGES=3
: > "$UV_LOG"

fail() { echo "FAIL: $1" >&2; exit 1; }

# 1. No site list: refuses and audits nothing.
if bash "$work/run.sh" >/dev/null 2>&1; then fail "ran without sites.txt"; fi
[ ! -s "$UV_LOG" ] || fail "audited without sites.txt"

# 2. Fewer than 10 sites: refuses and audits nothing.
for i in 1 2 3 4 5 6 7 8 9; do echo "https://site$i.invalid/"; done > "$work/sites.txt"
if bash "$work/run.sh" >/dev/null 2>&1; then fail "ran with 9 sites"; fi
[ ! -s "$UV_LOG" ] || fail "audited with 9 sites"

# 3. Ten sites, one failing; comments and blank lines are skipped.
{
  echo "# chosen list"
  echo
  for i in 1 2 3 4 5 6 7 8 9; do echo "https://site$i.invalid/"; done
  echo "http://broken.invalid/a/b?c=d"
} > "$work/sites.txt"
if bash "$work/run.sh" >/dev/null 2>&1; then fail "exit 0 although a site failed"; fi
[ "$(wc -l < "$UV_LOG")" -eq 10 ] || fail "expected 10 audits"
grep -qx "run sitescope audit https://site1.invalid/ --pages 3 --json" "$UV_LOG" || fail "wrong audit command"
[ "$(ls "$work/results"/*.json | wc -l)" -eq 9 ] || fail "expected 9 result files"
grep -q '"stub": true' "$work/results/site1.invalid.json" || fail "result file lacks the audit output"
grep -q "stub failure" "$work/results/broken.invalid_a_b_c_d.err" || fail "failure was not recorded"
[ ! -e "$work/results/broken.invalid_a_b_c_d.json" ] || fail "failed site left a result file"

echo "ok"
