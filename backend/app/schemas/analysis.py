"""Pydantic schemas for Phase 4 full analysis (VAD + Faster-Whisper + Decision Engine)."""

from typing import Literal

from pydantic import BaseModel

from app.schemas.segment import SegmentDecision, SegmentType, VadSummary

WhisperModelSize = Literal["tiny", "base", "small", "medium"]
TranscriptionLanguage = Literal["auto", "bn", "en"]
DevicePreference = Literal["auto", "cuda", "cpu"]


class AnalysisRequest(BaseModel):
    """Parameters for running full local analysis on a project."""

    model_size: WhisperModelSize = "small"
    language: TranscriptionLanguage = "auto"
    device_preference: DevicePreference = "auto"


class AnalyzedSegmentItem(BaseModel):
    """Gapless timeline segment enriched with transcript and decision metadata."""

    id: int
    start: float
    end: float
    duration: float
    segment_type: SegmentType
    decision: SegmentDecision
    reason: str
    rms_db: float
    transcript: str = ""
    avg_logprob: float | None = None
    no_speech_prob: float | None = None


class AnalysisResultResponse(BaseModel):
    """Public analysis payload (contains zero raw OS filesystem paths)."""

    project_id: str
    status: str
    model_size: str
    language_requested: str
    detected_language: str | None = None
    language_probability: float | None = None
    device_used: str
    compute_type_used: str
    fallback_used: bool = False
    fallback_reason: str | None = None
    summary: VadSummary
    segments: list[AnalyzedSegmentItem]
