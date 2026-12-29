"""FastAPI routes for upload, audio extraction, VAD, analysis, media streaming, and projects."""

import mimetypes

from fastapi import APIRouter, Body, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.engines.audio_extractor import AudioExtractionError
from app.engines.transcription_engine import TranscriptionError
from app.engines.vad_engine import VadError
from app.models.database import get_project
from app.schemas.analysis import AnalysisRequest, AnalysisResultResponse
from app.schemas.export import ExportResultResponse
from app.schemas.project import ProjectResponse
from app.schemas.segment import VadResultResponse
from app.schemas.timeline import TimelineResponse, TimelineUpdateRequest
from app.services.analysis_service import (
    get_analysis_for_project,
    run_analysis_for_project,
)
from app.services.export_service import (
    export_project_json,
    export_project_mp4,
    export_project_wav,
    export_project_xml,
)
from app.services.project_service import (
    create_project_from_upload,
    delete_project_by_id,
    get_project_by_id,
    get_recent_projects,
)
from app.services.timeline_service import (
    get_timeline_for_project,
    reset_timeline_for_project,
    save_timeline_for_project,
)
from app.services.vad_service import (
    ProjectNotFoundError,
    get_vad_for_project,
    run_vad_for_project,
)
from app.utils.paths import (
    EXPORTS_DIR,
    PROJECTS_DIR,
    UploadTooLargeError,
    resolve_export_file_path,
    resolve_project_media_path,
    validate_project_id,
)

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.post(
    "/upload",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_project_video(file: UploadFile = File(...)) -> ProjectResponse:
    """Save a local video upload, probe metadata, extract 16 kHz mono WAV, and persist."""
    try:
        project = await create_project_from_upload(file)
    except UploadTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except (AudioExtractionError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    finally:
        await file.close()

    return ProjectResponse(**project)


@router.get("", response_model=list[ProjectResponse])
def list_recent_projects() -> list[ProjectResponse]:
    """Return recent projects ordered newest first."""
    return [ProjectResponse(**item) for item in get_recent_projects()]


@router.get("/{project_id}", response_model=ProjectResponse)
def read_project(project_id: str) -> ProjectResponse:
    """Return a single project by ID."""
    project = get_project_by_id(project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return ProjectResponse(**project)


@router.delete("/{project_id}")
def remove_project(project_id: str) -> dict[str, bool | str]:
    """Delete a saved project from SQLite and remove its local project/export folders."""
    try:
        deleted = delete_project_by_id(project_id)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "Project database record was removed, but some local files could not be "
                "deleted. Close any app using this project's video or audio and remove the "
                "leftover folder manually."
            ),
        ) from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return {"deleted": True, "project_id": project_id}


@router.post("/{project_id}/vad", response_model=VadResultResponse)
def trigger_project_vad(project_id: str) -> VadResultResponse:
    """Run CPU-only Silero VAD (ONNX) on a project's extracted WAV audio."""
    try:
        result = run_vad_for_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except VadError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return VadResultResponse(**result)


@router.get("/{project_id}/vad", response_model=VadResultResponse)
def read_project_vad(project_id: str) -> VadResultResponse:
    """Return saved VAD results for a project."""
    result = get_vad_for_project(project_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VAD results not found for this project.",
        )
    return VadResultResponse(**result)


@router.post("/{project_id}/analyze", response_model=AnalysisResultResponse)
def trigger_project_analysis(
    project_id: str,
    payload: AnalysisRequest = Body(default_factory=AnalysisRequest),
) -> AnalysisResultResponse:
    """Run VAD (if missing) + Faster-Whisper transcription + Decision Engine."""
    try:
        result = run_analysis_for_project(
            project_id,
            model_size=payload.model_size,
            language=payload.language,
            device_preference=payload.device_preference,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (TranscriptionError, VadError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return AnalysisResultResponse(**result)


@router.get("/{project_id}/analysis", response_model=AnalysisResultResponse)
def read_project_analysis(project_id: str) -> AnalysisResultResponse:
    """Return saved Phase 4 analysis results for a project."""
    result = get_analysis_for_project(project_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis results not found for this project.",
        )
    return AnalysisResultResponse(**result)


@router.get("/{project_id}/video")
def read_project_video(project_id: str) -> FileResponse:
    """Stream the project's local source video with native HTTP Range/206 support."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        ) from exc

    record = get_project(safe_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    video_path = resolve_project_media_path(record.get("source_path"), projects_dir=PROJECTS_DIR)
    if video_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video file not found.",
        )

    media_type, _ = mimetypes.guess_type(video_path.name)
    return FileResponse(
        path=video_path,
        media_type=media_type or "video/mp4",
    )


@router.get("/{project_id}/audio")
def read_project_audio(project_id: str) -> FileResponse:
    """Stream the project's extracted 16 kHz mono WAV with HTTP Range/206 support."""
    try:
        safe_id = validate_project_id(project_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        ) from exc

    record = get_project(safe_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    audio_path = resolve_project_media_path(record.get("audio_path"), projects_dir=PROJECTS_DIR)
    if audio_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audio file not found.",
        )

    return FileResponse(
        path=audio_path,
        media_type="audio/wav",
    )


@router.get("/{project_id}/timeline", response_model=TimelineResponse)
def read_project_timeline(project_id: str) -> TimelineResponse:
    """Return saved timeline edits or initialize from saved analysis/VAD."""
    try:
        timeline = get_timeline_for_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return TimelineResponse(**timeline)


@router.put("/{project_id}/timeline", response_model=TimelineResponse)
def update_project_timeline(
    project_id: str,
    payload: TimelineUpdateRequest,
) -> TimelineResponse:
    """Validate, normalize, and persist manual timeline decisions."""
    try:
        raw_segments = [seg.model_dump() for seg in payload.segments]
        timeline = save_timeline_for_project(project_id, raw_segments)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return TimelineResponse(**timeline)


@router.post("/{project_id}/timeline/reset", response_model=TimelineResponse)
def reset_project_timeline(project_id: str) -> TimelineResponse:
    """Delete saved manual overrides and restore original AI timeline suggestions."""
    try:
        timeline = reset_timeline_for_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return TimelineResponse(**timeline)


@router.post("/{project_id}/export/xml", response_model=ExportResultResponse)
def export_timeline_xml(project_id: str) -> ExportResultResponse:
    """Export the project's timeline as a Premiere Pro FCP7 XML (xmeml v4) file."""
    try:
        result = export_project_xml(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return ExportResultResponse(**result)


@router.post("/{project_id}/export/json", response_model=ExportResultResponse)
def export_timeline_json(project_id: str) -> ExportResultResponse:
    """Export a safe JSON backup of project metadata, analysis, and timeline decisions."""
    try:
        result = export_project_json(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return ExportResultResponse(**result)


@router.post("/{project_id}/export/mp4", response_model=ExportResultResponse)
def export_timeline_mp4(project_id: str) -> ExportResultResponse:
    """Render kept segments to an edited H.264/AAC MP4 file locally via FFmpeg."""
    try:
        result = export_project_mp4(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return ExportResultResponse(**result)


@router.post("/{project_id}/export/wav", response_model=ExportResultResponse)
def export_timeline_wav(project_id: str) -> ExportResultResponse:
    """Render kept segments to an edited 48 kHz 16-bit PCM WAV file via FFmpeg."""
    try:
        result = export_project_wav(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return ExportResultResponse(**result)


@router.get("/{project_id}/exports/{filename}")
def download_project_export(project_id: str, filename: str) -> FileResponse:
    """Download a generated export file strictly inside EXPORTS_DIR/<project_id>/."""
    export_path = resolve_export_file_path(project_id, filename, exports_dir=EXPORTS_DIR)
    if export_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Export file not found.",
        )

    mime_map = {
        ".xml": "application/xml",
        ".json": "application/json",
        ".mp4": "video/mp4",
        ".wav": "audio/wav",
    }
    media_type = mime_map.get(export_path.suffix.lower(), "application/octet-stream")
    return FileResponse(
        path=export_path,
        media_type=media_type,
        filename=export_path.name,
        headers={"Content-Disposition": f'attachment; filename="{export_path.name}"'},
    )
