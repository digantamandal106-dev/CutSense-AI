"""Pydantic schemas for project metadata and safe public API responses."""

from pydantic import BaseModel


class VideoMetadata(BaseModel):
    """Probed media metadata plus verified extracted WAV properties."""

    duration_seconds: float
    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    has_audio: bool
    sample_rate: int | None = None
    channels: int | None = None
    r_frame_rate: str | None = None
    avg_frame_rate: str | None = None
    fps: float | None = None
    is_vfr: bool = False
    wav_sample_rate: int | None = None
    wav_channels: int | None = None
    wav_sample_width_bytes: int | None = None


class ProjectResponse(BaseModel):
    """Public project payload (omits internal filesystem paths)."""

    id: str
    name: str
    source_filename: str
    audio_ready: bool
    status: str
    metadata: VideoMetadata
    created_at: str
