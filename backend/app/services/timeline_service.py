"""Service layer for frame-accurate timeline loading, saving, and resetting."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.engines.timeline_engine import (
    initialize_timeline,
    normalize_and_validate_timeline,
    resolve_fps,
)
from app.models.database import (
    delete_timeline_state,
    get_analysis_result,
    get_project,
    get_timeline_state,
    get_vad_result,
    upsert_timeline_state,
)
from app.services.vad_service import ProjectNotFoundError
from app.utils.paths import DB_PATH, PROJECTS_DIR, get_project_dir, validate_project_id

TIMELINE_FILENAME = "timeline_decisions.json"


def _load_project_or_raise(project_id: str, db_path: Path) -> tuple[str, dict[str, Any]]:
    try:
        safe_id = validate_project_id(project_id)
    except ValueError as exc:
        raise ProjectNotFoundError("Project not found.") from exc
    record = get_project(safe_id, db_path=db_path)
    if record is None:
        raise ProjectNotFoundError("Project not found.")
    return safe_id, record


def _load_ai_source(
    project_id: str,
    record: dict[str, Any],
    db_path: Path,
) -> tuple[float, float, list[dict[str, Any]]]:
    analysis = get_analysis_result(project_id, db_path=db_path)
    vad = get_vad_result(project_id, db_path=db_path)
    source = analysis if analysis is not None else vad
    if source is None:
        raise ProjectNotFoundError("No VAD or analysis results exist for this project yet.")

    meta = record.get("metadata") or {}
    fps = resolve_fps(meta.get("fps"))
    summary = source.get("summary") or {}
    total_duration = float(summary.get("total_duration") or meta.get("duration_seconds") or 0.0)
    return fps, total_duration, source["segments"]


def get_timeline_for_project(
    project_id: str,
    *,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Return saved manual timeline state, or initialize from saved analysis/VAD."""
    safe_id, record = _load_project_or_raise(project_id, db_path)
    saved = get_timeline_state(safe_id, db_path=db_path)
    if saved is not None:
        return saved

    fps, total_duration, source_segments = _load_ai_source(safe_id, record, db_path)
    segments, summary = initialize_timeline(source_segments, fps=fps, total_duration=total_duration)
    return {
        "project_id": safe_id,
        "fps": fps,
        "total_duration": summary["total_duration"],
        "has_manual_edits": False,
        "updated_at": None,
        "summary": summary,
        "segments": segments,
    }


def save_timeline_for_project(
    project_id: str,
    raw_segments: list[dict[str, Any]],
    *,
    projects_dir: Path = PROJECTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Validate, normalize, and save manual timeline edits to SQLite and JSON."""
    safe_id, record = _load_project_or_raise(project_id, db_path)
    fps, total_duration, _ = _load_ai_source(safe_id, record, db_path)

    segments, summary = normalize_and_validate_timeline(
        raw_segments,
        fps=fps,
        total_duration=total_duration,
    )
    updated_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "project_id": safe_id,
        "fps": fps,
        "total_duration": summary["total_duration"],
        "has_manual_edits": any(s["user_modified"] for s in segments) or True,
        "updated_at": updated_at,
        "summary": summary,
        "segments": segments,
    }

    project_dir = get_project_dir(safe_id, projects_dir=projects_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    decisions_path = project_dir / TIMELINE_FILENAME
    decisions_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    upsert_timeline_state(payload=payload, updated_at=updated_at, db_path=db_path)
    return payload


def reset_timeline_for_project(
    project_id: str,
    *,
    projects_dir: Path = PROJECTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Remove manual timeline overrides and restore original AI suggestions."""
    safe_id, record = _load_project_or_raise(project_id, db_path)
    fps, total_duration, source_segments = _load_ai_source(safe_id, record, db_path)

    delete_timeline_state(safe_id, db_path=db_path)
    project_dir = get_project_dir(safe_id, projects_dir=projects_dir)
    decisions_path = project_dir / TIMELINE_FILENAME
    if decisions_path.is_file():
        decisions_path.unlink()

    segments, summary = initialize_timeline(source_segments, fps=fps, total_duration=total_duration)
    return {
        "project_id": safe_id,
        "fps": fps,
        "total_duration": summary["total_duration"],
        "has_manual_edits": False,
        "updated_at": None,
        "summary": summary,
        "segments": segments,
    }
