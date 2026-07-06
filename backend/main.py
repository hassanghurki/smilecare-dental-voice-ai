"""
main.py — FastAPI application entry point for SmileCare Dental Voice AI.

Uses the modern `lifespan` context manager (replaces deprecated @app.on_event).
Registers all routers and the Twilio WebSocket media-stream endpoint.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import os

from config import settings
from routers import health
from routers.reminders import router as reminders_router
from utils.logger import get_logger
from ws.browser_handler import router as browser_ws_router

logger = get_logger(__name__)


# ── Lifespan (replaces deprecated @app.on_event) ──────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # ── Startup ───────────────────────────────────────────────────────────
    logger.info(
        "SmileCare Dental Voice AI starting",
        extra={"base_url": settings.base_url, "port": settings.app_port},
    )
    yield
    # ── Shutdown ──────────────────────────────────────────────────────────
    logger.info("SmileCare Dental Voice AI shutting down")


# ── App ───────────────────────────────────────────────────────────────────
app = FastAPI(
    title="SmileCare Dental — Voice AI Booking System",
    description=(
        "Inbound phone calls → Deepgram STT → LangChain Dental Agent "
        "→ ElevenLabs TTS. "
        "Handles appointment booking, patient lookup, SMS/email notifications, "
        "and emergency escalation."
    ),
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── CORS ──────────────────────────────────────────────────────────────────
# Tighten allow_origins in production to your frontend domain.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── HTTP Routers ───────────────────────────────────────────────────
app.include_router(health.router, tags=["Health"])
app.include_router(reminders_router, prefix="/reminders", tags=["Reminders"])

# ── WebSocket Router (Browser Audio Stream) ───────────────────────────────
app.include_router(browser_ws_router, prefix="/ws", tags=["BrowserWebSocket"])

# ── Frontend (Static Files) ───────────────────────────────────────────────
# Mount the frontend directory at the root
frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.exists(frontend_path):
    app.mount("/", StaticFiles(directory=frontend_path, html=True), name="frontend")
