PYTHON = .venv/bin/python
CLEANUP_SCRIPT = cleanup_charts.py
WHALE_SCRIPT  = whale_pool_feed.py
WHALE_LEGACY  = whale_pool_feed_legacy.py
WHALE_BETA    = whale_pool_feed_beta.py
BULK_SCRIPT   = bulk_udpate_db_data.py

.PHONY: help feed scan build buildall buildbeta beta_feed beta_scan clean legacy_feed legacy_scan test test-main test-legacy test-integration check-after-upload verify-lake install install-dev lint format format-check django django-check django-migrate django-migrations django-admin-superuser migrate-data migrate-data-apply migrate

help:
	@echo "🛠️  FlowRadar Dark Pool Toolset"
	@echo "================================================="
	@echo ""
	@echo "── WHALE (main — dual-stream: Intraday + Block VWAP) ────────────────"
	@echo "  make feed FILE=file.csv           -> Ingest 1 file into whale_pool_lake.parquet"
	@echo "  make scan TICKER=XYZ              -> CVD analysis for ticker (dom threshold 15%)"
	@echo "  make scan TICKER=XYZ MIN_DOM=10   -> CVD analysis with lower dominance threshold"
	@echo "  make build                        -> Bulk: all CSVs -> whale_pool_lake.parquet"
	@echo "  make buildall                     -> Bulk: all CSVs -> ALL three lakes"
	@echo ""
	@echo "── WHALE BETA (ADV log-scaled floor + audit + validator) ─────────────"
	@echo "  make beta_feed FILE=file.csv      -> Ingest 1 file into whale_pool_lake_beta.parquet"
	@echo "  make beta_scan TICKER=XYZ         -> Beta analysis for ticker"
	@echo "  make buildbeta                    -> Bulk: all CSVs -> whale_pool_lake_beta.parquet"
	@echo ""
	@echo "── WHALE LEGACY (old — weighted CVD v1) ──────────────────────────────"
	@echo "  make legacy_feed FILE=file.csv    -> Ingest into whale_pool_lake_legacy.parquet"
	@echo "  make legacy_scan TICKER=XYZ       -> Legacy analysis for ticker"
	@echo ""
	@echo "── TOOLS ─────────────────────────────────────────────────────────────"
	@echo "  make clean                        -> Remove old charts (keeps last 2 per ticker)"
	@echo "  make lint                         -> ruff check (linter, no auto-fix)"
	@echo "  make format                       -> ruff format + ruff check --fix (auto-fix)"
	@echo "  make format-check                 -> CI dry-run: check formatting without writing"
	@echo "  make test                         -> All unit tests (main + legacy)"
	@echo "  make test-main                    -> Tests for main script (whale_pool_feed.py)"
	@echo "  make test-legacy                  -> Legacy tests (whale_pool_feed_legacy.py)"
	@echo "  make test-integration             -> Lake integrity tests (CSV completeness vs lake)"
	@echo "  make check-after-upload           -> Post-upload readiness: Whale lakes + OI Swing sync"
	@echo "  make verify-lake                  -> Full lake verification (all integration tests)"
	@echo ""
	@echo "Examples:"
	@echo "  make feed FILE=dark_pool_feed/dp-eod-report-2026-03-14.csv"
	@echo "  make scan TICKER=NOW"
	@echo "  make scan TICKER=NVDA MIN_DOM=10"
	@echo "  make build"

DOM_FLAG = $(if $(MIN_DOM),--min_dom $(MIN_DOM),)

# ── WHALE (main) ──────────────────────────────────────────────────────────────

feed:
	@if [ -z "$(FILE)" ]; then echo "❌ ERROR: make feed FILE=filename.csv"; exit 1; fi
	$(PYTHON) $(WHALE_SCRIPT) --update_file $(FILE)

scan:
	@if [ -z "$(TICKER)" ]; then echo "❌ ERROR: make scan TICKER=AAPL"; exit 1; fi
	$(PYTHON) $(WHALE_SCRIPT) $(TICKER) $(DOM_FLAG)

