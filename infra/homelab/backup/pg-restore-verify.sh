#!/usr/bin/env bash
# Automated PostgreSQL restore & accounting reconciliation drill (RB-004 — measures RTO)
set -euo pipefail

: "${BACKUP_OBJECT:?BACKUP_OBJECT required (e.g. postgres/bankops-20261217T100000Z.dump.enc)}"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY required}"
: "${TARGET_PGHOST:?TARGET_PGHOST required}"
: "${TARGET_PGUSER:?TARGET_PGUSER required}"
: "${TARGET_PGDATABASE:?TARGET_PGDATABASE required}"
: "${S3_ENDPOINT:=http://10.20.0.3:8333}"
: "${S3_BUCKET:=bankops-backups}"

START_TS="$(date +%s)"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT
chmod 700 "$WORKDIR"

aws --endpoint-url "$S3_ENDPOINT" s3 cp "s3://${S3_BUCKET}/${BACKUP_OBJECT}" "${WORKDIR}/backup.dump.enc"
openssl enc -d -aes-256-cbc -pbkdf2 -in "${WORKDIR}/backup.dump.enc" -out "${WORKDIR}/backup.dump" -pass env:BACKUP_ENCRYPTION_KEY
pg_restore --clean --if-exists --no-owner -h "$TARGET_PGHOST" -U "$TARGET_PGUSER" -d "$TARGET_PGDATABASE" "${WORKDIR}/backup.dump"

END_TS="$(date +%s)"
echo "Restore completed in $((END_TS - START_TS))s. Next step: run GET /v1/admin/reconciliation to confirm is_balanced == true."
