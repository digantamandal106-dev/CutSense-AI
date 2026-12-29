"""Local FFprobe metadata inspection and FFmpeg 16 kHz mono WAV extraction."""

import json
import subprocess
import wave
from pathlib import Path
from typing import Any

TARGET_SAMPLE_RATE = 16000
TARGET_CHANNELS = 1
TARGET_SAMPLE_WIDTH_BYTES = 2  # 16-bit PCM (pcm_s16le)
VFR_FPS_THRESHOLD = 0.5


class AudioExtractionError(ValueError):
    """Raised when media probing or audio extraction fails validation."""


def parse_frame_rate(rate_str: str | None) -> float | None:
    """Safely parse an FFprobe fractional frame rate string such as '30000/1001'."""
    if not rate_str or not isinstance(rate_str, str):
        return None
    rate_str = rate_str.strip()
    if "/" in rate_str:
        num_str, den_str = rate_str.split("/", 1)
        try:
            numerator = float(num_str)
            denominator = float(den_str)
        except ValueError:
            return None
        if denominator <= 0 or numerator <= 0:
            return None
        return numerator / denominator

    try:
        value = float(rate_str)
    except ValueError:
        return None
    return value if value > 0 else None


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _safe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def probe_video(video_path: Path) -> dict[str, Any]:
    """Inspect a local video using ffprobe and return structured metadata.

    Raises AudioExtractionError if the file is unreadable/corrupted or has no audio stream.
    """
    path = Path(video_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise AudioExtractionError("Video file does not exist or is empty.")

    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise FileNotFoundError("ffprobe was not found on PATH.") from exc

    if result.returncode != 0 or not result.stdout.strip():
        raise AudioExtractionError("Could not read media file. It may be corrupted or unsupported.")

    try:
        probe_data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise AudioExtractionError("Invalid metadata returned by ffprobe.") from exc

    streams = probe_data.get("streams") or []
    fmt = probe_data.get("format") or {}
    if not streams:
        raise AudioExtractionError("No media streams were found in the uploaded file.")

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    has_audio = audio_stream is not None
    if not has_audio:
        raise AudioExtractionError("This video does not contain an audio track.")

    duration = (
        _safe_float(fmt.get("duration"))
        or (_safe_float(video_stream.get("duration")) if video_stream else None)
        or _safe_float(audio_stream.get("duration"))
    )
    if duration is None or duration <= 0:
        raise AudioExtractionError("Could not determine a valid media duration.")

    r_frame_rate = video_stream.get("r_frame_rate") if video_stream else None
    avg_frame_rate = video_stream.get("avg_frame_rate") if video_stream else None
    r_fps = parse_frame_rate(r_frame_rate)
    avg_fps = parse_frame_rate(avg_frame_rate)
    fps = round(avg_fps if avg_fps is not None else r_fps, 3) if (avg_fps or r_fps) else None

    is_vfr = False
    if r_fps is not None and avg_fps is not None:
        is_vfr = abs(r_fps - avg_fps) > VFR_FPS_THRESHOLD

    return {
        "duration_seconds": round(duration, 3),
        "width": _safe_int(video_stream.get("width")) if video_stream else None,
        "height": _safe_int(video_stream.get("height")) if video_stream else None,
        "video_codec": video_stream.get("codec_name") if video_stream else None,
        "audio_codec": audio_stream.get("codec_name"),
        "has_audio": has_audio,
        "sample_rate": _safe_int(audio_stream.get("sample_rate")),
        "channels": _safe_int(audio_stream.get("channels")),
        "r_frame_rate": r_frame_rate,
        "avg_frame_rate": avg_frame_rate,
        "fps": fps,
        "is_vfr": is_vfr,
    }


def extract_audio(video_path: Path, output_wav_path: Path) -> dict[str, int | float]:
    """Extract 16 kHz, mono, 16-bit PCM WAV via FFmpeg and verify with wave."""
    src = Path(video_path)
    dst = Path(output_wav_path)
    if not src.is_file() or src.stat().st_size == 0:
        raise AudioExtractionError("Video file does not exist or is empty.")

    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        str(TARGET_SAMPLE_RATE),
        "-ac",
        str(TARGET_CHANNELS),
        str(dst),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise FileNotFoundError("ffmpeg was not found on PATH.") from exc

    if result.returncode != 0:
        stderr_tail = (result.stderr or "").strip().splitlines()
        reason = stderr_tail[-1] if stderr_tail else "FFmpeg exited with an error."
        raise AudioExtractionError(f"Audio extraction failed: {reason}")

    if not dst.is_file() or dst.stat().st_size == 0:
        raise AudioExtractionError("FFmpeg did not produce a valid WAV output file.")

    try:
        with wave.open(str(dst), "rb") as wav_file:
            channels = wav_file.getnchannels()
            sample_rate = wav_file.getframerate()
            sample_width = wav_file.getsampwidth()
            frames = wav_file.getnframes()
    except (wave.Error, OSError) as exc:
        raise AudioExtractionError("Extracted audio file is not a valid WAV file.") from exc

    if (
        channels != TARGET_CHANNELS
        or sample_rate != TARGET_SAMPLE_RATE
        or sample_width != TARGET_SAMPLE_WIDTH_BYTES
        or frames <= 0
    ):
        raise AudioExtractionError(
            "Extracted WAV does not match required format (16 kHz, mono, 16-bit PCM)."
        )

    return {
        "wav_sample_rate": sample_rate,
        "wav_channels": channels,
        "wav_sample_width_bytes": sample_width,
        "wav_frames": frames,
        "wav_duration_seconds": round(frames / sample_rate, 3),
        "wav_size_bytes": dst.stat().st_size,
    }
