#!/usr/bin/env bash
set -euo pipefail

context=$1
base=$(sed -n 's/^ARG BASE_IMAGE=//p' "$context/Dockerfile")
if [[ ! "$base" =~ ^[a-z0-9][a-z0-9._/-]*:[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]]; then
    echo "Invalid BASE_IMAGE in $context/Dockerfile: $base" >&2
    exit 1
fi

digest=$(docker buildx imagetools inspect "$base" --format '{{.Manifest.Digest}}')
if [[ ! "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo "Invalid manifest digest for $base: $digest" >&2
    exit 1
fi
echo "$base@$digest"
