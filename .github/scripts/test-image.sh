#!/usr/bin/env bash
set -euo pipefail

context=$(cd "$1" && pwd -P)
image=$2
prefix="moodle-php-apache-test-${GITHUB_RUN_ID:-local}-$$"
containers=()

cleanup() {
    status=$?
    trap - EXIT
    for container in "${containers[@]}"; do
        if (( status != 0 )); then
            docker logs "$container" || true
        fi
        docker rm -f "$container" >/dev/null || true
    done
    exit "$status"
}
trap cleanup EXIT

start_container() {
    name="$prefix-${#containers[@]}"
    docker run --name "$name" -d -p 127.0.0.1::80 "$@" "$image" >/dev/null
    containers+=("$name")
}

check_http() {
    local port status attempt
    port=$(docker port "$1" 80/tcp)
    for ((attempt = 0; attempt <= 10; attempt++)); do
        if curl --fail --silent --show-error --retry 10 --retry-connrefused --retry-delay 1 \
            --max-time 2 "http://${port}/$2"; then
            return 0
        else
            status=$?
        fi
        if (( status != 56 || attempt == 10 )); then
            return "$status"
        fi
        sleep 1
    done
}

fixtures="$context/tests/fixtures"
if [[ -d "$fixtures/entrypoint" ]]; then
    fixtures="$fixtures/entrypoint"
fi

start_container \
    -v "$fixtures:/var/www/html" \
    -v "$context/tests/docker-entrypoint.d:/docker-entrypoint.d" \
    -e PHP_INI-memory_limit=256M \
    -e PHP_INI-apc.enabled=0 \
    -e PHP_INI-apc.enable_cli=0 \
    -e PHP_INI-pcov.enabled=1 \
    -e PHP_INI-upload_max_filesize=20M \
    -e PHP_EXTENSION_xhprof=1
docker exec "$name" php /var/www/html/test.php
docker exec "$name" php /var/www/html/check-ini.php
docker exec "$name" php /var/www/html/check-entrypoint-scripts.php
if [[ "$context" != */versions/8.1-bookworm ]]; then
    docker exec "$name" sh -ec '
        test "$phpcmd" = php
        test "$gitcmd" = git
        test -z "${PACKAGES_JAVA+x}"
        test -z "${PACKAGES_RUNTIME+x}"
        for command in composer php git curl unzip jq; do
            command -v "$command" >/dev/null
        done
        test -f /etc/ssl/certs/ca-certificates.crt
    '
    for version in 22 24 26; do
        docker run --rm -e "NODE_VERSION=$version" "$image" sh -ec '
            case "$(node --version)" in "v${NODE_VERSION}."*) ;; *) exit 1 ;; esac
            npm --version
            npx --version
            test "$validator" = "/usr/local/node${NODE_VERSION}/lib/node_modules/vnu-jar/build/dist/vnu.jar"
            java -jar "$validator" --version
        '
    done
    for version in 20 ""; do
        if output=$(docker run --rm -e "NODE_VERSION=$version" "$image" true 2>&1); then
            echo "Unexpected success for NODE_VERSION='$version'" >&2
            exit 1
        fi
        if [[ "$output" != *"Unsupported NODE_VERSION='$version'"* ]]; then
            echo "Missing error for NODE_VERSION='$version': $output" >&2
            exit 1
        fi
    done
fi
if [[ -f "$fixtures/check-php-patches.php" ]]; then
    docker exec "$name" php /var/www/html/check-php-patches.php
fi
check_http "$name" test.php
check_http "$name" check-ini.php

documentroot="$context/tests/fixtures/documentroot"
if [[ -d "$documentroot" ]]; then
    start_container -v "$documentroot:/var/www/html"
    check_http "$name" test.php
    start_container -v "$documentroot/public:/var/www/html"
    check_http "$name" test.php
    start_container -v "$documentroot:/srv/moodle" -e APACHE_DOCUMENT_ROOT=/srv/moodle
    check_http "$name" notpublic.php
    start_container -v "$documentroot/public:/srv/moodle" -e APACHE_DOCUMENT_ROOT=/srv/moodle
    check_http "$name" test.php
fi
