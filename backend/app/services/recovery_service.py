"""Safe startup recovery from on-disk project JSON manifests into SQLite."""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.models.database import (
    get_analysis_result,
    get_project,
    get_timeline_state,
    get_vad_result,
    init_db,
    insert_project,
    update_project_status,
    upsert_analysis_result,
    upsert_timeline_state,
    upsert_vad_result,
)
from app.utils.paths import (
    DB_PATH,
    PROJECTS_DIR,
    resolve_project_media_path,
    validate_project_id,
)

logger = logging.getLogger(__name__)

_STATUS_RANK = {
    "ready": 1,
    "vad_completed": 2,
    "analyzed": 3,
}

_REQUIRED_PROJECT_KEYS = (
    "id",
    "name",
    "source_filename",
    "source_path",
    "audio_path",
    "status",
    "metadata",
    "created_at",
)

_REQUIRED_ANALYSIS_KEYS = (
    "model_size",
    "language_requested",
    "device_used",
    "compute_type_used",
    "summary",
    "segments",
)


def _status_rank(status: str | None) -> int:
    return _STATUS_RANK.get(status or "", 0)


def _highest_status(*statuses: str | None) -> str:
    best = "ready"
    best_rank = _status_rank(best)
    for status in statuses:
        rank = _status_rank(status)
        if rank > best_rank and status is not None:
            best = status
            best_rank = rank
    return best


def _fallback_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json_dict(path: Path, project_id: str, label: str) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning(
            "Skipping unreadable %s for project %s (%s).",
            label,
            project_id,
            type(exc).__name__,
        )
        return None
    if not isinstance(data, dict):
        logger.warning(
            "Skipping invalid %s for project %s (expected JSON object).",
            label,
            project_id,
        )
        return None
    return data


def _validate_project_manifest(
    folder_id: str,
    data: dict[str, Any],
    projects_dir: Path,
) -> dict[str, Any] | None:
    for key in _REQUIRED_PROJECT_KEYS:
        if key not in data:
            logger.warning(
                "Skipping project %s: project.json missing required key '%s'.",
                folder_id,
                key,
            )
            return None

    if data["id"] != folder_id:
        logger.warning(
            "Skipping project %s: project.json id does not match folder name.",
            folder_id,
        )
        return None

    if not isinstance(data["name"], str) or not data["name"].strip():
        logger.warning("Skipping project %s: invalid project name.", folder_id)
        return None
    if not isinstance(data["source_filename"], str) or not data["source_filename"].strip():
        logger.warning("Skipping project %s: invalid source_filename.", folder_id)
        return None
    if not isinstance(data["metadata"], dict):
        logger.warning("Skipping project %s: metadata must be a JSON object.", folder_id)
        return None
    if not isinstance(data["created_at"], str) or not data["created_at"].strip():
        logger.warning("Skipping project %s: invalid created_at timestamp.", folder_id)
        return None

    source_raw = data["source_path"]
    audio_raw = data["audio_path"]
    if not isinstance(source_raw, str) or not isinstance(audio_raw, str):
        logger.warning("Skipping project %s: media paths must be strings.", folder_id)
        return None

    if resolve_project_media_path(source_raw, projects_dir=projects_dir) is None:
        logger.warning(
            "Skipping project %s: source media is missing or escapes projects directory.",
            folder_id,
        )
        return None
    if resolve_project_media_path(audio_raw, projects_dir=projects_dir) is None:
        logger.warning(
            "Skipping project %s: extracted audio is missing or escapes projects directory.",
            folder_id,
        )
        return None

    raw_status = data["status"] if isinstance(data["status"], str) else "ready"
    safe_status = raw_status if raw_status in _STATUS_RANK else "ready"
    return {
        "id": folder_id,
        "name": data["name"],
        "source_filename": data["source_filename"],
        "source_path": source_raw,
        "audio_path": audio_raw,
        "status": safe_status,
        "metadata": data["metadata"],
        "created_at": data["created_at"],
    }


def _recover_vad(
    project_id: str,
    project_dir: Path,
    db_path: Path,
) -> tuple[bool, str | None]:
    if get_vad_result(project_id, db_path=db_path) is not None:
        return False, None

    vad_path = project_dir / "vad_segments.json"
    if not vad_path.is_file():
        return False, None

    data = _read_json_dict(vad_path, project_id, "vad_segments.json")
    if data is None:
        return False, None

    if data.get("project_id", project_id) != project_id:
        logger.warning("Skipping vad_segments.json for project %s: mismatched project_id.", project_id)
        return False, None
    if not isinstance(data.get("summary"), dict) or not isinstance(data.get("segments"), list):
        logger.warning("Skipping vad_segments.json for project %s: invalid schema.", project_id)
        return False, None

    vad_status = data.get("status")
    if not isinstance(vad_status, str) or vad_status not in _STATUS_RANK:
        vad_status = "vad_completed"
    updated_at = data.get("updated_at")
    if not isinstance(updated_at, str) or not updated_at.strip():
        updated_at = _fallback_timestamp()

    upsert_vad_result(
        project_id=project_id,
        status=vad_status,
        summary=data["summary"],
        segments=data["segments"],
        updated_at=updated_at,
        db_path=db_path,
    )
    return True, vad_status