build:
	$(PYTHON) $(BULK_SCRIPT)

buildall:
	$(PYTHON) $(BULK_SCRIPT) --all

buildbeta:
	$(PYTHON) $(BULK_SCRIPT) --beta

# ── WHALE BETA ────────────────────────────────────────────────────────────────

beta_feed:
	@if [ -z "$(FILE)" ]; then echo "❌ ERROR: make beta_feed FILE=filename.csv"; exit 1; fi
	$(PYTHON) $(WHALE_BETA) --update_file $(FILE)

beta_scan:
	@if [ -z "$(TICKER)" ]; then echo "❌ ERROR: make beta_scan TICKER=AAPL"; exit 1; fi
	$(PYTHON) $(WHALE_BETA) $(TICKER) $(DOM_FLAG)

# ── WHALE LEGACY ──────────────────────────────────────────────────────────────

legacy_feed:
	@if [ -z "$(FILE)" ]; then echo "❌ ERROR: make legacy_feed FILE=filename.csv"; exit 1; fi
	$(PYTHON) $(WHALE_LEGACY) --update_file $(FILE)

legacy_scan:
	@if [ -z "$(TICKER)" ]; then echo "❌ ERROR: make legacy_scan TICKER=AAPL"; exit 1; fi
	$(PYTHON) $(WHALE_LEGACY) $(TICKER) $(DOM_FLAG)


# ── TESTS ─────────────────────────────────────────────────────────────────────

test:
	$(PYTHON) -m pytest tests/ -v

test-main:
	$(PYTHON) -m pytest tests/main/ -v

test-legacy:
	$(PYTHON) -m pytest tests/legacy/ -v

test-integration:
	$(PYTHON) -m pytest tests/integration/ -m integration -v --tb=short

check-after-upload:
	@echo "🔍 Post-upload readiness check (Whale lakes + OI Swing feed)..."
	@echo "   Running all integration tests — completeness, calendar, data quality, swing sync"
	@echo ""
	$(PYTHON) -m pytest tests/integration/ -m integration -v --tb=short

verify-lake:
	@echo "🔬 Running Data Lake integrity checks..."
	$(PYTHON) lake_integrity.py

# ── TOOLS ─────────────────────────────────────────────────────────────────────

clean:
	$(PYTHON) $(CLEANUP_SCRIPT)

lint:
	uv run ruff check .

format:
	uv run ruff format .
	uv run ruff check --fix .

format-check:
	uv run ruff format --check .
	uv run ruff check .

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
	DJANGO_SETTINGS_MODULE=flowradar.settings.development \
	uv run python -m uvicorn flowradar.asgi:application --reload --port 8000 --timeout-keep-alive 600

logs-django:
	tail -f /tmp/whalepool_backend.log

# ── DJANGO (migration target) ──────────────────────────────────────────────────

.PHONY: django django-check django-migrate django-migrations django-admin-superuser migrate-data

django:
	$(PYTHON) manage.py runserver 8000

django-check:
	$(PYTHON) manage.py check

django-migrate:
	$(PYTHON) manage.py makemigrations
	$(PYTHON) manage.py migrate

django-migrations:
	$(PYTHON) manage.py makemigrations

migrate:
	$(PYTHON) manage.py migrate

django-admin-superuser:
	$(PYTHON) manage.py createsuperuser

migrate-data:
	@echo "🗄️  Migrating SQLite → PostgreSQL (dry-run)..."
	$(PYTHON) scripts/migrate_sqlite_to_pg.py
	@echo ""
	@echo "   Run: make migrate-data-apply  to apply"

migrate-data-apply:
	$(PYTHON) scripts/migrate_sqlite_to_pg.py --apply



install:
	uv sync

install-dev:
	uv sync --dev

frontend:
	cd frontend && npm run dev

dev:
	@echo "▶ Start stack (background, no new windows):"
	@echo "   make start"
	@echo ""
	@echo "▶ Stop:"
	@echo "   make stop"
	@echo ""
	@echo "▶ Logs:"
	@echo "   make logs-backend"
	@echo "   make logs-frontend"
