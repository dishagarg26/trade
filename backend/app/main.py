"""EdgeLedger FastAPI Application Entrypoint."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import models  # noqa: F401
from app.api.v1 import (
    accounts,
    ai,
    auth,
    backtesting,
    brokers,
    calendar_journal,
    dashboard,
    goals,
    imports,
    jobs,
    live_market,
    mt5_market,
    notebook,
    progress,
    psychology,
    replay,
    reports,
    routines,
    sharing,
    strategies,
    subscriptions,
    tags,
    trade_targets,
    trades,
    users,
    ws,
)
from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import Base, engine
from app.core.deps import check_rate_limit

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_upload_dir()
    # Production PostgreSQL schema changes MUST be managed via Alembic migrations.
    # Automatic create_all() is restricted to SQLite local dev/test or explicit opt-in.
    if settings.is_sqlite or (settings.ENVIRONMENT != "production" and settings.AUTO_CREATE_SCHEMA):
        Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="EdgeLedger API",
    version="1.0.0",
    description="Production-grade AI-powered trading journal, quantitative analytics, replay & backtesting API.",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_and_rate_limit(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        check_rate_limit(request)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.exception_handler(Exception)
async def global_exception_handler(_request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "error_type": type(exc).__name__},
    )


API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(users.router, prefix=API_PREFIX)
app.include_router(accounts.router, prefix=API_PREFIX)
app.include_router(trades.router, prefix=API_PREFIX)
app.include_router(dashboard.router, prefix=API_PREFIX)
app.include_router(calendar_journal.router, prefix=API_PREFIX)
app.include_router(notebook.router, prefix=API_PREFIX)
app.include_router(reports.router, prefix=API_PREFIX)
app.include_router(strategies.router, prefix=API_PREFIX)
app.include_router(tags.router, prefix=API_PREFIX)
app.include_router(imports.router, prefix=API_PREFIX)
app.include_router(brokers.router, prefix=API_PREFIX)
app.include_router(replay.router, prefix=API_PREFIX)
app.include_router(backtesting.router, prefix=API_PREFIX)
app.include_router(ai.router, prefix=API_PREFIX)
app.include_router(psychology.router, prefix=API_PREFIX)
app.include_router(goals.router, prefix=API_PREFIX)
app.include_router(subscriptions.router, prefix=API_PREFIX)
app.include_router(jobs.router, prefix=API_PREFIX)
app.include_router(sharing.router, prefix=API_PREFIX)
app.include_router(live_market.router, prefix=API_PREFIX)
app.include_router(mt5_market.router, prefix=API_PREFIX)
app.include_router(progress.router, prefix=API_PREFIX)
app.include_router(routines.router, prefix=API_PREFIX)
app.include_router(trade_targets.router, prefix=API_PREFIX)
app.include_router(live_market.ws_router)
app.include_router(ws.router)


@app.get("/health", tags=["System"])
def health():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "database": "sqlite" if settings.is_sqlite else "postgresql",
        "cache": cache.mode,
        "cache_prefix": cache.key_prefix,
        "llm_configured": settings.LLM_PROVIDER.lower() not in ("none", "", "disabled") and bool(settings.LLM_API_KEY),
    }