def _recover_analysis(
    project_id: str,
    project_dir: Path,
    db_path: Path,
) -> tuple[bool, str | None]:
    if get_analysis_result(project_id, db_path=db_path) is not None:
        return False, None

    analysis_path = project_dir / "analysis.json"
    if not analysis_path.is_file():
        return False, None

    data = _read_json_dict(analysis_path, project_id, "analysis.json")
    if data is None:
        return False, None

    if data.get("project_id", project_id) != project_id:
        logger.warning("Skipping analysis.json for project %s: mismatched project_id.", project_id)
        return False, None
    if any(key not in data for key in _REQUIRED_ANALYSIS_KEYS):
        logger.warning("Skipping analysis.json for project %s: missing required fields.", project_id)
        return False, None
    if not isinstance(data.get("summary"), dict) or not isinstance(data.get("segments"), list):
        logger.warning("Skipping analysis.json for project %s: invalid schema.", project_id)
        return False, None

    analysis_status = data.get("status")
    if not isinstance(analysis_status, str) or analysis_status not in _STATUS_RANK:
        analysis_status = "analyzed"
    updated_at = data.get("updated_at")
    if not isinstance(updated_at, str) or not updated_at.strip():
        updated_at = _fallback_timestamp()

    payload = {
        "project_id": project_id,
        "status": analysis_status,
        "model_size": str(data["model_size"]),
        "language_requested": str(data["language_requested"]),
        "detected_language": data.get("detected_language"),
        "language_probability": data.get("language_probability"),
        "device_used": str(data["device_used"]),
        "compute_type_used": str(data["compute_type_used"]),
        "fallback_used": bool(data.get("fallback_used", False)),
        "fallback_reason": data.get("fallback_reason"),
        "summary": data["summary"],
        "segments": data["segments"],
    }
    upsert_analysis_result(payload=payload, updated_at=updated_at, db_path=db_path)
    return True, analysis_status


def _recover_timeline(
    project_id: str,
    project_dir: Path,
    db_path: Path,
) -> bool:
    if get_timeline_state(project_id, db_path=db_path) is not None:
        return False

    timeline_path = project_dir / "timeline_decisions.json"
    if not timeline_path.is_file():
        return False

    data = _read_json_dict(timeline_path, project_id, "timeline_decisions.json")
    if data is None:
        return False

    if data.get("project_id", project_id) != project_id:
        logger.warning(
            "Skipping timeline_decisions.json for project %s: mismatched project_id.",
            project_id,
        )
        return False
    if not isinstance(data.get("summary"), dict) or not isinstance(data.get("segments"), list):
        logger.warning(
            "Skipping timeline_decisions.json for project %s: invalid schema.",
            project_id,
        )
        return False
    try:
        fps = float(data["fps"])
        total_duration = float(data["total_duration"])
    except (KeyError, TypeError, ValueError):
        logger.warning(
            "Skipping timeline_decisions.json for project %s: invalid fps/duration.",
            project_id,
        )
        return False

    updated_at = data.get("updated_at")
    if not isinstance(updated_at, str) or not updated_at.strip():
        updated_at = _fallback_timestamp()

    payload = {
        "project_id": project_id,
        "fps": fps,
        "total_duration": total_duration,
        "has_manual_edits": bool(data.get("has_manual_edits", True)),
        "summary": data["summary"],
        "segments": data["segments"],
    }
    upsert_timeline_state(payload=payload, updated_at=updated_at, db_path=db_path)
    return True


def recover_projects_from_disk(
    projects_dir: Path = PROJECTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Restore missing SQLite rows from valid project JSON backups without overwriting newer rows."""
    init_db(db_path)
    summary = {
        "projects_restored": 0,
        "vad_restored": 0,
        "analysis_restored": 0,
        "timeline_restored": 0,
        "skipped": 0,
    }

    if not projects_dir.is_dir():
        return summary

    for child in sorted(projects_dir.iterdir(), key=lambda p: p.name):
        if not child.is_dir():
            continue
        try:
            project_id = validate_project_id(child.name)
        except ValueError:
            continue

        try:
            manifest_path = child / "project.json"
            if not manifest_path.is_file():
                logger.warning("Skipping project %s: project.json is missing.", project_id)
                summary["skipped"] += 1
                continue

            manifest_data = _read_json_dict(manifest_path, project_id, "project.json")
            if manifest_data is None:
                summary["skipped"] += 1
                continue

            manifest = _validate_project_manifest(project_id, manifest_data, projects_dir)
            if manifest is None:
                summary["skipped"] += 1
                continue

            existing_project = get_project(project_id, db_path=db_path)
            if existing_project is None:
                insert_project({**manifest, "status": "ready"}, db_path=db_path)
                summary["projects_restored"] += 1
                highest_status = "ready"
            else:
                highest_status = existing_project["status"]

            vad_ok, vad_status = _recover_vad(project_id, child, db_path)
            if vad_ok:
                summary["vad_restored"] += 1
                highest_status = _highest_status(highest_status, vad_status)

            analysis_ok, analysis_status = _recover_analysis(project_id, child, db_path)
            if analysis_ok:
                summary["analysis_restored"] += 1
                highest_status = _highest_status(highest_status, analysis_status)

            if _recover_timeline(project_id, child, db_path):
                summary["timeline_restored"] += 1

            # Ensure SQLite projects.status never downgrades when restoring earlier artifacts.
            current_row = get_project(project_id, db_path=db_path)
            if current_row is not None and _status_rank(current_row["status"]) < _status_rank(highest_status):
                update_project_status(project_id, highest_status, db_path=db_path)
        except Exception as exc:
            logger.warning(
                "Skipping project %s due to unexpected recovery error (%s).",
                project_id,
                type(exc).__name__,
            )
            summary["skipped"] += 1

    return summary
