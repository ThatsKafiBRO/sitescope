#!/usr/bin/env bash
# Audits every site in sites.txt (one address per line, '#' starts a comment) and writes
# one JSON result per site under results/. Sites are audited one at a time with a pause in
# between; the audit itself obeys robots.txt and opens pages in order.
#
#   CALIBRATION_PAGES  pages per site (default 5)
#   CALIBRATION_DELAY  seconds to wait between sites (default 30)
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
sites="$here/sites.txt"
results="$here/results"
pages="${CALIBRATION_PAGES:-5}"
delay="${CALIBRATION_DELAY:-30}"
min_sites=10

if [ ! -f "$sites" ]; then
  echo "Missing $sites: list at least $min_sites sites, one address per line." >&2
  exit 2
fi

urls=()
while IFS= read -r line || [ -n "$line" ]; do
  line="${line//[[:space:]]/}"
  case "$line" in '' | '#'*) continue ;; esac
  urls+=("$line")
done < "$sites"

if [ "${#urls[@]}" -lt "$min_sites" ]; then
  echo "$sites lists ${#urls[@]} sites; calibration needs at least $min_sites." >&2
  exit 2
fi

mkdir -p "$results"
cd "$here/../.."

failed=0
for i in "${!urls[@]}"; do
  url="${urls[$i]}"
  [ "$i" -eq 0 ] || sleep "$delay"
  name="${url#*://}"
  name="${name%/}"
  name="${name//[^A-Za-z0-9.-]/_}"
  echo "[$((i + 1))/${#urls[@]}] $url"
  if uv run sitescope audit "$url" --pages "$pages" --json \
    > "$results/$name.json" 2> "$results/$name.err" < /dev/null; then
    rm -f "$results/$name.err"
  else
    rm -f "$results/$name.json"
    failed=$((failed + 1))
    echo "  failed, see results/$name.err" >&2
  fi
done

echo "Done: $((${#urls[@]} - failed)) of ${#urls[@]} sites audited, results in $results"
[ "$failed" -eq 0 ]
