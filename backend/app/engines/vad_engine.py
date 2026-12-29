"""CPU-only Silero VAD (ONNX) voice activity detection engine."""

import math
import threading
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import torch

SAMPLE_RATE = 16000
VAD_THRESHOLD = 0.5
MIN_SPEECH_DURATION_MS = 250
MIN_SILENCE_DURATION_MS = 400
SPEECH_PAD_MS = 100

SHORT_PAUSE_SECONDS = 1.0
BACKGROUND_AUDIO_RMS_DB = -38.0
SILENCE_FLOOR_DB = -100.0
MIN_SEGMENT_EPSILON = 0.0005

_MODEL_LOCK = threading.Lock()
_VAD_MODEL: Any = None


class VadError(ValueError):
    """Raised when WAV loading or voice activity detection fails validation."""


def get_vad_model() -> Any:
    """Lazy-load the bundled Silero VAD ONNX model once on CPU (0 MB GPU VRAM)."""
    global _VAD_MODEL
    if _VAD_MODEL is None:
        with _MODEL_LOCK:
            if _VAD_MODEL is None:
                torch.set_num_threads(1)
                from silero_vad import load_silero_vad

                _VAD_MODEL = load_silero_vad(onnx=True)
    return _VAD_MODEL


def compute_rms_db(samples: np.ndarray) -> float:
    """Compute finite RMS energy in dBFS for a float32 audio slice."""
    if samples.size == 0:
        return SILENCE_FLOOR_DB
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    if rms <= 1e-10:
        return SILENCE_FLOOR_DB
    db_value = 20.0 * math.log10(rms)
    if not math.isfinite(db_value):
        return SILENCE_FLOOR_DB
    return round(max(SILENCE_FLOOR_DB, db_value), 2)


def _merge_speech_intervals(
    speech_timestamps: list[dict[str, Any]],
    total_duration: float,
) -> list[tuple[float, float]]:
    intervals: list[tuple[float, float]] = []
    for item in speech_timestamps:
        start = max(0.0, min(round(float(item["start"]), 3), total_duration))
        end = max(start, min(round(float(item["end"]), 3), total_duration))
        if end - start <= MIN_SEGMENT_EPSILON:
            continue
        if intervals and start <= intervals[-1][1] + MIN_SEGMENT_EPSILON:
            prev_start, prev_end = intervals[-1]
            intervals[-1] = (prev_start, max(prev_end, end))
        else:
            intervals.append((start, end))
    return intervals


def _slice_rms_db(
    audio: np.ndarray,
    sample_rate: int,
    start: float,
    end: float,
) -> float:
    start_idx = max(0, min(audio.size, int(round(start * sample_rate))))
    end_idx = max(start_idx, min(audio.size, int(round(end * sample_rate))))
    return compute_rms_db(audio[start_idx:end_idx])


def build_segments(
    audio: np.ndarray,
    sample_rate: int,
    speech_timestamps: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build a gapless, non-overlapping KEEP/DELETE/REVIEW segment list and summary."""
    total_duration = round(audio.size / sample_rate, 3)
    speech_intervals = _merge_speech_intervals(speech_timestamps, total_duration)

    segments: list[dict[str, Any]] = []
    cursor = 0.0

    def append_gap(gap_start: float, gap_end: float) -> None:
        duration = round(gap_end - gap_start, 3)
        if duration <= MIN_SEGMENT_EPSILON:
            return
        rms_db = _slice_rms_db(audio, sample_rate, gap_start, gap_end)
        if duration < SHORT_PAUSE_SECONDS:
            segment_type = "uncertain"
            decision = "REVIEW"
            reason = "Short pause — review before deleting"
        elif rms_db > BACKGROUND_AUDIO_RMS_DB:
            segment_type = "uncertain"
            decision = "REVIEW"
            reason = "Background audio detected without speech"
        else:
            segment_type = "silence"
            decision = "DELETE"
            reason = "Extended silence detected"

        segments.append(
            {
                "id": len(segments) + 1,
                "start": gap_start,
                "end": gap_end,
                "duration": duration,
                "segment_type": segment_type,
                "decision": decision,
                "reason": reason,
                "rms_db": rms_db,
            }
        )

    for speech_start, speech_end in speech_intervals:
        if speech_start - cursor > MIN_SEGMENT_EPSILON:
            append_gap(cursor, speech_start)
        duration = round(speech_end - speech_start, 3)
        if duration > MIN_SEGMENT_EPSILON:
            rms_db = _slice_rms_db(audio, sample_rate, speech_start, speech_end)
            segments.append(
                {
                    "id": len(segments) + 1,
                    "start": speech_start,
                    "end": speech_end,
                    "duration": duration,
                    "segment_type": "speech",
                    "decision": "KEEP",
                    "reason": "Voice activity detected",
                    "rms_db": rms_db,
                }
            )
        cursor = speech_end

    if total_duration - cursor > MIN_SEGMENT_EPSILON:
        append_gap(cursor, total_duration)

    speech_duration = round(
        sum(seg["duration"] for seg in segments if seg["decision"] == "KEEP"), 3
    )
    silence_duration = round(
        sum(seg["duration"] for seg in segments if seg["decision"] == "DELETE"), 3
    )
    review_duration = round(
        sum(seg["duration"] for seg in segments if seg["decision"] == "REVIEW"), 3
    )
    summary_total = round(sum(seg["duration"] for seg in segments), 3)

    summary = {
        "total_duration": summary_total,
        "speech_duration": speech_duration,
        "silence_duration": silence_duration,
        "review_duration": review_duration,
        "segment_count": len(segments),
        "keep_count": sum(1 for seg in segments if seg["decision"] == "KEEP"),
        "delete_count": sum(1 for seg in segments if seg["decision"] == "DELETE"),
        "review_count": sum(1 for seg in segments if seg["decision"] == "REVIEW"),
    }
    return segments, summary


def analyze_audio_vad(wav_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read a 16 kHz mono WAV via soundfile and run Silero VAD (ONNX CPU)."""
    path = Path(wav_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise VadError("Audio WAV file does not exist or is empty.")

    try:
        audio, sample_rate = sf.read(str(path), dtype="float32", always_2d=False)
    except Exception as exc:
        raise VadError(f"Could not read WAV file: {exc}") from exc

    if sample_rate != SAMPLE_RATE:
        raise VadError(
            f"Expected {SAMPLE_RATE} Hz WAV for voice detection, got {sample_rate} Hz."
        )
    if audio.ndim != 1:
        raise VadError("Expected a mono (1-channel) WAV file for voice detection.")
    if audio.size == 0:
        raise VadError("Audio WAV file contains no samples.")

    audio = np.ascontiguousarray(audio, dtype=np.float32)
    wav_tensor = torch.from_numpy(audio)

    from silero_vad import get_speech_timestamps

    model = get_vad_model()
    with _MODEL_LOCK:
        speech_timestamps = get_speech_timestamps(
            wav_tensor,
            model,
            sampling_rate=SAMPLE_RATE,
            return_seconds=True,
            threshold=VAD_THRESHOLD,
            min_speech_duration_ms=MIN_SPEECH_DURATION_MS,
            min_silence_duration_ms=MIN_SILENCE_DURATION_MS,
            speech_pad_ms=SPEECH_PAD_MS,
        )

    return build_segments(audio, sample_rate, speech_timestamps)
