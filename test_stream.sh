#!/bin/zsh
# test_stream.sh — uruchamia test streamingu w nowym oknie Terminal.app
osascript -e 'tell application "Terminal" to do script "cd /Users/lukasz/finra && source env/bin/activate && python3 test_stream.py 2>&1 | tee /tmp/stream_test.log; echo === DONE ==="'
echo "Test uruchomiony w nowym oknie Terminal.app"
echo "Log zapisywany do: /tmp/stream_test.log"
sleep 35
echo "=== Wynik testu ==="
cat /tmp/stream_test.log 2>/dev/null || echo "brak logu"

