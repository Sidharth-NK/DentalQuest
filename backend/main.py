"""
backend/main.py
FastAPI application entry-point for DentalQuest.

Start with:
    uvicorn backend.main:app --reload
"""
from __future__ import annotations

import logging
import traceback
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.core.config import CORS_ORIGINS


# ---------------------------- Logging --------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)-30s  %(levelname)-8s  %(message)s",
)
logger = logging.getLogger("dentalquest")



# -------- Lifespan — warm up AI models before the first request --------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: initialise ModelManager (loads FAISS + MedGemma).
    Shutdown: nothing special for now.
    """
    logger.info("DentalQuest startup — warming AI pipeline …")
    try:
        from backend.services.ai_service import ModelManager
        ModelManager().initialize()
        logger.info("AI pipeline ready.")
    except Exception:
        # Log but don't crash — the app can still serve /health and
        # return graceful errors on AI endpoints.
        logger.exception("AI pipeline failed to initialise.")
    yield
    logger.info("DentalQuest shutting down.")


# ------------------------ App -----------------------------------------
app = FastAPI(
    title="DentalQuest API",
    description="Adaptive dental learning companion — backend API.",
    version="0.1.0",
    lifespan=lifespan,
)

# ------------- CORS (allow Next.js dev server) -------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----------- Global error handler — never leak raw tracebacks -------------
@app.middleware("http")
async def catch_unhandled_exceptions(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception:
        logger.error(
            "Unhandled exception on %s %s:\n%s",
            request.method,
            request.url.path,
            traceback.format_exc(),
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "An internal server error occurred.",
                "path": request.url.path,
            },
        )


# -------------- Health check (no auth required) ---------------------------
@app.get("/health", tags=["infra"])
async def health_check():
    return {"status": "ok"}


# ----------------------------- Routers ------------------------------------
from backend.routers.chapters import router as chapters_router  # noqa: E402
from backend.routers.quiz import router as quiz_router  # noqa: E402
from backend.routers.user import router as user_router  # noqa: E402

app.include_router(chapters_router)
app.include_router(quiz_router)
app.include_router(user_router)
