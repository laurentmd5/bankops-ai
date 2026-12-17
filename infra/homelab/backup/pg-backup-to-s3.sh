#!/usr/bin/env bash
# Encrypted PostgreSQL backup -> HomeLab SeaweedFS S3 (10.20.0.3:8333) via WireGuard
# Credentials and encryption passphrase MUST be provided via environment variables (never hardcoded).
set -euo pipefail

: "${PGHOST:?PGHOST required}"
: "${PGUSER:?PGUSER required}"
: "${PGDATABASE:?PGDATABASE required}"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY required}"
: "${S3_ENDPOINT:=http://10.20.0.3:8333}"
: "${S3_BUCKET:=bankops-backups}"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT
chmod 700 "$WORKDIR"

DUMP_FILE="${WORKDIR}/bankops-${TS}.dump"
ENC_FILE="${DUMP_FILE}.enc"

pg_dump --format=custom --no-owner --no-privileges -h "$PGHOST" -U "$PGUSER" "$PGDATABASE" -f "$DUMP_FILE"
openssl enc -aes-256-cbc -pbkdf2 -salt -in "$DUMP_FILE" -out "$ENC_FILE" -pass env:BACKUP_ENCRYPTION_KEY
sha256sum "$ENC_FILE" > "${ENC_FILE}.sha256"

aws --endpoint-url "$S3_ENDPOINT" s3 cp "$ENC_FILE" "s3://${S3_BUCKET}/postgres/bankops-${TS}.dump.enc"
aws --endpoint-url "$S3_ENDPOINT" s3 cp "${ENC_FILE}.sha256" "s3://${S3_BUCKET}/postgres/bankops-${TS}.dump.enc.sha256"
echo "Encrypted backup uploaded to ${S3_ENDPOINT}/${S3_BUCKET}/postgres/bankops-${TS}.dump.enc"
