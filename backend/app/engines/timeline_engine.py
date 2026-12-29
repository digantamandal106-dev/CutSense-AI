"""Pure frame-accurate timeline normalization, split, merge, and summary engine."""

import math
from typing import Any

DEFAULT_FPS = 30.0
MIN_SPLIT_MARGIN_SECONDS = 0.1
OVERLAP_TOLERANCE_SECONDS = 0.002
DURATION_END_TOLERANCE_SECONDS = 0.25


def resolve_fps(fps: float | None) -> float:
    """Return a valid positive frame rate, defaulting to 30.0 when unavailable."""
    if fps is None:
        return DEFAULT_FPS
    try:
        value = float(fps)
    except (TypeError, ValueError):
        return DEFAULT_FPS
    if not math.isfinite(value) or value <= 0:
        return DEFAULT_FPS
    return value


def seconds_to_frame(seconds: float, fps: float) -> int:
    """Convert a timestamp in seconds to a non-negative integer frame index."""
    safe_fps = resolve_fps(fps)
    value = float(seconds)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Timestamp must be a finite non-negative number.")
    return max(0, int(round(value * safe_fps)))


def compute_timeline_summary(segments: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute duration, estimated output, time saved, and decision counts."""
    keep_duration = round(
        sum(float(s["duration"]) for s in segments if s["decision"] == "KEEP"), 3
    )
    delete_duration = round(
        sum(float(s["duration"]) for s in segments if s["decision"] == "DELETE"), 3
    )
    review_duration = round(
        sum(float(s["duration"]) for s in segments if s["decision"] == "REVIEW"), 3
    )
    total_duration = round(sum(float(s["duration"]) for s in segments), 3)
    estimated_output = round(keep_duration + review_duration, 3)

    return {
        "total_duration": total_duration,
        "keep_duration": keep_duration,
        "delete_duration": delete_duration,
        "review_duration": review_duration,
        "estimated_output_duration": estimated_output,
        "time_saved_seconds": delete_duration,
        "segment_count": len(segments),
        "keep_count": sum(1 for s in segments if s["decision"] == "KEEP"),
        "delete_count": sum(1 for s in segments if s["decision"] == "DELETE"),
        "review_count": sum(1 for s in segments if s["decision"] == "REVIEW"),
    }


def normalize_and_validate_timeline(
    segments: list[dict[str, Any]],
    fps: float,
    total_duration: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate ordering/non-overlap, align shared frame boundaries, and summarize."""
    if not segments:
        raise ValueError("Timeline must contain at least one segment.")

    safe_fps = resolve_fps(fps)
    safe_total = float(total_duration) if total_duration and total_duration > 0 else 0.0

    # Validate raw numeric bounds first.
    prepared: list[dict[str, Any]] = []
    for raw in segments:
        start = float(raw["start"])
        end = float(raw["end"])
        if not math.isfinite(start) or not math.isfinite(end):
            raise ValueError("Segment timestamps must be finite numbers.")
        if start < 0:
            raise ValueError("Segment start time cannot be negative.")
        if end <= start:
            raise ValueError("Each segment must have end > start.")
        if safe_total > 0 and end > safe_total + DURATION_END_TOLERANCE_SECONDS:
            raise ValueError("Segment end time exceeds total project duration.")

        decision = raw["decision"]
        ai_decision = raw.get("ai_decision") or decision
        if decision not in {"KEEP", "DELETE", "REVIEW"}:
            raise ValueError(f"Invalid decision '{decision}'.")
        if ai_decision not in {"KEEP", "DELETE", "REVIEW"}:
            raise ValueError(f"Invalid AI decision '{ai_decision}'.")

        seg_type = raw.get("segment_type") or "uncertain"
        if seg_type not in {"speech", "silence", "uncertain"}:
            raise ValueError(f"Invalid segment_type '{seg_type}'.")

        prepared.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "segment_type": seg_type,
                "decision": decision,
                "ai_decision": ai_decision,
                "reason": str(raw.get("reason") or ""),
                "rms_db": float(raw.get("rms_db", -100.0)),
                "transcript": str(raw.get("transcript") or ""),
                "user_modified": bool(raw.get("user_modified", False)),
            }
        )

    prepared.sort(key=lambda item: (item["start"], item["end"]))

    normalized: list[dict[str, Any]] = []
    prev_end_sec: float | None = None
    prev_end_frame: int | None = None
    total_frames = seconds_to_frame(safe_total, safe_fps) if safe_total > 0 else 0

    for idx, seg in enumerate(prepared, start=1):
        start_sec = seg["start"]
        end_sec = seg["end"]

        if prev_end_sec is not None:
            if start_sec < prev_end_sec - OVERLAP_TOLERANCE_SECONDS:
                raise ValueError("Timeline segments must not overlap.")
            if abs(start_sec - prev_end_sec) <= OVERLAP_TOLERANCE_SECONDS:
                start_sec = prev_end_sec

        if end_sec <= start_sec:
            raise ValueError("Each segment must have positive duration after alignment.")

        duration = round(end_sec - start_sec, 3)
        start_frame = (
            prev_end_frame
            if prev_end_frame is not None
            else seconds_to_frame(start_sec, safe_fps)
        )
        if idx == len(prepared) and total_frames > 0 and abs(end_sec - safe_total) <= 0.05:
            end_frame = max(start_frame, total_frames)
        else:
            end_frame = max(start_frame, seconds_to_frame(end_sec, safe_fps))

        normalized.append(
            {
                "id": idx,
                "start": start_sec,
                "end": end_sec,
                "duration": duration,
                "start_frame": start_frame,
                "end_frame": end_frame,
                "segment_type": seg["segment_type"],
                "decision": seg["decision"],
                "ai_decision": seg["ai_decision"],
                "reason": seg["reason"],
                "rms_db": round(seg["rms_db"], 2),
                "transcript": seg["transcript"],
                "user_modified": seg["user_modified"],
            }
        )
        prev_end_sec = end_sec
        prev_end_frame = end_frame

    summary = compute_timeline_summary(normalized)
    return normalized, summary


