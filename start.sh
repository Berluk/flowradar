#!/bin/zsh
# start.sh — Uruchamia backend + frontend w tle (bez nowych okien Terminal.app)
# Logi: /tmp/whalepool_backend.log  /tmp/whalepool_frontend.log
# Zatrzymanie: ./stop.sh lub make stop

REPO="$(cd "$(dirname "$0")" && pwd)"
PID_DIR="$REPO/.pids"
mkdir -p "$PID_DIR"

# ── Czyszczenie poprzednich procesów ────────────────────────
lsof -ti:8000 | xargs kill -9 2>/dev/null; sleep 0.3
lsof -ti:5173 | xargs kill -9 2>/dev/null; sleep 0.3

# ── Backend ───────────────────────────────────────────────────
echo "▶ Starting backend  → http://localhost:8000"
nohup "$REPO/env/bin/python" -m uvicorn backend.main:app --port 8000 --reload \
    > /tmp/whalepool_backend.log 2>&1 &
echo $! > "$PID_DIR/backend.pid"

# ── Frontend ──────────────────────────────────────────────────
echo "▶ Starting frontend → http://localhost:5173"
nohup bash -c "cd '$REPO/frontend' && npm run dev" \
    > /tmp/whalepool_frontend.log 2>&1 &
echo $! > "$PID_DIR/frontend.pid"

# ── Czekaj na startup ─────────────────────────────────────────
printf "  Waiting for servers"
for i in $(seq 1 12); do
    sleep 0.5
    printf "."
    if lsof -ti:8000 >/dev/null 2>&1 && lsof -ti:5173 >/dev/null 2>&1; then
        break
    fi
done
echo ""

# ── Status ────────────────────────────────────────────────────
if lsof -ti:8000 >/dev/null 2>&1 && lsof -ti:5173 >/dev/null 2>&1; then
    echo ""
    echo "✅ WhalePool is running:"
    echo "   Backend  → http://localhost:8000/api/health"
    echo "   Frontend → http://localhost:5173"
    echo ""
    echo "   Logi backend:  tail -f /tmp/whalepool_backend.log"
    echo "   Logi frontend: tail -f /tmp/whalepool_frontend.log"
    echo "   Zatrzymaj:     ./stop.sh  lub  make stop"
    echo ""
    echo "🌐 Otwieram przeglądarkę..."
    sleep 1
    open "http://localhost:5173"
else
    echo ""
    echo "⚠️  Coś poszło nie tak. Sprawdź logi:"
    echo "   tail -20 /tmp/whalepool_backend.log"
    echo "   tail -20 /tmp/whalepool_frontend.log"
    exit 1
fi
