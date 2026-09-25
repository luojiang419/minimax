#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project="${CLOUD_COMPOSE_PROJECT:-minimax-cloud-staging}"
backup_dir="${1:-/www/APP/QWEN2.1/backups}"
mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
db_temp="$backup_dir/cloud-db-$stamp.sql.gz.tmp"
objects_temp="$backup_dir/cloud-objects-$stamp.tar.gz.tmp"
trap 'rm -f "$db_temp" "$objects_temp"' EXIT

docker compose -p "$project" -f "$here/compose.yml" --env-file "$here/.env" \
  exec -T db pg_dump -U minimax_cloud -d minimax_cloud | gzip -9 > "$db_temp"
test -s "$db_temp"

docker compose -p "$project" -f "$here/compose.yml" --env-file "$here/.env" \
  exec -T api python -c 'import sys,tarfile; t=tarfile.open(fileobj=sys.stdout.buffer,mode="w|gz"); t.add("/srv/private",arcname="objects"); t.close()' > "$objects_temp"
test -s "$objects_temp"

mv "$db_temp" "$backup_dir/cloud-db-$stamp.sql.gz"
mv "$objects_temp" "$backup_dir/cloud-objects-$stamp.tar.gz"
trap - EXIT
echo "Backup created: $stamp"
