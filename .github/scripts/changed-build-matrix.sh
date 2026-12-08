#!/usr/bin/env bash
set -euo pipefail

matrix=$(bash .github/scripts/build-matrix.sh)
base=${1:-}
head=${2:-}
event=${3:-push}
changes=$(mktemp)
trap 'rm -f "$changes"' EXIT

if [[ "$event" == pull_request ]]; then
    base=$(git merge-base "$base" "$head" 2>/dev/null) || base=
fi
if [[ -z "$base" || -z "$head" ]] ||
    ! git diff --no-renames --name-only -z "$base" "$head" -- > "$changes"; then
    echo "Change comparison unavailable; building all images" >&2
    echo "$matrix"
    exit 0
fi

selected='[]'
while IFS= read -r -d '' path; do
    case "$path" in
        *.md|*.rst|*.adoc|docs/*) continue ;;
        versions/*)
            version=${path#versions/}
            version=${version%%/*}
            selected=$(jq -c --arg id "$version" '. + [$id]' <<< "$selected")
            ;;
        Dockerfile|.dockerignore|root/*|tests/fixtures/*|tests/docker-entrypoint.d/*)
            selected=$(jq -c '. + ["main"]' <<< "$selected")
            ;;
        *)
            echo "$matrix"
            exit 0
            ;;
    esac
done < "$changes"

jq -c --argjson selected "$selected" \
    '[.[] | select(.id as $id | $selected | index($id))]' <<< "$matrix"
