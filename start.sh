#!/bin/zsh
# start.sh — Uruchamia backend + frontend w tle (bez nowych okien Terminal.app)
# Logi: /tmp/whalepool_backend.log  /tmp/whalepool_frontend.log
# Zatrzymanie: ./stop.sh lub make stop

REPO="$(cd "$(dirname "$0")" && pwd)"
PID_DIR="$REPO/.pids"
mkdir -p "$PID_DIR"

# Sprawdź czy Chrome ma już otwartą zakładkę z app — wtedy nie otwieraj nowej
CHROME_HAS_TAB=0
_chrome_check=$(osascript 2>/dev/null <<'APPLESCRIPT'
tell application "Google Chrome"
    repeat with w in windows
        repeat with t in tabs of w
            if URL of t starts with "http://localhost:5173" then return "yes"
        end repeat
    end repeat
    return "no"
end tell
APPLESCRIPT
)
[ "$_chrome_check" = "yes" ] && CHROME_HAS_TAB=1

# ── Czyszczenie poprzednich procesów ────────────────────────
lsof -ti:8000 | xargs kill -9 2>/dev/null; sleep 0.3
lsof -ti:8001 | xargs kill -9 2>/dev/null; sleep 0.3
lsof -ti:5173 | xargs kill -9 2>/dev/null; sleep 0.3

# ── Backend (Django ASGI — port 8000) ────────────────────────
echo "▶ Starting backend  → http://localhost:8000"
DJANGO_SETTINGS_MODULE=flowradar.settings.development \
nohup "$REPO/.venv/bin/python" -m uvicorn flowradar.asgi:application --port 8000 --reload --timeout-keep-alive 600 \
    > /tmp/whalepool_backend.log 2>&1 &
echo $! > "$PID_DIR/backend.pid"


# ── Frontend ──────────────────────────────────────────────────
echo "▶ Starting frontend → http://localhost:5173"
nohup bash -c "cd '$REPO/frontend' && npm run dev" \
    > /tmp/whalepool_frontend.log 2>&1 &
echo $! > "$PID_DIR/frontend.pid"

# ── Czekaj na startup ─────────────────────────────────────────
# Wait for Vite (port bind is enough — it serves quickly)
printf "  Waiting for frontend"
for i in $(seq 1 20); do
    sleep 0.3
    printf "."
    if lsof -ti:5173 >/dev/null 2>&1; then break; fi
done
echo ""

# Wait until /api/health returns 200.
# Checking the port alone is NOT enough — with --reload, the uvicorn reloader
# binds port 8000 before the worker subprocess finishes importing the app
# (matplotlib, yfinance, polars…). Opening the browser too early sends
# /api/lake/status while the worker is still loading → Vite proxy gets a
# connection error and returns 500.
printf "  Waiting for backend "
BACKEND_READY=0
for i in $(seq 1 30); do
    sleep 0.5
    printf "."
    HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/api/health 2>/dev/null)
    if [ "$HTTP_CODE" = "200" ]; then
        BACKEND_READY=1
        break
    fi
done
echo ""

# ── Status ────────────────────────────────────────────────────
if [ "$BACKEND_READY" = "1" ] && lsof -ti:5173 >/dev/null 2>&1; then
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
    if [ "$CHROME_HAS_TAB" = "1" ]; then
        echo "   (zakładka już otwarta — Vite odświeży ją automatycznie)"
    else
        open "http://localhost:5173"
    fi
else
    echo ""
    echo "⚠️  Coś poszło nie tak. Sprawdź logi:"
    echo "   tail -20 /tmp/whalepool_backend.log"
    echo "   tail -20 /tmp/whalepool_frontend.log"
    exit 1
fi
