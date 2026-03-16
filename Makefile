PYTHON = python3
CLEANUP_SCRIPT = cleanup_charts.py
WHALE_SCRIPT  = whale_pool_feed.py
WHALE_LEGACY  = whale_pool_feed_legacy.py
WHALE_BETA    = whale_pool_feed_beta.py
BULK_SCRIPT   = bulk_udpate_db_data.py

.PHONY: help feed scan build buildall buildbeta beta_feed beta_scan clean legacy_feed legacy_scan test test-main test-legacy test-integration verify-lake

help:
	@echo "🛠️  FINRA Dark Pool Toolset"
	@echo "================================================="
	@echo ""
	@echo "── WHALE (główny — dual-stream: Intraday + Block VWAP) ───────────────"
	@echo "  make feed FILE=plik.csv           -> Ingestion 1 pliku do whale_pool_lake.parquet"
	@echo "  make scan TICKER=XYZ              -> Analiza CVD dla tickera (próg dom 15%)"
	@echo "  make scan TICKER=XYZ MIN_DOM=10   -> Analiza CVD z niższym progiem dominacji"
	@echo "  make build                        -> Bulk: wszystkie CSV -> whale_pool_lake.parquet"
	@echo "  make buildall                     -> Bulk: wszystkie CSV -> WSZYSTKIE trzy jeziora"
	@echo ""
	@echo "── WHALE BETA (ADV log-scaled floor + audit + validator) ─────────────"
	@echo "  make beta_feed FILE=plik.csv      -> Ingestion 1 pliku do whale_pool_lake_beta.parquet"
	@echo "  make beta_scan TICKER=XYZ         -> Analiza beta dla tickera"
	@echo "  make buildbeta                    -> Bulk: wszystkie CSV -> whale_pool_lake_beta.parquet"
	@echo ""
	@echo "── WHALE LEGACY (stary — weighted CVD v1) ────────────────────────────"
	@echo "  make legacy_feed FILE=plik.csv    -> Ingestion do whale_pool_lake_legacy.parquet"
	@echo "  make legacy_scan TICKER=XYZ       -> Analiza legacy dla tickera"
	@echo ""
	@echo "── NARZĘDZIA ─────────────────────────────────────────────────────────"
	@echo "  make clean                        -> Czyszczenie starych wykresów (zachowuje 2 ostatnie)"
	@echo "  make test                         -> Wszystkie testy jednostkowe (main + legacy)"
	@echo "  make test-main                    -> Testy głównego skryptu (whale_pool_feed.py)"
	@echo "  make test-legacy                  -> Testy legacy (whale_pool_feed_legacy.py)"
	@echo "  make test-integration             -> Testy integralności jeziora (kompletność CSV vs lake)"
	@echo "  make verify-lake                  -> Pełna weryfikacja lake (wszystkie testy integracyjne)"
	@echo ""
	@echo "Przykłady:"
	@echo "  make feed FILE=dark_pool_feed/dp-eod-report-2026-03-14.csv"
	@echo "  make scan TICKER=NOW"
	@echo "  make scan TICKER=NVDA MIN_DOM=10"
	@echo "  make build"

DOM_FLAG = $(if $(MIN_DOM),--min_dom $(MIN_DOM),)

# ── WHALE (główny) ────────────────────────────────────────────────────────────

feed:
	@if [ -z "$(FILE)" ]; then echo "❌ BŁĄD: make feed FILE=nazwa_pliku.csv"; exit 1; fi
	$(PYTHON) $(WHALE_SCRIPT) --update_file $(FILE)

scan:
	@if [ -z "$(TICKER)" ]; then echo "❌ BŁĄD: make scan TICKER=AAPL"; exit 1; fi
	$(PYTHON) $(WHALE_SCRIPT) $(TICKER) $(DOM_FLAG)

build:
	$(PYTHON) $(BULK_SCRIPT)

buildall:
	$(PYTHON) $(BULK_SCRIPT) --all

buildbeta:
	$(PYTHON) $(BULK_SCRIPT) --beta

# ── WHALE BETA ────────────────────────────────────────────────────────────────

beta_feed:
	@if [ -z "$(FILE)" ]; then echo "❌ BŁĄD: make beta_feed FILE=nazwa_pliku.csv"; exit 1; fi
	$(PYTHON) $(WHALE_BETA) --update_file $(FILE)

beta_scan:
	@if [ -z "$(TICKER)" ]; then echo "❌ BŁĄD: make beta_scan TICKER=AAPL"; exit 1; fi
	$(PYTHON) $(WHALE_BETA) $(TICKER) $(DOM_FLAG)

# ── WHALE LEGACY ──────────────────────────────────────────────────────────────

legacy_feed:
	@if [ -z "$(FILE)" ]; then echo "❌ BŁĄD: make legacy_feed FILE=nazwa_pliku.csv"; exit 1; fi
	$(PYTHON) $(WHALE_LEGACY) --update_file $(FILE)

legacy_scan:
	@if [ -z "$(TICKER)" ]; then echo "❌ BŁĄD: make legacy_scan TICKER=AAPL"; exit 1; fi
	$(PYTHON) $(WHALE_LEGACY) $(TICKER) $(DOM_FLAG)


# ── TESTY ─────────────────────────────────────────────────────────────────────

test:
	$(PYTHON) -m pytest tests/ -v

test-main:
	$(PYTHON) -m pytest tests/main/ -v

test-legacy:
	$(PYTHON) -m pytest tests/legacy/ -v

test-integration:
	$(PYTHON) -m pytest tests/integration/ -m integration -v --tb=short

verify-lake:
	@echo "🔬 Weryfikacja integralności Data Lake..."
	$(PYTHON) lake_integrity.py

# ── NARZĘDZIA ─────────────────────────────────────────────────────────────────

clean:
	$(PYTHON) $(CLEANUP_SCRIPT)

# ── FULLSTACK (Backend + Frontend) ────────────────────────────────────────────

start:
	./start.sh

stop:
	./stop.sh

logs-backend:
	tail -f /tmp/whalepool_backend.log

logs-frontend:
	tail -f /tmp/whalepool_frontend.log

backend:
	source env/bin/activate && python -m uvicorn backend.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

dev:
	@echo "▶ Uruchom stack (w tle, bez nowych okien):"
	@echo "   make start"
	@echo ""
	@echo "▶ Zatrzymaj:"
	@echo "   make stop"
	@echo ""
	@echo "▶ Logi:"
	@echo "   make logs-backend"
	@echo "   make logs-frontend"

