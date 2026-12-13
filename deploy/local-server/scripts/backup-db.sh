#!/bin/bash
# MySQL 일일 백업. 접속 정보는 실행 계정의 ~/.my.cnf 에서 읽는다.
# 사용법: backup-db.sh [백업 디렉터리]   (기본 /backup/babba, 14일 보관)

set -euo pipefail

BACKUP_DIR="${1:-/backup/babba}"
DB_NAME="${DB_NAME:-babba}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"

mkdir -p "$BACKUP_DIR"
target="${BACKUP_DIR}/${DB_NAME}-$(date +%F-%H%M).sql.gz"

mysqldump --single-transaction --routines --triggers --no-tablespaces "$DB_NAME" | gzip > "${target}.tmp"
mv "${target}.tmp" "$target"
find "$BACKUP_DIR" -name "${DB_NAME}-*.sql.gz" -mtime +"$RETENTION_DAYS" -delete

echo "✓ 백업 완료: $target"