def initialize_timeline(
    source_segments: list[dict[str, Any]],
    fps: float,
    total_duration: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build an initial frame-accurate timeline from Phase 4 analysis or Phase 3 VAD."""
    seeded = [
        {
            "id": seg.get("id", idx),
            "start": seg["start"],
            "end": seg["end"],
            "segment_type": seg["segment_type"],
            "decision": seg["decision"],
            "ai_decision": seg["decision"],
            "reason": seg.get("reason", ""),
            "rms_db": seg.get("rms_db", -100.0),
            "transcript": seg.get("transcript", ""),
            "user_modified": False,
        }
        for idx, seg in enumerate(source_segments, start=1)
    ]
    return normalize_and_validate_timeline(seeded, fps=fps, total_duration=total_duration)


def split_segment(
    segments: list[dict[str, Any]],
    segment_id: int,
    split_time: float,
    fps: float,
    total_duration: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Split a segment into two adjacent segments at split_time (0.1s edge margin)."""
    split_pt = round(float(split_time), 3)
    target_idx = next(
        (i for i, seg in enumerate(segments) if seg["id"] == segment_id),
        None,
    )
    if target_idx is None:
        raise ValueError(f"Segment {segment_id} was not found.")

    seg = segments[target_idx]
    seg_start = float(seg["start"])
    seg_end = float(seg["end"])
    if (
        split_pt < seg_start + MIN_SPLIT_MARGIN_SECONDS
        or split_pt > seg_end - MIN_SPLIT_MARGIN_SECONDS
    ):
        raise ValueError(
            "Split time must be at least 0.1s inside the segment start and end boundaries."
        )

    left = {
        **seg,
        "end": split_pt,
        "reason": "Split manually by user",
        "user_modified": True,
    }
    right = {
        **seg,
        "start": split_pt,
        "transcript": "",
        "reason": "Split manually by user",
        "user_modified": True,
    }
    updated = [*segments[:target_idx], left, right, *segments[target_idx + 1 :]]
    return normalize_and_validate_timeline(updated, fps=fps, total_duration=total_duration)


def merge_with_next(
    segments: list[dict[str, Any]],
    segment_id: int,
    fps: float,
    total_duration: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Merge segment_id with the immediately following adjacent segment."""
    target_idx = next(
        (i for i, seg in enumerate(segments) if seg["id"] == segment_id),
        None,
    )
    if target_idx is None:
        raise ValueError(f"Segment {segment_id} was not found.")
    if target_idx >= len(segments) - 1:
        raise ValueError("Cannot merge the last segment — there is no next segment.")

    current = segments[target_idx]
    nxt = segments[target_idx + 1]
    combined_transcript = " ".join(
        text
        for text in [
            str(current.get("transcript") or "").strip(),
            str(nxt.get("transcript") or "").strip(),
        ]
        if text
    )
    merged = {
        "id": current["id"],
        "start": current["start"],
        "end": nxt["end"],
        "segment_type": current["segment_type"],
        "decision": current["decision"],
        "ai_decision": current.get("ai_decision") or current["decision"],
        "reason": "Merged manually by user",
        "rms_db": round(
            (float(current.get("rms_db", -100.0)) + float(nxt.get("rms_db", -100.0))) / 2.0,
            2,
        ),
        "transcript": combined_transcript,
        "user_modified": True,
    }
    updated = [*segments[:target_idx], merged, *segments[target_idx + 2 :]]
    return normalize_and_validate_timeline(updated, fps=fps, total_duration=total_duration)
