#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"

cd "$PROJECT_DIR"
docker compose -f "$PROJECT_DIR/compose.yaml" -f "$SCRIPT_DIR/compose.secure.yaml" down
echo "SQLPad dan secure gateway dihentikan. Volume SQLPad tidak dihapus."
