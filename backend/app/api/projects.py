"""FastAPI routes for local video upload, audio extraction, and project retrieval."""

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.engines.audio_extractor import AudioExtractionError
from app.schemas.project import ProjectResponse
from app.services.project_service import (
    create_project_from_upload,
    get_project_by_id,
    get_recent_projects,
)
from app.utils.paths import UploadTooLargeError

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
