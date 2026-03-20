"""
main.py — FastAPI application entry point for FlowRadar backend.

Serves:
  - REST API for analysis, lake management and history
  - Static files for generated charts (charts_whale/ and charts_whale_legacy/)
  - SSE streams for real-time terminal output

Run with:
    cd /Users/lukasz/flowradar
    uvicorn backend.main:app --reload --port 8000
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

# Load .env from backend/ directory
_ENV_PATH = os.path.join(os.path.dirname(__file__), ".env")
load_dotenv(_ENV_PATH)

# Ensure repo root is in sys.path for whale_pool_feed imports.
# With `pip install -e .` this is handled automatically — kept as fallback
# for environments where the package is not installed.
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.db.database import init_db
from backend.routers import (
    ai_analysis,
    analysis,
    analysis_beta,
    history,
    lake,
    lake_beta,
    market_quotes,
    oi_swing,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite database on startup."""
    init_db()
    yield


app = FastAPI(
    title="FlowRadar API",
    description="Backend for institutional dark pool flow analysis.",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — Vue dev server
CORS_ORIGIN = os.getenv("CORS_ORIGIN", "http://localhost:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[CORS_ORIGIN, "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount generated chart directories as static file servers
_charts_main = os.path.join(_REPO_ROOT, "charts_whale")
_charts_legacy = os.path.join(_REPO_ROOT, "charts_whale_legacy")
_charts_beta = os.path.join(_REPO_ROOT, "charts_whale_beta")
os.makedirs(_charts_main, exist_ok=True)
os.makedirs(_charts_legacy, exist_ok=True)
os.makedirs(_charts_beta, exist_ok=True)

app.mount("/api/charts/main", StaticFiles(directory=_charts_main), name="charts_main")
app.mount("/api/charts/legacy", StaticFiles(directory=_charts_legacy), name="charts_legacy")
app.mount("/api/charts/beta", StaticFiles(directory=_charts_beta), name="charts_beta")

# Include routers
app.include_router(analysis.router)
app.include_router(lake.router)
app.include_router(history.router)
app.include_router(analysis_beta.router)
app.include_router(lake_beta.router)
app.include_router(market_quotes.router)
app.include_router(ai_analysis.router)
app.include_router(oi_swing.router)


@app.get("/api/health")
def health() -> dict:
    """Health check endpoint."""
    return {"status": "ok", "service": "flowradar-whale-pool-api"}
