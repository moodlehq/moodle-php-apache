#!/usr/bin/env bash
set -euo pipefail

if [[ -z ${1:-} && ( ${GITHUB_EVENT_NAME:-} == push || ${GITHUB_EVENT_NAME:-} == pull_request ) ]]; then
    matrix=$(bash .github/scripts/changed-build-matrix.sh "${BASE_SHA:-}" "${HEAD_SHA:-}" "$GITHUB_EVENT_NAME")
else
    matrix=$(bash .github/scripts/build-matrix.sh "${1:-}")
fi
while IFS=$'\t' read -r version context; do
    base=$(bash .github/scripts/base-image.sh "$context")
    matrix=$(jq -c --arg id "$version" --arg base "$base" \
        'map(if .id == $id then . + {base: $base} else . end)' <<< "$matrix")
done < <(jq -r '.[] | [.id, .context] | @tsv' <<< "$matrix")
echo "$matrix"
