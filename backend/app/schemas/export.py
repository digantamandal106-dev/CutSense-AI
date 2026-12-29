"""Pydantic schemas for Phase 7 & 8 exports (XML, JSON, MP4, WAV)."""

from typing import Literal

from pydantic import BaseModel

ExportType = Literal["fcp7_xml", "analysis_json", "mp4", "wav"]


class ExportResultResponse(BaseModel):
    """Safe public metadata for a generated export file (zero raw OS paths)."""

    project_id: str
    export_type: ExportType
    filename: str
    clip_count: int
    deleted_segment_count: int
    review_marker_count: int
    fps: float
    timebase: int
    ntsc: bool
    sequence_duration_frames: int
    sequence_duration_seconds: float
    file_size_bytes: int | None = None
    is_vfr: bool = False
    warnings: list[str] = []
    download_url: str
