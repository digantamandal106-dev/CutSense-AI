"""Service layer for exporting Premiere Pro FCP7 XML and safe JSON backups."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.engines.fcp7_xml_exporter import fps_to_fcp7_rate, generate_fcp7_xml
from app.engines.media_exporter import render_edited_mp4, render_edited_wav
from app.models.database import get_analysis_result, get_project
from app.services.project_service import to_public_project
from app.services.timeline_service import get_timeline_for_project
from app.services.vad_service import ProjectNotFoundError
from app.utils.paths import (
    DB_PATH,
    EXPORTS_DIR,
    PROJECTS_DIR,
    get_export_dir,
    resolve_project_media_path,
    validate_project_id,
)

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")


def _safe_project_stem(name: str) -> str:
    stem = _SAFE_STEM_RE.sub("_", name or "").strip("_-")[:80]
    return stem or "project"


def _load_project_internal(project_id: str, db_path: Path) -> tuple[str, dict[str, Any]]:
    try:
        safe_id = validate_project_id(project_id)
    except ValueError as exc:
        raise ProjectNotFoundError("Project not found.") from exc
    record = get_project(safe_id, db_path=db_path)
    if record is None:
        raise ProjectNotFoundError("Project not found.")
    return safe_id, record


def export_project_xml(
    project_id: str,
    *,
    projects_dir: Path = PROJECTS_DIR,
    exports_dir: Path = EXPORTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Generate a Premiere Pro FCP7 XML file inside exports/<project_id>/."""
    safe_id, record = _load_project_internal(project_id, db_path)
    timeline = get_timeline_for_project(safe_id, db_path=db_path)

    source_path = resolve_project_media_path(record.get("source_path"), projects_dir=projects_dir)
    if source_path is None:
        raise ValueError("Source video file is missing for this project.")

    metadata = record.get("metadata") or {}
    xml_text, stats = generate_fcp7_xml(
        sequence_name=f"{record['name']} - CutSense AI",
        source_file_path=source_path,
        source_filename=record["source_filename"],
        segments=timeline["segments"],
        fps=timeline["fps"],
        metadata=metadata,
    )

    export_dir = get_export_dir(safe_id, exports_dir=exports_dir)
    export_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{_safe_project_stem(record['name'])}_cutsense.xml"
    xml_path = export_dir / filename
    xml_path.write_text(xml_text, encoding="utf-8")

    return {
        "project_id": safe_id,
        "export_type": "fcp7_xml",
        "filename": filename,
        "download_url": f"/api/projects/{safe_id}/exports/{filename}",
        **stats,
    }


def export_project_json(
    project_id: str,
    *,
    exports_dir: Path = EXPORTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Export a safe JSON backup (project metadata, analysis, timeline; zero OS paths)."""
    safe_id, record = _load_project_internal(project_id, db_path)
    timeline = get_timeline_for_project(safe_id, db_path=db_path)
    analysis = get_analysis_result(safe_id, db_path=db_path)
    public_project = to_public_project(record)
    metadata = record.get("metadata") or {}

    fps = float(timeline["fps"])
    timebase, ntsc, fps_warning = fps_to_fcp7_rate(fps)
    warnings: list[str] = [fps_warning] if fps_warning else []
    is_vfr = bool(metadata.get("is_vfr", False))
    if is_vfr:
        warnings.append("Source video is Variable Frame Rate (VFR).")

    segments = timeline["segments"]
    kept_or_review = [s for s in segments if s["decision"] in {"KEEP", "REVIEW"}]
    deleted_count = sum(1 for s in segments if s["decision"] == "DELETE")
    review_count = sum(1 for s in segments if s["decision"] == "REVIEW")
    seq_frames = sum(max(0, int(s["end_frame"]) - int(s["start_frame"])) for s in kept_or_review)
    effective_fps = (timebase * 1000.0 / 1001.0) if ntsc else float(timebase)

    backup_payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "project": public_project,
        "analysis": {
            "model_size": analysis["model_size"],
            "language_requested": analysis["language_requested"],
            "detected_language": analysis["detected_language"],
            "language_probability": analysis["language_probability"],
            "device_used": analysis["device_used"],
            "compute_type_used": analysis["compute_type_used"],
            "fallback_used": analysis["fallback_used"],
            "fallback_reason": analysis["fallback_reason"],
            "summary": analysis["summary"],
        }
        if analysis is not None
        else None,
        "timeline": timeline,
    }

    export_dir = get_export_dir(safe_id, exports_dir=exports_dir)
    export_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{_safe_project_stem(record['name'])}_analysis_backup.json"
    out_path = export_dir / filename
    out_path.write_text(
        json.dumps(backup_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    return {
        "project_id": safe_id,
        "export_type": "analysis_json",
        "filename": filename,
        "clip_count": len(kept_or_review),
        "deleted_segment_count": deleted_count,
        "review_marker_count": review_count,
        "fps": fps,
        "timebase": timebase,
        "ntsc": ntsc,
        "sequence_duration_frames": seq_frames,
        "sequence_duration_seconds": round(seq_frames / effective_fps, 3),
        "is_vfr": is_vfr,
        "warnings": warnings,
        "download_url": f"/api/projects/{safe_id}/exports/{filename}",
    }


def export_project_mp4(
    project_id: str,
    *,
    projects_dir: Path = PROJECTS_DIR,
    exports_dir: Path = EXPORTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Render an edited MP4 file inside exports/<project_id>/ using FFmpeg."""
    safe_id, record = _load_project_internal(project_id, db_path)
    timeline = get_timeline_for_project(safe_id, db_path=db_path)

    source_path = resolve_project_media_path(record.get("source_path"), projects_dir=projects_dir)
    if source_path is None:
        raise ValueError("Source video file is missing for this project.")

    export_dir = get_export_dir(safe_id, exports_dir=exports_dir)
    export_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{_safe_project_stem(record['name'])}_edited.mp4"
    output_path = export_dir / filename

    stats = render_edited_mp4(
        source_path=source_path,
        output_path=output_path,
        segments=timeline["segments"],
        fps=timeline["fps"],
        metadata=record.get("metadata") or {},
    )
    return {
        "project_id": safe_id,
        "export_type": "mp4",
        "filename": filename,
        "download_url": f"/api/projects/{safe_id}/exports/{filename}",
        **stats,
    }


def export_project_wav(
    project_id: str,
    *,
    projects_dir: Path = PROJECTS_DIR,
    exports_dir: Path = EXPORTS_DIR,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Render an edited 48 kHz PCM WAV file inside exports/<project_id>/ using FFmpeg."""
    safe_id, record = _load_project_internal(project_id, db_path)
    timeline = get_timeline_for_project(safe_id, db_path=db_path)

    source_path = resolve_project_media_path(record.get("source_path"), projects_dir=projects_dir)
    if source_path is None:
        raise ValueError("Source video file is missing for this project.")

    export_dir = get_export_dir(safe_id, exports_dir=exports_dir)
    export_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{_safe_project_stem(record['name'])}_edited.wav"
    output_path = export_dir / filename

    stats = render_edited_wav(
        source_path=source_path,
        output_path=output_path,
        segments=timeline["segments"],
        fps=timeline["fps"],
        metadata=record.get("metadata") or {},
    )
    return {
        "project_id": safe_id,
        "export_type": "wav",
        "filename": filename,
        "download_url": f"/api/projects/{safe_id}/exports/{filename}",
        **stats,
    }
