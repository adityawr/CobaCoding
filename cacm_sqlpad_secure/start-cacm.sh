#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
BASE_COMPOSE="$PROJECT_DIR/compose.yaml"
SECURE_COMPOSE="$SCRIPT_DIR/compose.secure.yaml"

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker belum tersedia. Jalankan Docker Desktop terlebih dahulu."
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker Desktop belum aktif. Buka Docker Desktop lalu jalankan kembali script ini."
  exit 1
fi
if [[ ! -f "$BASE_COMPOSE" ]]; then
  echo "File tidak ditemukan: $BASE_COMPOSE"
  exit 1
fi
if [[ ! -f "$PROJECT_DIR/.env" ]]; then
  echo "File .env SQLPad tidak ditemukan di $PROJECT_DIR"
  exit 1
fi
if [[ ! -r "$PROJECT_DIR/sqlpad-db/cacm_supervision_enterprise.db" ]]; then
  echo "Database dummy tidak ditemukan atau tidak dapat dibaca."
  exit 1
fi

cd "$PROJECT_DIR"
docker compose -f "$BASE_COMPOSE" -f "$SECURE_COMPOSE" config --quiet
docker compose -f "$BASE_COMPOSE" -f "$SECURE_COMPOSE" up -d --build

echo
echo "CACM pilot aktif:"
echo "  SQLPad    http://127.0.0.1:3000"
echo "  Gateway   http://127.0.0.1:8000/health"
echo "  API docs  http://127.0.0.1:8000/docs"
echo
echo "Log: $SCRIPT_DIR/status-cacm.sh"

if command -v open >/dev/null 2>&1; then
  open "http://127.0.0.1:3000"
fi
