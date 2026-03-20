#!/bin/zsh
# stop.sh — Zatrzymuje backend i frontend (po PID lub porcie)

REPO="$(cd "$(dirname "$0")" && pwd)"
PID_DIR="$REPO/.pids"

echo "🛑 WhalePool — zatrzymywanie..."

# ── Zabij po zapisanych PID ───────────────────────────────────
for service in backend django frontend; do
    PID_FILE="$PID_DIR/$service.pid"
    if [[ -f "$PID_FILE" ]]; then
        PID=$(cat "$PID_FILE")
        if kill -0 "$PID" 2>/dev/null; then
            kill "$PID" 2>/dev/null
            echo "   ✅ $service (PID $PID) zatrzymany"
        fi
        rm -f "$PID_FILE"
    fi
done

# ── Fallback: zabij po porcie ─────────────────────────────────
lsof -ti:8000 | xargs kill -9 2>/dev/null && echo "   ✅ Port 8000 wyczyszczony" || true
lsof -ti:8001 | xargs kill -9 2>/dev/null && echo "   ✅ Port 8001 wyczyszczony" || true
lsof -ti:5173 | xargs kill -9 2>/dev/null && echo "   ✅ Port 5173 wyczyszczony" || true

echo "   Done."
