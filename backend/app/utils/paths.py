"""Controlled local paths, filename sanitization, and streaming upload helpers."""

import re
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath

from fastapi import UploadFile

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROJECTS_DIR = PROJECT_ROOT / "projects"
EXPORTS_DIR = PROJECT_ROOT / "exports"
DB_PATH = PROJECTS_DIR / "cutsense.db"

ALLOWED_VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"})
ALLOWED_EXPORT_EXTENSIONS = frozenset({".xml", ".json", ".mp4", ".wav"})
MAX_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024  # 4 GB local limit
UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MB chunks

_UNSAFE_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SAFE_EXPORT_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_PROJECT_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class UploadTooLargeError(ValueError):
    """Raised when an uploaded video exceeds the configured local size limit."""


def ensure_projects_dir(projects_dir: Path = PROJECTS_DIR) -> Path:
    """Create the projects root directory if it does not already exist."""
    projects_dir.mkdir(parents=True, exist_ok=True)
    return projects_dir


def generate_project_id() -> str:
    """Generate a compact lowercase hex UUID safe for directory names."""
    return uuid.uuid4().hex


def validate_project_id(project_id: str) -> str:
    """Validate that a project ID is strictly a 32-char lowercase hex UUID."""
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise ValueError("Invalid project ID.")
    return project_id


def get_project_dir(project_id: str, projects_dir: Path = PROJECTS_DIR) -> Path:
    """Return a boundary-checked directory path for a project inside projects_dir."""
    safe_id = validate_project_id(project_id)
    base = projects_dir.resolve()
    target = (base / safe_id).resolve()
    if target.parent != base:
        raise ValueError("Resolved project path escapes the projects directory.")
    return target


def sanitize_filename(filename: str | None) -> str:
    """Strip path segments/unsafe characters and validate the video extension."""
    if not filename or not filename.strip():
        raise ValueError("Missing filename.")

    # Strip both Windows and POSIX path separators regardless of caller input.
    stripped = PureWindowsPath(filename).name
    stripped = PurePosixPath(stripped).name
    if stripped in {"", ".", ".."}:
        raise ValueError("Invalid filename.")

    parsed = PurePosixPath(stripped)
    ext = parsed.suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_VIDEO_EXTENSIONS))
        raise ValueError(f"Unsupported video format '{ext or '(none)'}'. Allowed: {allowed}.")

    stem = _UNSAFE_CHARS_RE.sub("_", parsed.stem).strip("._-")
    if not stem:
        stem = "video"
    # Keep filenames comfortably short for Windows MAX_PATH safety.
    stem = stem[:100]
    return f"{stem}{ext}"


def derive_project_name(safe_filename: str) -> str:
    """Derive a readable project name from a sanitized video filename."""
    stem = PurePosixPath(safe_filename).stem
    name = re.sub(r"[_-]+", " ", stem).strip()
    return name[:120] if name else "Untitled Project"


async def save_upload_file_stream(
    upload_file: UploadFile,
    destination_path: Path,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
    chunk_size: int = UPLOAD_CHUNK_SIZE,
) -> int:
    """Stream an UploadFile to disk in fixed-size chunks with size enforcement."""
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    total_bytes = 0

    with destination_path.open("wb") as out_file:
        while True:
            chunk = await upload_file.read(chunk_size)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                raise UploadTooLargeError(
                    f"Uploaded file exceeds the maximum allowed size ({max_bytes // (1024 ** 3)} GB)."
                )
            out_file.write(chunk)

    if total_bytes == 0:
        raise ValueError("Uploaded file is empty.")

    return total_bytes


def to_internal_path(path: Path) -> str:
    """Return a relative POSIX path inside PROJECT_ROOT when possible, else resolved path."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return str(resolved)


def resolve_internal_path(stored_path: str) -> Path:
    """Resolve an internally stored relative or absolute path safely."""
    candidate = Path(stored_path)
    if candidate.is_absolute():
        return candidate.resolve()
    return (PROJECT_ROOT / candidate).resolve()


def resolve_project_media_path(
    stored_path: str | None,
    *,
    projects_dir: Path = PROJECTS_DIR,
) -> Path | None:
    """Return a resolved media file path only if it exists and stays inside projects_dir."""
    if not stored_path:
        return None
    try:
        base = projects_dir.resolve()
        candidate = Path(stored_path)
        resolved = candidate.resolve() if candidate.is_absolute() else (PROJECT_ROOT / candidate).resolve()
        if not resolved.is_relative_to(base):
            return None
        if not resolved.is_file() or resolved.stat().st_size <= 0:
            return None
        return resolved
    except (OSError, ValueError):
        return None


def is_audio_file_ready(audio_path: str | None) -> bool:
    """Check whether the stored audio WAV path exists and is non-empty on disk."""
    if not audio_path:
        return False
    resolved = resolve_internal_path(audio_path)
    try:
        return resolved.is_file() and resolved.stat().st_size > 0
    except OSError:
        return False


def get_export_dir(project_id: str, exports_dir: Path = EXPORTS_DIR) -> Path:
    """Return a boundary-checked directory path for a project inside exports_dir."""
    safe_id = validate_project_id(project_id)
    base = exports_dir.resolve()
    target = (base / safe_id).resolve()
    if target.parent != base:
        raise ValueError("Resolved export path escapes the exports directory.")
    return target


def sanitize_export_filename(filename: str | None) -> str:
    """Strictly validate an export filename (single path segment, .xml/.json only)."""
    if not filename or not isinstance(filename, str):
        raise ValueError("Invalid export filename.")
    if "\x00" in filename or "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError("Invalid export filename.")
    if not _SAFE_EXPORT_NAME_RE.fullmatch(filename):
        raise ValueError("Invalid export filename.")
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in ALLOWED_EXPORT_EXTENSIONS:
        raise ValueError("Unsupported export file extension.")
    return filename


def resolve_export_file_path(
    project_id: str,
    filename: str,
    *,
    exports_dir: Path = EXPORTS_DIR,
) -> Path | None:
    """Resolve an export file strictly inside EXPORTS_DIR/<project_id>/."""
    try:
        export_dir = get_export_dir(project_id, exports_dir=exports_dir)
        safe_name = sanitize_export_filename(filename)
        resolved = (export_dir / safe_name).resolve()
        if resolved.parent != export_dir or not resolved.is_relative_to(exports_dir.resolve()):
            return None
        if not resolved.is_file() or resolved.stat().st_size <= 0:
            return None
        return resolved
    except (OSError, ValueError):
        return None
