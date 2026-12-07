#!/usr/bin/env bash
set -euo pipefail

matrix=$(bash .github/scripts/build-matrix.sh "${1:-}")
while IFS=$'\t' read -r version context; do
    base=$(bash .github/scripts/base-image.sh "$context")
    matrix=$(jq -c --arg id "$version" --arg base "$base" \
        'map(if .id == $id then . + {base: $base} else . end)' <<< "$matrix")
done < <(jq -r '.[] | [.id, .context] | @tsv' <<< "$matrix")
echo "$matrix"
