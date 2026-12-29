"""Pydantic schemas for Phase 6 frame-accurate timeline editing and saving."""

from pydantic import BaseModel

from app.schemas.segment import SegmentDecision, SegmentType


class TimelineSegmentInput(BaseModel):
    """Editable timeline segment payload submitted by the editor UI."""

    id: int
    start: float
    end: float
    segment_type: SegmentType = "uncertain"
    decision: SegmentDecision
    ai_decision: SegmentDecision | None = None
    reason: str = ""
    rms_db: float = -100.0
    transcript: str = ""
    user_modified: bool = False


class TimelineSegment(BaseModel):
    """Canonical frame-accurate timeline segment returned by the backend."""

    id: int
    start: float
    end: float
    duration: float
    start_frame: int
    end_frame: int
    segment_type: SegmentType
    decision: SegmentDecision
    ai_decision: SegmentDecision
    reason: str
    rms_db: float
    transcript: str = ""
    user_modified: bool = False


class TimelineSummary(BaseModel):
    """Live output and time-savings summary for the edited timeline."""

    total_duration: float
    keep_duration: float
    delete_duration: float
    review_duration: float
    estimated_output_duration: float
    time_saved_seconds: float
    segment_count: int
    keep_count: int
    delete_count: int
    review_count: int


class TimelineUpdateRequest(BaseModel):
    """Request body for saving edited timeline decisions."""

    segments: list[TimelineSegmentInput]


class TimelineResponse(BaseModel):
    """Public timeline state payload (contains zero raw OS filesystem paths)."""

    project_id: str
    fps: float
    total_duration: float
    has_manual_edits: bool
    updated_at: str | None = None
    summary: TimelineSummary
    segments: list[TimelineSegment]
