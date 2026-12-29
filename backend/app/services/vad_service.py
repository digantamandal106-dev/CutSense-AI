"""Service layer orchestrating Silero VAD execution and persistence."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.engines.vad_engine import VadError, analyze_audio_vad
from app.models.database import get_project, get_vad_result, upsert_vad_result
from app.utils.paths import (
    DB_PATH,
    PROJECTS_DIR,
    get_project_dir,
    resolve_internal_path,
    validate_project_id,
)

VAD_COMPLETED_STATUS = "vad_completed"


class ProjectNotFoundError(LookupError):
    """Raised when a requested project ID does not exist."""


def _update_project_json_status(project_dir: Path, status: str) -> None:
    manifest_path = project_dir / "project.json"
    if not manifest_path.is_file():
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["status"] = status
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except (OSError, json.JSONDecodeError):
        # Keep SQLite authoritative if a backup manifest cannot be parsed.
        return


def run_vad_for_project(
    project_id: str,
    *,
    projects_dir: Path = PROJECTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Run Silero VAD on a project's extracted WAV and persist results safely."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError as exc:
        raise ProjectNotFoundError("Project not found.") from exc

    record = get_project(safe_id, db_path=db_path)
    if record is None:
        raise ProjectNotFoundError("Project not found.")

    audio_path_str = record.get("audio_path")
    if not audio_path_str:
        raise VadError("This project does not have an extracted audio WAV file.")

    wav_path = resolve_internal_path(audio_path_str)
    if not wav_path.is_file() or wav_path.stat().st_size == 0:
        raise VadError("Extracted audio WAV file is missing or empty.")

    segments, summary = analyze_audio_vad(wav_path)
    updated_at = datetime.now(timezone.utc).isoformat()

    payload = {
        "project_id": safe_id,
        "status": VAD_COMPLETED_STATUS,
        "summary": summary,
        "segments": segments,
    }

    project_dir = get_project_dir(safe_id, projects_dir=projects_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    vad_json_path = project_dir / "vad_segments.json"
    vad_json_path.write_text(
        json.dumps(
            {**payload, "updated_at": updated_at},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    upsert_vad_result(
        project_id=safe_id,
        status=VAD_COMPLETED_STATUS,
        summary=summary,
        segments=segments,
        updated_at=updated_at,
        db_path=db_path,
    )
    _update_project_json_status(project_dir, VAD_COMPLETED_STATUS)
    return payload


def get_vad_for_project(
    project_id: str,
    *,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Return saved VAD results for a project, or None if missing/not yet run."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError:
        return None
    if get_project(safe_id, db_path=db_path) is None:
        return None
    return get_vad_result(safe_id, db_path=db_path)
