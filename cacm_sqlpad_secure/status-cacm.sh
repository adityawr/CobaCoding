#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"

cd "$PROJECT_DIR"
docker compose -f "$PROJECT_DIR/compose.yaml" -f "$SCRIPT_DIR/compose.secure.yaml" ps
echo
docker compose -f "$PROJECT_DIR/compose.yaml" -f "$SCRIPT_DIR/compose.secure.yaml" logs --tail=80 gateway
