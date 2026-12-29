"""Premiere Pro FCP7 XML (xmeml version 4) generator using Python stdlib only."""

import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import quote

DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_SAMPLE_RATE = 48000
DEFAULT_CHANNELS = 2
RATE_MATCH_TOLERANCE = 0.02

_NTSC_RATES = (
    (23.976, 24),
    (29.97, 30),
    (59.94, 60),
)
_INTEGER_RATES = (24, 25, 30, 50, 60)


def fps_to_fcp7_rate(fps: float) -> tuple[int, bool, str | None]:
    """Map numeric FPS to FCP7 XML (timebase, ntsc, optional_warning)."""
    try:
        value = float(fps)
    except (TypeError, ValueError):
        return 30, False, "Invalid source FPS detected; defaulted XML timebase to 30 fps."

    if not math.isfinite(value) or value <= 0:
        return 30, False, "Invalid source FPS detected; defaulted XML timebase to 30 fps."

    for target_fps, timebase in _NTSC_RATES:
        if abs(value - target_fps) <= RATE_MATCH_TOLERANCE:
            return timebase, True, None

    for timebase in _INTEGER_RATES:
        if abs(value - timebase) <= RATE_MATCH_TOLERANCE:
            return timebase, False, None

    fallback_tb = max(1, int(round(value)))
    warning = (
        f"Non-standard FPS ({value:.3f}) mapped to FCP7 integer timebase {fallback_tb} (ntsc=FALSE). "
        "Verify sequence playback timing in Premiere Pro."
    )
    return fallback_tb, False, warning


def path_to_fcp7_pathurl(file_path: Path | str) -> str:
    """Convert a local Windows/POSIX path into a Premiere-safe FCP7 file://localhost URL."""
    resolved = Path(file_path).resolve()
    posix = resolved.as_posix()

    # Windows drive path e.g. "C:/Users/Name/My Clip.mp4" -> "file://localhost/C%3a/Users/Name/My%20Clip.mp4"
    if len(posix) >= 2 and posix[1] == ":" and posix[0].isalpha():
        drive_letter = posix[0].upper()
        rest = posix[2:].lstrip("/")
        encoded_parts = [quote(part, safe="") for part in rest.split("/") if part]
        suffix = "/".join(encoded_parts)
        return f"file://localhost/{drive_letter}%3a/{suffix}" if suffix else f"file://localhost/{drive_letter}%3a/"

    encoded_parts = [quote(part, safe="") for part in posix.lstrip("/").split("/") if part]
    return "file://localhost/" + "/".join(encoded_parts)


def _append_text(parent: ET.Element, tag: str, value: Any) -> ET.Element:
    elem = ET.SubElement(parent, tag)
    elem.text = str(value)
    return elem


def _append_rate(parent: ET.Element, timebase: int, ntsc: bool) -> ET.Element:
    rate = ET.SubElement(parent, "rate")
    _append_text(rate, "timebase", timebase)
    _append_text(rate, "ntsc", "TRUE" if ntsc else "FALSE")
    return rate


def _append_links(
    clipitem: ET.Element,
    *,
    video_clip_id: str,
    audio_clip_ids: list[str],
    clip_index: int,
) -> None:
    video_link = ET.SubElement(clipitem, "link")
    _append_text(video_link, "linkclipref", video_clip_id)
    _append_text(video_link, "mediatype", "video")
    _append_text(video_link, "trackindex", 1)
    _append_text(video_link, "clipindex", clip_index)
    _append_text(video_link, "groupindex", 1)

    for track_idx, audio_clip_id in enumerate(audio_clip_ids, start=1):
        audio_link = ET.SubElement(clipitem, "link")
        _append_text(audio_link, "linkclipref", audio_clip_id)
        _append_text(audio_link, "mediatype", "audio")
        _append_text(audio_link, "trackindex", track_idx)
        _append_text(audio_link, "clipindex", clip_index)
        _append_text(audio_link, "groupindex", 1)


def _append_marker(
    parent: ET.Element,
    *,
    name: str,
    comment: str,
    in_frame: int,
    out_frame: int,
) -> ET.Element:
    marker = ET.SubElement(parent, "marker")
    _append_text(marker, "name", name)
    _append_text(marker, "comment", comment)
    _append_text(marker, "in", in_frame)
    _append_text(marker, "out", out_frame)
    return marker


