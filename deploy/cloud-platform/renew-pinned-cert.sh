#!/usr/bin/env bash
set -euo pipefail

base=/www/APP/QWEN2.1/tls
if openssl x509 -in "$base/server.crt" -checkend 2592000 -noout >/dev/null; then
    echo "Certificate does not need renewal yet"
    exit 0
fi

temporary="$(mktemp -d "$base/.renew-XXXXXX")"
trap 'rm -rf "$temporary"' EXIT
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup="$base/backup-$stamp"
mkdir -m 700 "$backup"
cp -p "$base/server.key" "$base/server.crt" "$backup/"

openssl req -new -nodes -newkey rsa:3072 \
    -keyout "$temporary/server.key" -out "$temporary/server.csr" \
    -subj '/CN=115.231.35.105' >/dev/null 2>&1
openssl x509 -req -in "$temporary/server.csr" \
    -CA "$base/ca.crt" -CAkey "$base/ca.key" -CAcreateserial \
    -out "$temporary/server.crt" -days 365 -extfile "$base/server.ext" >/dev/null 2>&1
openssl verify -CAfile "$base/ca.crt" "$temporary/server.crt" >/dev/null
chmod 600 "$temporary/server.key"
chmod 644 "$temporary/server.crt"
mv "$temporary/server.key" "$base/server.key"
mv "$temporary/server.crt" "$base/server.crt"

if ! nginx -t; then
    cp -p "$backup/server.key" "$backup/server.crt" "$base/"
    exit 1
fi
if ! systemctl reload nginx; then
    cp -p "$backup/server.key" "$backup/server.crt" "$base/"
    nginx -t
    systemctl reload nginx
    exit 1
fi
echo "Certificate renewed; backup: $backup"
