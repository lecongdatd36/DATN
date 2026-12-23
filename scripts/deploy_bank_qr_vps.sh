#!/usr/bin/env bash
# Run as the VPS administrator from /opt/comque/app after pulling master.
set -euo pipefail
cd /opt/comque/app

backup_dir="/opt/comque/backups/bank-qr-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
cp .dockerignore Dockerfile docker-compose.vps.yml "$backup_dir/"
git diff --binary > "$backup_dir/local-changes.patch"

docker exec -i comque-sqlserver bash <<'SQLBACKUP'
set -euo pipefail
export SQLCMDPASSWORD="${MSSQL_SA_PASSWORD:-${SA_PASSWORD:-}}"
test -n "$SQLCMDPASSWORD"
sqlcmd=/opt/mssql-tools18/bin/sqlcmd
if [ ! -x "$sqlcmd" ]; then sqlcmd=/opt/mssql-tools/bin/sqlcmd; fi
backup_file="/var/opt/mssql/data/comque-before-booking-qr-$(date +%Y%m%d-%H%M%S).bak"
"$sqlcmd" -S localhost -U sa -C -b -Q "BACKUP DATABASE [QLNH_SQLSERVER] TO DISK = N'$backup_file' WITH COPY_ONLY, CHECKSUM; RESTORE VERIFYONLY FROM DISK = N'$backup_file' WITH CHECKSUM;"
printf 'BACKUP_OK: %s\n' "$backup_file"
SQLBACKUP

docker compose -f docker-compose.vps.yml build web
docker compose -f docker-compose.vps.yml stop web
docker exec comque-sqlserver sh -c 'printf "%s" "${MSSQL_SA_PASSWORD:-${SA_PASSWORD:-}}"' |
docker compose -f docker-compose.vps.yml run --rm --no-deps -T web python manage.py shell -c '
import sys
from django.db import connections
from django.core.management import call_command
password = sys.stdin.read()
if not password:
    raise SystemExit("Khong tim thay mat khau quan tri SQL.")
connection = connections["default"]
connection.close()
connection.settings_dict.update(USER="sa", PASSWORD=password)
call_command("migrate", interactive=False)
'
docker compose -f docker-compose.vps.yml run --rm --no-deps -T web python manage.py collectstatic --noinput
docker compose -f docker-compose.vps.yml up -d --no-deps web
docker compose -f docker-compose.vps.yml exec -T web python manage.py migrate --check
docker compose -f docker-compose.vps.yml exec -T web python manage.py check
docker compose -f docker-compose.vps.yml ps
printf 'DEPLOY_OK\n'