def _build_master_file_element(
    *,
    file_name: str,
    pathurl: str,
    timebase: int,
    ntsc: bool,
    source_duration_frames: int,
    width: int,
    height: int,
    sample_rate: int,
    audio_tracks: int,
) -> ET.Element:
    file_el = ET.Element("file", {"id": "file-1"})
    _append_text(file_el, "name", file_name)
    _append_text(file_el, "pathurl", pathurl)
    _append_rate(file_el, timebase, ntsc)
    _append_text(file_el, "duration", source_duration_frames)

    media_el = ET.SubElement(file_el, "media")
    video_el = ET.SubElement(media_el, "video")
    v_sc = ET.SubElement(video_el, "samplecharacteristics")
    _append_rate(v_sc, timebase, ntsc)
    _append_text(v_sc, "width", width)
    _append_text(v_sc, "height", height)
    _append_text(v_sc, "pixelaspectratio", "square")

    audio_el = ET.SubElement(media_el, "audio")
    a_sc = ET.SubElement(audio_el, "samplecharacteristics")
    _append_text(a_sc, "depth", 16)
    _append_text(a_sc, "samplerate", sample_rate)
    _append_text(audio_el, "channelcount", audio_tracks)
    return file_el


def generate_fcp7_xml(
    *,
    sequence_name: str,
    source_file_path: Path | str,
    source_filename: str,
    segments: list[dict[str, Any]],
    fps: float,
    metadata: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Build valid FCP7 XML (xmeml v4) excluding DELETE segments and marking REVIEW clips."""
    timebase, ntsc, fps_warning = fps_to_fcp7_rate(fps)
    warnings: list[str] = []
    if fps_warning:
        warnings.append(fps_warning)

    is_vfr = bool(metadata.get("is_vfr", False))
    if is_vfr:
        warnings.append(
            "Source video is Variable Frame Rate (VFR). Premiere Pro may drift on VFR footage; "
            "verify sync after importing or convert source to CFR if needed."
        )

    deleted_count = sum(1 for seg in segments if seg.get("decision") == "DELETE")
    exported_segments: list[dict[str, Any]] = []
    for seg in segments:
        if seg.get("decision") not in {"KEEP", "REVIEW"}:
            continue
        clip_in = int(seg["start_frame"])
        clip_out = int(seg["end_frame"])
        if clip_out <= clip_in:
            warnings.append(
                f"Skipped zero-frame segment #{seg.get('id')} ({clip_in}–{clip_out})."
            )
            continue
        exported_segments.append(seg)

    if not exported_segments:
        raise ValueError("No KEEP or REVIEW segments remain to export.")

    width = int(metadata.get("width") or DEFAULT_WIDTH)
    height = int(metadata.get("height") or DEFAULT_HEIGHT)
    sample_rate = int(metadata.get("sample_rate") or DEFAULT_SAMPLE_RATE)
    raw_channels = int(metadata.get("channels") or DEFAULT_CHANNELS)
    audio_tracks = 1 if raw_channels <= 1 else 2
    if raw_channels > 2:
        warnings.append(
            f"Source audio has {raw_channels} channels; exported timeline clamped to 2 stereo tracks."
        )

    source_duration_seconds = float(metadata.get("duration_seconds") or 0.0)
    max_end_frame = max(int(s["end_frame"]) for s in segments)
    source_duration_frames = max(
        max_end_frame,
        int(round(source_duration_seconds * float(fps))) if source_duration_seconds > 0 else max_end_frame,
    )
    pathurl = path_to_fcp7_pathurl(source_file_path)

    # Pre-compute contiguous integer sequence placement (zero float drift).
    placed: list[dict[str, Any]] = []
    cursor = 0
    for idx, seg in enumerate(exported_segments, start=1):
        clip_in = int(seg["start_frame"])
        clip_out = int(seg["end_frame"])
        clip_len = clip_out - clip_in
        seq_start = cursor
        seq_end = cursor + clip_len
        cursor = seq_end
        placed.append(
            {
                "clip_index": idx,
                "seg": seg,
                "clip_in": clip_in,
                "clip_out": clip_out,
                "seq_start": seq_start,
                "seq_end": seq_end,
            }
        )
    sequence_duration_frames = cursor
    effective_fps = (timebase * 1000.0 / 1001.0) if ntsc else float(timebase)
    sequence_duration_seconds = round(sequence_duration_frames / effective_fps, 3)

    xmeml = ET.Element("xmeml", {"version": "4"})
    sequence = ET.SubElement(xmeml, "sequence", {"id": "sequence-1"})
    _append_text(sequence, "name", sequence_name)
    _append_text(sequence, "duration", sequence_duration_frames)
    _append_rate(sequence, timebase, ntsc)

    timecode = ET.SubElement(sequence, "timecode")
    _append_rate(timecode, timebase, ntsc)
    _append_text(timecode, "string", "00:00:00:00")
    _append_text(timecode, "frame", 0)
    _append_text(timecode, "displayformat", "NDF")

    media = ET.SubElement(sequence, "media")
    video = ET.SubElement(media, "video")
    v_format = ET.SubElement(video, "format")
    v_sc = ET.SubElement(v_format, "samplecharacteristics")
    _append_rate(v_sc, timebase, ntsc)
    _append_text(v_sc, "width", width)
    _append_text(v_sc, "height", height)
    _append_text(v_sc, "pixelaspectratio", "square")
    video_track = ET.SubElement(video, "track")

    audio = ET.SubElement(media, "audio")
    _append_text(audio, "numOutputChannels", audio_tracks)
    a_format = ET.SubElement(audio, "format")
    a_sc = ET.SubElement(a_format, "samplecharacteristics")
    _append_text(a_sc, "depth", 16)
    _append_text(a_sc, "samplerate", sample_rate)
    audio_track_elements = [ET.SubElement(audio, "track") for _ in range(audio_tracks)]

    review_marker_count = 0

    for item in placed:
        idx = item["clip_index"]
        seg = item["seg"]
        clip_in = item["clip_in"]
        clip_out = item["clip_out"]
        seq_start = item["seq_start"]
        seq_end = item["seq_end"]

        video_clip_id = f"clipitem-v-{idx}"
        audio_clip_ids = [f"clipitem-a{t}-{idx}" for t in range(1, audio_tracks + 1)]
        is_review = seg.get("decision") == "REVIEW"
        reason = str(seg.get("reason") or "Manual review suggested").strip()
        transcript = str(seg.get("transcript") or "").strip()
        marker_name = f"REVIEW: {reason}"
        marker_comment = transcript or reason

        # Video clipitem (define master <file id="file-1"> ONLY on first clipitem).
        v_clip = ET.SubElement(video_track, "clipitem", {"id": video_clip_id})
        _append_text(v_clip, "name", source_filename)
        _append_text(v_clip, "duration", source_duration_frames)
        _append_rate(v_clip, timebase, ntsc)
        _append_text(v_clip, "start", seq_start)
        _append_text(v_clip, "end", seq_end)
        _append_text(v_clip, "in", clip_in)
        _append_text(v_clip, "out", clip_out)

        if idx == 1:
            v_clip.append(
                _build_master_file_element(
                    file_name=source_filename,
                    pathurl=pathurl,
                    timebase=timebase,
                    ntsc=ntsc,
                    source_duration_frames=source_duration_frames,
                    width=width,
                    height=height,
                    sample_rate=sample_rate,
                    audio_tracks=audio_tracks,
                )
            )
        else:
            ET.SubElement(v_clip, "file", {"id": "file-1"})

        if is_review:
            review_marker_count += 1
            # Clip-level marker positioned in source media frame coordinates.
            _append_marker(
                v_clip,
                name=marker_name,
                comment=marker_comment,
                in_frame=clip_in,
                out_frame=clip_out,
            )
            # Sequence-level marker positioned in edited sequence frame coordinates.
            _append_marker(
                sequence,
                name=marker_name,
                comment=marker_comment,
                in_frame=seq_start,
                out_frame=seq_end,
            )

        _append_links(
            v_clip,
            video_clip_id=video_clip_id,
            audio_clip_ids=audio_clip_ids,
            clip_index=idx,
        )

        # Linked audio clipitem(s) referencing <file id="file-1"/>.
        for track_idx, a_track_el in enumerate(audio_track_elements, start=1):
            a_clip = ET.SubElement(
                a_track_el,
                "clipitem",
                {"id": audio_clip_ids[track_idx - 1]},
            )
            _append_text(a_clip, "name", source_filename)
            _append_text(a_clip, "duration", source_duration_frames)
            _append_rate(a_clip, timebase, ntsc)
            _append_text(a_clip, "start", seq_start)
            _append_text(a_clip, "end", seq_end)
            _append_text(a_clip, "in", clip_in)
            _append_text(a_clip, "out", clip_out)
            ET.SubElement(a_clip, "file", {"id": "file-1"})
            sourcetrack = ET.SubElement(a_clip, "sourcetrack")
            _append_text(sourcetrack, "mediatype", "audio")
            _append_text(sourcetrack, "trackindex", track_idx)
            _append_links(
                a_clip,
                video_clip_id=video_clip_id,
                audio_clip_ids=audio_clip_ids,
                clip_index=idx,
            )

    ET.indent(xmeml, space="  ")
    xml_body = ET.tostring(xmeml, encoding="unicode", xml_declaration=False)
    xml_text = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + xml_body + "\n"

    stats = {
        "clip_count": len(placed),
        "deleted_segment_count": deleted_count,
        "review_marker_count": review_marker_count,
        "fps": float(fps),
        "timebase": timebase,
        "ntsc": ntsc,
        "sequence_duration_frames": sequence_duration_frames,
        "sequence_duration_seconds": sequence_duration_seconds,
        "is_vfr": is_vfr,
        "warnings": warnings,
    }
    return xml_text, stats
