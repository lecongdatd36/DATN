#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OCI_ENV_FILE="${OCI_ENV_FILE:-/etc/qlnh/qlnh.env}"
export OCI_ENV_FILE
cd "$ROOT_DIR"

if [[ ! -r "$OCI_ENV_FILE" ]]; then
    echo "OCI environment file is missing or unreadable: $OCI_ENV_FILE" >&2
    exit 1
fi

for key in PUBLIC_DOMAIN SECRET_KEY SQLSERVER_HOST SQLSERVER_DB SQLSERVER_USER SQLSERVER_PASSWORD; do
    if ! grep -Eq "^${key}=.+$" "$OCI_ENV_FILE"; then
        echo "Required value $key is missing from $OCI_ENV_FILE" >&2
        exit 1
    fi
done

if grep -Eq '^(PUBLIC_DOMAIN=app\.example\.com|SECRET_KEY=replace-with-|SQLSERVER_(HOST|DB|USER|PASSWORD)=(your-|replace-with-))' "$OCI_ENV_FILE"; then
    echo "Replace the example values in $OCI_ENV_FILE before deploying" >&2
    exit 1
fi

compose() {
    docker compose --env-file "$OCI_ENV_FILE" -f deploy/oci/compose.yaml "$@"
}

compose build web
compose run --rm --no-deps web python manage.py check
compose run --rm --no-deps web python manage.py check_sqlserver_connection
compose run --rm --no-deps web python manage.py migrate --no-input
compose run --rm --no-deps web python manage.py createcachetable qlnh_chatbot_cache
compose up -d --remove-orphans
