"""Service layer orchestrating Phase 3 VAD + Phase 4 Faster-Whisper + Decision Engine."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.engines.decision_engine import apply_decision_engine
from app.engines.transcription_engine import (
    WHISPER_MODELS_DIR,
    TranscriptionError,
    transcribe_audio,
)
from app.models.database import get_analysis_result, get_project, upsert_analysis_result
from app.services.vad_service import (
    ProjectNotFoundError,
    _update_project_json_status,
    get_vad_for_project,
    run_vad_for_project,
)
from app.utils.paths import (
    DB_PATH,
    PROJECTS_DIR,
    get_project_dir,
    resolve_internal_path,
    validate_project_id,
)

ANALYZED_STATUS = "analyzed"


def run_analysis_for_project(
    project_id: str,
    *,
    model_size: str = "small",
    language: str = "auto",
    device_preference: str = "auto",
    projects_dir: Path = PROJECTS_DIR,
    db_path: Path = DB_PATH,
    download_root: Path = WHISPER_MODELS_DIR,
) -> dict[str, Any]:
    """Ensure VAD has run, transcribe audio with Faster-Whisper, and persist decisions."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError as exc:
        raise ProjectNotFoundError("Project not found.") from exc

    record = get_project(safe_id, db_path=db_path)
    if record is None:
        raise ProjectNotFoundError("Project not found.")

    audio_path_str = record.get("audio_path")
    if not audio_path_str:
        raise TranscriptionError("This project does not have an extracted audio WAV file.")

    wav_path = resolve_internal_path(audio_path_str)
    if not wav_path.is_file() or wav_path.stat().st_size == 0:
        raise TranscriptionError("Extracted audio WAV file is missing or empty.")

    vad_data = get_vad_for_project(safe_id, db_path=db_path)
    if vad_data is None:
        vad_data = run_vad_for_project(
            safe_id,
            projects_dir=projects_dir,
            db_path=db_path,
        )

    tx_result = transcribe_audio(
        wav_path,
        model_size=model_size,
        language=language,
        device_preference=device_preference,
        download_root=download_root,
    )

    analyzed_segments, summary = apply_decision_engine(
        vad_data["segments"],
        tx_result["segments"],
    )
    updated_at = datetime.now(timezone.utc).isoformat()

    payload = {
        "project_id": safe_id,
        "status": ANALYZED_STATUS,
        "model_size": tx_result["model_size"],
        "language_requested": language,
        "detected_language": tx_result["detected_language"],
        "language_probability": tx_result["language_probability"],
        "device_used": tx_result["device_used"],
        "compute_type_used": tx_result["compute_type_used"],
        "fallback_used": tx_result["fallback_used"],
        "fallback_reason": tx_result["fallback_reason"],
        "summary": summary,
        "segments": analyzed_segments,
    }

    project_dir = get_project_dir(safe_id, projects_dir=projects_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    analysis_json_path = project_dir / "analysis.json"
    analysis_json_path.write_text(
        json.dumps(
            {**payload, "updated_at": updated_at},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    upsert_analysis_result(
        payload=payload,
        updated_at=updated_at,
        db_path=db_path,
    )
    _update_project_json_status(project_dir, ANALYZED_STATUS)
    return payload


def get_analysis_for_project(
    project_id: str,
    *,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Return saved analysis results for a project, or None if missing/not analyzed."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError:
        return None
    if get_project(safe_id, db_path=db_path) is None:
        return None
    return get_analysis_result(safe_id, db_path=db_path)
