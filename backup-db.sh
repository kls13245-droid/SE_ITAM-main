#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
# 데이터 폴더 (config/settings.py와 같은 규칙): ITAM_DATA_DIR → /etc/itam/data_dir → 코드 폴더
DATA_DIR="${ITAM_DATA_DIR:-}"
if [ -z "$DATA_DIR" ] && [ -f /etc/itam/data_dir ]; then
  DATA_DIR="$(head -n1 /etc/itam/data_dir | tr -d '[:space:]')"
fi
DATA_DIR="${DATA_DIR:-$ROOT}"
DB="$DATA_DIR/db.sqlite3"
BACKUP_DIR="${BACKUP_DIR:-$DATA_DIR/backups}"
KEEP="${KEEP:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"

# PostgreSQL을 쓰면 (환경변수 ITAM_DB_* 또는 /etc/itam/db.env, config/settings.py와 같은 규칙) pg_dump로 백업
if [ -f /etc/itam/db.env ]; then
  while IFS='=' read -r k v; do
    case "$k" in ITAM_DB_*) [ -z "${!k:-}" ] && export "$k=$(echo "$v" | tr -d "\"'" | xargs)";; esac
  done < <(grep -E '^ITAM_DB_[A-Z_]+=' /etc/itam/db.env)
fi
# PostgreSQL로 옮긴 서버(데이터 폴더에 MOVED_TO_POSTGRESQL 표시)에서 DB 설정이 빠지면 옛 SQLite를 백업하지 않고 멈춤
if [ -z "${ITAM_DB_ENGINE:-}" ] && [ -f "$DATA_DIR/MOVED_TO_POSTGRESQL" ]; then
  echo "이 서버의 DB는 PostgreSQL로 옮겨졌는데 DB 설정(ITAM_DB_ENGINE)이 없습니다. /etc/itam/db.env 를 확인하세요." >&2
  echo "옛 SQLite를 일부러 백업하려면: ITAM_DB_ENGINE=sqlite $0" >&2
  exit 1
fi
case "$(echo "${ITAM_DB_ENGINE:-sqlite}" | tr '[:upper:]' '[:lower:]')" in
  postgres|postgresql|pg)
    mkdir -p "$BACKUP_DIR"
    DEST="$BACKUP_DIR/db-$STAMP.pgdump"
    PGPASSWORD="${ITAM_DB_PASSWORD:-}" pg_dump -Fc -h "${ITAM_DB_HOST:-127.0.0.1}" -p "${ITAM_DB_PORT:-5432}" \
      -U "${ITAM_DB_USER:-itam}" -f "$DEST" "${ITAM_DB_NAME:-itam}"
    ls -1t "$BACKUP_DIR"/db-*.pgdump 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f
    echo "백업 완료 (PostgreSQL): $DEST"
    echo "되돌리기: pg_restore --clean -d ${ITAM_DB_NAME:-itam} $DEST"
    ls -lh "$DEST"
    exit 0
    ;;
esac

if [ ! -f "$DB" ]; then
  echo "DB 파일이 없습니다: $DB" >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
DEST="$BACKUP_DIR/db-$STAMP.sqlite3"

# 사용 중에도 안전하게 복사
if command -v sqlite3 >/dev/null 2>&1; then
  sqlite3 "$DB" ".backup '$DEST'"
else
  cp -a "$DB" "$DEST"
fi

# 오래된 백업 삭제 (기본 14개 유지)
ls -1t "$BACKUP_DIR"/db-*.sqlite3 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f

echo "백업 완료: $DEST"
ls -lh "$DEST"
