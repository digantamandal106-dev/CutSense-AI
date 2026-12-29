"""CutSense AI FastAPI application entry point."""

import logging
import platform
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.projects import router as projects_router
from app.models.database import init_db
from app.services.recovery_service import recover_projects_from_disk

logger = logging.getLogger(__name__)

ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Ensure local SQLite storage exists and recover missing rows from disk backups."""
    init_db()
    recovery = recover_projects_from_disk()
    logger.info(
        "Disk recovery check complete: projects=%d vad=%d analysis=%d timeline=%d skipped=%d",
        recovery["projects_restored"],
        recovery["vad_restored"],
        recovery["analysis_restored"],
        recovery["timeline_restored"],
        recovery["skipped"],
    )
    yield


app = FastAPI(title="CutSense AI API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(projects_router)


@app.get("/api/health")
def health_check() -> dict[str, str | bool]:
    """Return basic service health, Python runtime, and FFmpeg availability."""
    ffmpeg_available = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
    return {
        "status": "ok",
        "app": "CutSense AI",
        "python_version": platform.python_version(),
        "ffmpeg_available": ffmpeg_available,
    }
