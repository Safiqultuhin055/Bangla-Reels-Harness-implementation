#!/usr/bin/env bash
# Run a command in CI and, if it fails, turn its output into GitHub error annotations.
#
# Annotations are public on a public repository, while the raw Actions logs need a GitHub login,
# so every failure must be readable from the annotations alone:
#   - pytest: one annotation per "FAILED ..." / "ERROR ..." line of its short test summary (-ra);
#   - anything else (apt, pip, npm, or pytest dying before any test ran): one annotation with the
#     last lines of output.
# GitHub keeps at most 10 error annotations per step, so after 9 single ones the rest are folded
# into one. The same text also goes to the job summary.
#
# Usage: run-annotated.sh <title> <command> [args...]
set -uo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: $0 <title> <command> [args...]" >&2
  exit 2
fi
title=$1
shift

# Workflow-command escaping (https://github.com/actions/toolkit/blob/main/packages/core/src/command.ts).
escape_data() {
  sed -e 's/%/%25/g' -e 's/\r/%0D/g' | awk 'NR > 1 { printf "%%0A" } { printf "%s", $0 }'
}
escape_property() {
  printf '%s' "$1" | escape_data | sed -e 's/:/%3A/g' -e 's/,/%2C/g'
}
# annotate <title>: one error annotation whose (multi-line) message is read from stdin.
annotate() {
  printf '::error title=%s::%s\n' "$(escape_property "$1")" "$(cut -c1-1000 | escape_data)"
}

log=$(mktemp)
trap 'rm -f "$log"' EXIT

"$@" 2>&1 | tee "$log"
status=${PIPESTATUS[0]}
if [ "$status" -eq 0 ]; then
  exit 0
fi

failures=$(grep -E '^(FAILED|ERROR) ' "$log" | head -n 59 || true)
if [ -n "$failures" ]; then
  count=$(printf '%s\n' "$failures" | wc -l)
  printf '%s\n' "$failures" | head -n 9 | while IFS= read -r line; do
    printf '%s\n' "$line" | annotate "$title"
  done
  if [ "$count" -gt 9 ]; then
    printf '%s\n' "$failures" | tail -n +10 | cut -c1-300 | annotate "$title: $((count - 9)) more"
  fi
  details=$failures
else
  details=$(tail -n 40 "$log" | cut -c1-300)
  printf '%s\n' "$details" | annotate "$title failed (exit code $status)"
fi

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    printf '### %s failed (exit code %s)\n\n```text\n' "$title" "$status"
    printf '%s\n' "$details"
    printf '```\n'
  } >> "$GITHUB_STEP_SUMMARY"
fi
exit "$status"
