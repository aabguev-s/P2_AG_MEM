#!/bin/sh
set -eu

DB_FILE="${AGMEM_DB:-/app/data/agmem.db}"
IMG_PATH="${AGMEM_IMG_DIR:-/app/data/imagenes}"

mkdir -p "$(dirname "$DB_FILE")" "$IMG_PATH"

# On first boot (no DB yet), try an initial sync from Instagram if credentials exist.
# Never block API startup if Instagram is temporarily unavailable.
if [ ! -f "$DB_FILE" ] && [ -n "${IG_ACCESS_TOKEN:-}" ] && [ -n "${IG_USER_ID:-}" ]; then
    echo "[AG-MEM] Initial boot detected — running Instagram sync..."
    python -m ag_mem sync || echo "[AG-MEM] Initial sync failed; continuing startup."
fi

exec uvicorn ag_mem.api:app --host 0.0.0.0 --port "${PORT:-7860}"
