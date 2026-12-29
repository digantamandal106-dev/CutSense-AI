"""Decision engine merging Phase 3 Silero VAD segments with Whisper transcripts."""

from typing import Any

LOW_LOGPROB_THRESHOLD = -1.0
HIGH_NO_SPEECH_THRESHOLD = 0.65
MIN_MEANINGFUL_OVERLAP = 0.05


def _overlap_seconds(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def _match_chunks_to_segments(
    vad_segments: list[dict[str, Any]],
    transcript_chunks: list[dict[str, Any]],
) -> list[list[dict[str, Any]]]:
    """Match non-empty transcript chunks to VAD segments without tiny boundary bleed."""
    matched: list[list[dict[str, Any]]] = [[] for _ in vad_segments]
    if not vad_segments or not transcript_chunks:
        return matched

    for chunk in transcript_chunks:
        text = (chunk.get("text") or "").strip()
        if not text:
            continue
        c_start = float(chunk["start"])
        c_end = float(chunk["end"])
        c_dur = max(c_end - c_start, 0.0)

        assigned_any = False
        best_idx = -1
        best_overlap = 0.0

        for idx, seg in enumerate(vad_segments):
            s_start = float(seg["start"])
            s_end = float(seg["end"])
            s_dur = max(s_end - s_start, 0.0)
            overlap = _overlap_seconds(c_start, c_end, s_start, s_end)
            if overlap > best_overlap:
                best_overlap = overlap
                best_idx = idx
            if overlap >= MIN_MEANINGFUL_OVERLAP and (
                (c_dur > 0 and overlap >= 0.5 * c_dur)
                or (s_dur > 0 and overlap >= 0.5 * s_dur)
            ):
                matched[idx].append(chunk)
                assigned_any = True

        if not assigned_any and best_idx >= 0 and best_overlap > 0.0:
            matched[best_idx].append(chunk)

    return matched


def apply_decision_engine(
    vad_segments: list[dict[str, Any]],
    transcript_chunks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Combine VAD timeline segments with Faster-Whisper output and recompute summary."""
    chunks_by_seg = _match_chunks_to_segments(vad_segments, transcript_chunks)
    analyzed: list[dict[str, Any]] = []

    for seg, chunks in zip(vad_segments, chunks_by_seg):
        transcript = " ".join(
            (chunk.get("text") or "").strip()
            for chunk in chunks
            if (chunk.get("text") or "").strip()
        ).strip()

        avg_logprob: float | None = None
        no_speech_prob: float | None = None
        if chunks:
            lp_values = [
                float(c["avg_logprob"])
                for c in chunks
                if c.get("avg_logprob") is not None
            ]
            ns_values = [
                float(c["no_speech_prob"])
                for c in chunks
                if c.get("no_speech_prob") is not None
            ]
            if lp_values:
                avg_logprob = round(sum(lp_values) / len(lp_values), 3)
            if ns_values:
                no_speech_prob = round(sum(ns_values) / len(ns_values), 3)

        seg_type = seg["segment_type"]
        if seg_type == "speech":
            low_confidence = (
                (avg_logprob is not None and avg_logprob < LOW_LOGPROB_THRESHOLD)
                or (no_speech_prob is not None and no_speech_prob > HIGH_NO_SPEECH_THRESHOLD)
            )
            if transcript and not low_confidence:
                decision = "KEEP"
                reason = "Speech detected with clear transcript"
            else:
                decision = "REVIEW"
                reason = "Unclear speech or low transcription confidence — review manually"
        elif transcript:
            # Silence or uncertain segment where Whisper still detected words.
            decision = "REVIEW"
            reason = "Possible quiet speech detected by transcription — review manually"
        elif seg_type == "uncertain":
            # Keep short pauses (< 1.0s) and high-RMS ambient segments (> -38 dBFS) as REVIEW.
            decision = "REVIEW"
            reason = seg["reason"]
        else:
            decision = "DELETE"
            reason = "Extended silence with no speech"

        analyzed.append(
            {
                "id": seg["id"],
                "start": seg["start"],
                "end": seg["end"],
                "duration": seg["duration"],
                "segment_type": seg_type,
                "decision": decision,
                "reason": reason,
                "rms_db": seg["rms_db"],
                "transcript": transcript,
                "avg_logprob": avg_logprob,
                "no_speech_prob": no_speech_prob,
            }
        )

    speech_duration = round(
        sum(s["duration"] for s in analyzed if s["decision"] == "KEEP"), 3
    )
    silence_duration = round(
        sum(s["duration"] for s in analyzed if s["decision"] == "DELETE"), 3
    )
    review_duration = round(
        sum(s["duration"] for s in analyzed if s["decision"] == "REVIEW"), 3
    )
    total_duration = round(sum(s["duration"] for s in analyzed), 3)

    summary = {
        "total_duration": total_duration,
        "speech_duration": speech_duration,
        "silence_duration": silence_duration,
        "review_duration": review_duration,
        "segment_count": len(analyzed),
        "keep_count": sum(1 for s in analyzed if s["decision"] == "KEEP"),
        "delete_count": sum(1 for s in analyzed if s["decision"] == "DELETE"),
        "review_count": sum(1 for s in analyzed if s["decision"] == "REVIEW"),
    }
    return analyzed, summary
