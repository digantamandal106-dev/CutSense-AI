"""Pydantic schemas for Silero VAD segment results and summaries."""

from typing import Literal

from pydantic import BaseModel

SegmentType = Literal["speech", "silence", "uncertain"]
SegmentDecision = Literal["KEEP", "DELETE", "REVIEW"]


class SegmentItem(BaseModel):
    """Single contiguous timeline segment produced by Voice Activity Detection."""

    id: int
    start: float
    end: float
    duration: float
    segment_type: SegmentType
    decision: SegmentDecision
    reason: str
    rms_db: float


class VadSummary(BaseModel):
    """Aggregate durations and segment counts across the full audio timeline."""

    total_duration: float
    speech_duration: float
    silence_duration: float
    review_duration: float
    segment_count: int
    keep_count: int
    delete_count: int
    review_count: int


class VadResultResponse(BaseModel):
    """Public VAD payload (contains zero OS filesystem paths)."""

    project_id: str
    status: str
    summary: VadSummary
    segments: list[SegmentItem]
