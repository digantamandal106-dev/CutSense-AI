"""Local FFmpeg MP4 and WAV rendering engine using safe filtergraph script files."""

import re
import subprocess
import uuid
from pathlib import Path
from typing import Any

from app.engines.fcp7_xml_exporter import fps_to_fcp7_rate

_WIN_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s'\"]+")


class MediaExportError(ValueError):
    """Raised when FFmpeg rendering fails validation or execution."""


def _sanitize_stderr(stderr_text: str) -> str:
    lines = [line.strip() for line in (stderr_text or "").splitlines() if line.strip()]
    tail = lines[-1] if lines else "FFmpeg exited with an error."
    cleaned = _WIN_PATH_RE.sub("<local-path>", tail)
    return cleaned[:240]


def _select_kept_segments(segments: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    deleted_count = sum(1 for seg in segments if seg.get("decision") == "DELETE")
    kept = [
        seg
        for seg in segments
        if seg.get("decision") in {"KEEP", "REVIEW"}
        and float(seg["end"]) > float(seg["start"])
    ]
    kept.sort(key=lambda seg: (float(seg["start"]), float(seg["end"])))
    if not kept:
        raise ValueError("No KEEP or REVIEW segments remain to render.")
    review_count = sum(1 for seg in kept if seg.get("decision") == "REVIEW")
    return kept, deleted_count, review_count


def _build_mp4_filtergraph(segments: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    concat_refs: list[str] = []
    for idx, seg in enumerate(segments):
        start = float(seg["start"])
        end = float(seg["end"])
        lines.append(f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{idx}];")
        lines.append(f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{idx}];")
        concat_refs.append(f"[v{idx}][a{idx}]")
    lines.append(f"{''.join(concat_refs)}concat=n={len(segments)}:v=1:a=1[outv][outa]")
    return "\n".join(lines) + "\n"


def _build_wav_filtergraph(segments: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    concat_refs: list[str] = []
    for idx, seg in enumerate(segments):
        start = float(seg["start"])
        end = float(seg["end"])
        lines.append(f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{idx}];")
        concat_refs.append(f"[a{idx}]")
    lines.append(f"{''.join(concat_refs)}concat=n={len(segments)}:v=0:a=1[outa]")
    return "\n".join(lines) + "\n"


def _build_stats(
    *,
    kept: list[dict[str, Any]],
    deleted_count: int,
    review_count: int,
    fps: float,
    metadata: dict[str, Any],
    output_path: Path,
) -> dict[str, Any]:
    timebase, ntsc, fps_warning = fps_to_fcp7_rate(fps)
    warnings: list[str] = [fps_warning] if fps_warning else []
    is_vfr = bool(metadata.get("is_vfr", False))
    if is_vfr:
        warnings.append(
            "Source video is Variable Frame Rate (VFR). Rendered output uses re-encoded CFR/timestamps; verify sync."
        )

    seq_frames = sum(max(0, int(s["end_frame"]) - int(s["start_frame"])) for s in kept)
    seq_seconds = round(sum(float(s["end"]) - float(s["start"]) for s in kept), 3)

    return {
        "clip_count": len(kept),
        "deleted_segment_count": deleted_count,
        "review_marker_count": review_count,
        "fps": float(fps),
        "timebase": timebase,
        "ntsc": ntsc,
        "sequence_duration_frames": seq_frames,
        "sequence_duration_seconds": seq_seconds,
        "file_size_bytes": output_path.stat().st_size,
        "is_vfr": is_vfr,
        "warnings": warnings,
    }


def _run_ffmpeg_with_filter_file(
    *,
    source_path: Path,
    output_path: Path,
    filtergraph: str,
    codec_args: list[str],
) -> None:
    """Run FFmpeg using -/filter_complex (FFmpeg 8/9+), falling back to -filter_complex_script (<8)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    script_path = output_path.parent / f".cutsense_filter_{uuid.uuid4().hex}.txt"

    try:
        script_path.write_text(filtergraph, encoding="utf-8", newline="\n")

        def make_cmd(filter_flag: str) -> list[str]:
            return [
                "ffmpeg",
                "-y",
                "-i",
                str(source_path),
                filter_flag,
                str(script_path),
                *codec_args,
                str(output_path),
            ]

        try:
            result = subprocess.run(
                make_cmd("-/filter_complex"),
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError as exc:
            raise MediaExportError("ffmpeg was not found on PATH.") from exc

        stderr_lower = (result.stderr or "").lower()
        if result.returncode != 0 and (
            "unrecognized option" in stderr_lower
            or "option not found" in stderr_lower
        ) and "filter_complex" in stderr_lower:
            result = subprocess.run(
                make_cmd("-filter_complex_script"),
                capture_output=True,
                text=True,
                check=False,
            )

        if result.returncode != 0:
            if output_path.exists():
                output_path.unlink(missing_ok=True)
            raise MediaExportError(f"FFmpeg export failed: {_sanitize_stderr(result.stderr)}")

        if not output_path.is_file() or output_path.stat().st_size <= 0:
            if output_path.exists():
                output_path.unlink(missing_ok=True)
            raise MediaExportError("FFmpeg did not produce a valid output file.")
    except Exception:
        if output_path.exists() and output_path.stat().st_size == 0:
            output_path.unlink(missing_ok=True)
        raise
    finally:
        if script_path.exists():
            script_path.unlink(missing_ok=True)


def render_edited_mp4(
    *,
    source_path: Path,
    output_path: Path,
    segments: list[dict[str, Any]],
    fps: float,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Render kept (KEEP/REVIEW) segments to an H.264/AAC MP4 file."""
    src = Path(source_path)
    dst = Path(output_path)
    if not src.is_file() or src.stat().st_size == 0:
        raise MediaExportError("Source video file is missing or empty.")

    kept, deleted_count, review_count = _select_kept_segments(segments)
    filtergraph = _build_mp4_filtergraph(kept)
    codec_args = [
        "-map",
        "[outv]",
        "-map",
        "[outa]",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
    ]
    _run_ffmpeg_with_filter_file(
        source_path=src,
        output_path=dst,
        filtergraph=filtergraph,
        codec_args=codec_args,
    )
    return _build_stats(
        kept=kept,
        deleted_count=deleted_count,
        review_count=review_count,
        fps=fps,
        metadata=metadata,
        output_path=dst,
    )


def render_edited_wav(
    *,
    source_path: Path,
    output_path: Path,
    segments: list[dict[str, Any]],
    fps: float,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Render kept (KEEP/REVIEW) segments to a 48 kHz 16-bit PCM WAV file."""
    src = Path(source_path)
    dst = Path(output_path)
    if not src.is_file() or src.stat().st_size == 0:
        raise MediaExportError("Source video file is missing or empty.")

    kept, deleted_count, review_count = _select_kept_segments(segments)
    filtergraph = _build_wav_filtergraph(kept)
    codec_args = [
        "-map",
        "[outa]",
        "-vn",
        "-c:a",
        "pcm_s16le",
        "-ar",
        "48000",
    ]
    _run_ffmpeg_with_filter_file(
        source_path=src,
        output_path=dst,
        filtergraph=filtergraph,
        codec_args=codec_args,
    )
    return _build_stats(
        kept=kept,
        deleted_count=deleted_count,
        review_count=review_count,
        fps=fps,
        metadata=metadata,
        output_path=dst,
    )
