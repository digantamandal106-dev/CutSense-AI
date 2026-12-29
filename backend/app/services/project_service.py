"""Orchestration service for creating, extracting, storing, and fetching projects."""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import UploadFile

from app.engines.audio_extractor import extract_audio, probe_video
from app.models.database import delete_project, get_project, insert_project, list_projects
from app.utils.paths import (
    DB_PATH,
    EXPORTS_DIR,
    PROJECTS_DIR,
    derive_project_name,
    ensure_projects_dir,
    generate_project_id,
    get_export_dir,
    get_project_dir,
    is_audio_file_ready,
    sanitize_filename,
    save_upload_file_stream,
    to_internal_path,
    validate_project_id,
)


def to_public_project(record: dict[str, Any]) -> dict[str, Any]:
    """Strip internal OS filesystem paths before returning a project over the API."""
    return {
        "id": record["id"],
        "name": record["name"],
        "source_filename": record["source_filename"],
        "audio_ready": is_audio_file_ready(record.get("audio_path")),
        "status": record["status"],
        "metadata": record["metadata"],
        "created_at": record["created_at"],
    }


def _write_project_json(project_dir: Path, record: dict[str, Any]) -> None:
    manifest_path = project_dir / "project.json"
    manifest_path.write_text(
        json.dumps(record, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _finalize_project_from_saved_video(
    *,
    project_id: str,
    project_dir: Path,
    saved_video_path: Path,
    safe_filename: str,
    db_path: Path,
) -> dict[str, Any]:
    metadata = probe_video(saved_video_path)

    wav_path = project_dir / "audio.wav"
    wav_info = extract_audio(saved_video_path, wav_path)
    metadata["wav_sample_rate"] = wav_info["wav_sample_rate"]
    metadata["wav_channels"] = wav_info["wav_channels"]
    metadata["wav_sample_width_bytes"] = wav_info["wav_sample_width_bytes"]

    record = {
        "id": project_id,
        "name": derive_project_name(safe_filename),
        "source_filename": safe_filename,
        "source_path": to_internal_path(saved_video_path),
        "audio_path": to_internal_path(wav_path),
        "status": "ready",
        "metadata": metadata,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    _write_project_json(project_dir, record)
    insert_project(record, db_path=db_path)
    return to_public_project(record)


def create_project_from_local_file(
    source_video_path: Path,
    original_filename: str | None = None,
    *,
    projects_dir: Path = PROJECTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Copy a local video into projects/<id>/source/, probe, extract WAV, and persist.

    Never modifies or deletes the caller's original video file.
    """
    src = Path(source_video_path)
    safe_filename = sanitize_filename(original_filename or src.name)
    if not src.is_file():
        raise ValueError("Source video file does not exist.")

    ensure_projects_dir(projects_dir)
    project_id = generate_project_id()
    project_dir = get_project_dir(project_id, projects_dir=projects_dir)
    source_dir = project_dir / "source"
    saved_video_path = source_dir / safe_filename

    try:
        source_dir.mkdir(parents=True, exist_ok=False)
        shutil.copy2(src, saved_video_path)
        return _finalize_project_from_saved_video(
            project_id=project_id,
            project_dir=project_dir,
            saved_video_path=saved_video_path,
            safe_filename=safe_filename,
            db_path=db_path,
        )
    except Exception:
        if project_dir.exists():
            shutil.rmtree(project_dir, ignore_errors=True)
        raise


async def create_project_from_upload(
    upload_file: UploadFile,
    *,
    projects_dir: Path = PROJECTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Stream an uploaded video to disk, probe metadata, extract WAV, and persist."""
    safe_filename = sanitize_filename(upload_file.filename)

    ensure_projects_dir(projects_dir)
    project_id = generate_project_id()
    project_dir = get_project_dir(project_id, projects_dir=projects_dir)
    source_dir = project_dir / "source"
    saved_video_path = source_dir / safe_filename

    try:
        source_dir.mkdir(parents=True, exist_ok=False)
        await save_upload_file_stream(upload_file, saved_video_path)
        return _finalize_project_from_saved_video(
            project_id=project_id,
            project_dir=project_dir,
            saved_video_path=saved_video_path,
            safe_filename=safe_filename,
            db_path=db_path,
        )
    except Exception:
        if project_dir.exists():
            shutil.rmtree(project_dir, ignore_errors=True)
        raise


def get_recent_projects(*, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Return recent projects ordered newest first with internal paths stripped."""
    return [to_public_project(row) for row in list_projects(db_path=db_path)]


def get_project_by_id(project_id: str, *, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Return one safe public project payload by ID, or None if invalid/missing."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError:
        return None
    record = get_project(safe_id, db_path=db_path)
    return to_public_project(record) if record is not None else None


def delete_project_by_id(
    project_id: str,
    *,
    projects_dir: Path = PROJECTS_DIR,
    exports_dir: Path = EXPORTS_DIR,
    db_path: Path = DB_PATH,
) -> bool:
    """Delete a project's SQLite rows (cascading) and strictly scoped disk directories."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError:
        return False

    if get_project(safe_id, db_path=db_path) is None:
        return False

    projects_base = projects_dir.resolve()
    exports_base = exports_dir.resolve()
    project_dir = get_project_dir(safe_id, projects_dir=projects_base)
    export_dir = get_export_dir(safe_id, exports_dir=exports_base)

    # Extra defense-in-depth boundary check before any recursive delete.
    if not project_dir.is_relative_to(projects_base) or project_dir == projects_base:
        raise ValueError("Resolved project directory escapes the projects root.")
    if not export_dir.is_relative_to(exports_base) or export_dir == exports_base:
        raise ValueError("Resolved export directory escapes the exports root.")

    # Delete SQLite row first so startup recovery will not resurrect this project.
    if not delete_project(safe_id, db_path=db_path):
        return False

    if project_dir.is_dir():
        shutil.rmtree(project_dir, ignore_errors=False)
    if export_dir.is_dir():
        shutil.rmtree(export_dir, ignore_errors=False)

    return True
