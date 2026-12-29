"""Phase 9 stress, resilience, offline, GPU fallback, and disk recovery tests."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import wave
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.engines import transcription_engine
from app.engines.audio_extractor import AudioExtractionError, probe_video
from app.engines.fcp7_xml_exporter import generate_fcp7_xml
from app.engines.media_exporter import (
    _build_mp4_filtergraph,
    _build_wav_filtergraph,
    render_edited_mp4,
    render_edited_wav,
)
from app.engines.timeline_engine import initialize_timeline, normalize_and_validate_timeline
from app.engines.vad_engine import SAMPLE_RATE, analyze_audio_vad
from app.models.database import (
    get_analysis_result,
    get_project,
    get_timeline_state,
    get_vad_result,
    init_db,
    list_projects,
    upsert_analysis_result,
    upsert_timeline_state,
    upsert_vad_result,
)
from app.services.project_service import create_project_from_local_file
from app.services.recovery_service import recover_projects_from_disk
from app.utils.paths import generate_project_id


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _create_synthetic_mp4(output_path: Path, duration_seconds: int = 2, fps: int = 24) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size=320x240:rate={fps}:duration={duration_seconds}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:sample_rate=48000:duration={duration_seconds}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Failed to generate synthetic test MP4: {result.stderr}")


def _write_synthetic_wav(output_path: Path, duration_seconds: float, *, with_tone_bursts: bool) -> None:
    total_samples = int(round(duration_seconds * SAMPLE_RATE))
    audio = np.zeros(total_samples, dtype=np.float32)
    if with_tone_bursts:
        t = np.arange(SAMPLE_RATE * 2, dtype=np.float32) / SAMPLE_RATE
        burst = 0.15 * np.sin(2.0 * np.pi * 300.0 * t).astype(np.float32)
        for sec in range(0, int(duration_seconds), 10):
            start = sec * SAMPLE_RATE
            end = min(total_samples, start + burst.size)
            audio[start:end] = burst[: end - start]
    sf.write(str(output_path), audio, SAMPLE_RATE, subtype="PCM_16")


def _assert_gapless(test: unittest.TestCase, segments: list[dict], total_duration: float) -> None:
    test.assertGreater(len(segments), 0)
    test.assertAlmostEqual(segments[0]["start"], 0.0, delta=0.01)
    for prev, curr in zip(segments, segments[1:]):
        test.assertAlmostEqual(prev["end"], curr["start"], delta=0.01)
    test.assertAlmostEqual(segments[-1]["end"], total_duration, delta=0.05)


class _FakeSegment:
    def __init__(self, start: float, end: float, text: str) -> None:
        self.start = start
        self.end = end
        self.text = text
        self.avg_logprob = -0.25
        self.no_speech_prob = 0.05


class _FakeInfo:
    language = "en"
    language_probability = 0.99


class TestPhase9Resilience(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir_obj = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp_dir_obj.name)

    def tearDown(self) -> None:
        transcription_engine._clear_active_model()
        self.tmp_dir_obj.cleanup()

    def test_long_180s_vad_and_gapless_output(self) -> None:
        wav_path = self.tmp_dir / "long_180s.wav"
        _write_synthetic_wav(wav_path, 180.0, with_tone_bursts=True)

        t0 = time.perf_counter()
        segments, summary = analyze_audio_vad(wav_path)
        elapsed = time.perf_counter() - t0

        _assert_gapless(self, segments, 180.0)
        self.assertAlmostEqual(summary["total_duration"], 180.0, delta=0.05)
        self.assertEqual(summary["segment_count"], len(segments))
        self.assertLess(elapsed, 60.0)

    def test_60_segment_timeline_fcp7_xml_and_filtergraph(self) -> None:
        fps = 30.0
        total_duration = 180.0
        decisions = ("KEEP", "DELETE", "REVIEW")
        raw_segments = [
            {
                "id": idx + 1,
                "start": float(idx * 3),
                "end": float((idx + 1) * 3),
                "segment_type": "speech" if decisions[idx % 3] == "KEEP" else (
                    "silence" if decisions[idx % 3] == "DELETE" else "uncertain"
                ),
                "decision": decisions[idx % 3],
                "ai_decision": decisions[idx % 3],
                "reason": f"Segment {idx + 1}",
                "rms_db": -20.0 if decisions[idx % 3] != "DELETE" else -65.0,
                "transcript": f"line {idx + 1}" if decisions[idx % 3] != "DELETE" else "",
                "user_modified": False,
            }
            for idx in range(60)
        ]

        segments, summary = normalize_and_validate_timeline(
            raw_segments,
            fps=fps,
            total_duration=total_duration,
        )
        self.assertEqual(len(segments), 60)
        self.assertEqual(summary["keep_count"], 20)
        self.assertEqual(summary["delete_count"], 20)
        self.assertEqual(summary["review_count"], 20)
        self.assertEqual(segments[0]["start_frame"], 0)
        self.assertEqual(segments[-1]["end_frame"], 5400)
        for prev, curr in zip(segments, segments[1:]):
            self.assertEqual(prev["end_frame"], curr["start_frame"])

        xml_text, stats = generate_fcp7_xml(
            sequence_name="Stress 60 Segments",
            source_file_path=self.tmp_dir / "source with spaces.mp4",
            source_filename="source with spaces.mp4",
            segments=segments,
            fps=fps,
            metadata={
                "width": 1920,
                "height": 1080,
                "sample_rate": 48000,
                "channels": 2,
                "duration_seconds": total_duration,
                "is_vfr": False,
            },
        )
        self.assertEqual(stats["clip_count"], 40)
        self.assertEqual(stats["deleted_segment_count"], 20)
        self.assertEqual(stats["review_marker_count"], 20)
        self.assertEqual(stats["sequence_duration_frames"], 3600)

        xml_body = xml_text.replace("\r\n", "\n").split("<!DOCTYPE xmeml>\n", 1)[1]
        root = ET.fromstring(xml_body)
        self.assertEqual(root.attrib.get("version"), "4")
        file_defs = [el for el in root.iter("file") if len(list(el)) > 0]
        file_refs = [el for el in root.iter("file") if len(list(el)) == 0]
        self.assertEqual(len(file_defs), 1)
        self.assertEqual(file_defs[0].attrib.get("id"), "file-1")
        self.assertGreater(len(file_refs), 100)

        seq = root.find("sequence")
        self.assertIsNotNone(seq)
        assert seq is not None
        self.assertEqual(len(seq.findall("marker")), 20)

        kept = [s for s in segments if s["decision"] in {"KEEP", "REVIEW"}]
        mp4_fg = _build_mp4_filtergraph(kept)
        wav_fg = _build_wav_filtergraph(kept)
        self.assertIn("concat=n=40:v=1:a=1[outv][outa]", mp4_fg)
        self.assertIn("concat=n=40:v=0:a=1[outa]", wav_fg)

    def test_real_12_cut_ffmpeg_mp4_and_wav_render(self) -> None:
        source_mp4 = self.tmp_dir / "source_24s.mp4"
        _create_synthetic_mp4(source_mp4, duration_seconds=24, fps=24)
        source_hash = _sha256(source_mp4)

        raw_segments = [
            {
                "id": idx + 1,
                "start": float(idx),
                "end": float(idx + 1),
                "start_frame": idx * 24,
                "end_frame": (idx + 1) * 24,
                "decision": "KEEP" if idx % 2 == 0 else "DELETE",
            }
            for idx in range(24)
        ]
        meta = probe_video(source_mp4)
        export_dir = self.tmp_dir / "exports_12cut"
        out_mp4 = export_dir / "twelve_cuts.mp4"
        out_wav = export_dir / "twelve_cuts.wav"

        mp4_stats = render_edited_mp4(
            source_path=source_mp4,
            output_path=out_mp4,
            segments=raw_segments,
            fps=24.0,
            metadata=meta,
        )
        wav_stats = render_edited_wav(
            source_path=source_mp4,
            output_path=out_wav,
            segments=raw_segments,
            fps=24.0,
            metadata=meta,
        )

        self.assertEqual(mp4_stats["clip_count"], 12)
        self.assertEqual(mp4_stats["deleted_segment_count"], 12)
        self.assertEqual(wav_stats["clip_count"], 12)

        probed_out = probe_video(out_mp4)
        self.assertEqual(probed_out["video_codec"], "h264")
        self.assertEqual(probed_out["audio_codec"], "aac")
        self.assertTrue(probed_out["has_audio"])
        self.assertAlmostEqual(probed_out["duration_seconds"], 12.0, delta=0.5)

        with wave.open(str(out_wav), "rb") as wf:
            wav_duration = wf.getnframes() / wf.getframerate()
            self.assertEqual(wf.getframerate(), 48000)
            self.assertEqual(wf.getsampwidth(), 2)
        self.assertAlmostEqual(wav_duration, 12.0, delta=0.5)

        self.assertEqual(_sha256(source_mp4), source_hash)
        leftover_scripts = list(export_dir.glob(".cutsense_filter_*.txt"))
        self.assertEqual(leftover_scripts, [])

    def test_corrupted_inputs_rejected_and_cleaned_up(self) -> None:
        projects_dir = self.tmp_dir / "projects_corrupt"
        db_path = projects_dir / "cutsense.db"
        init_db(db_path)

        empty_mp4 = self.tmp_dir / "empty.mp4"
        empty_mp4.write_bytes(b"")

        rng = np.random.default_rng(42)
        garbage_mp4 = self.tmp_dir / "garbage.mp4"
        garbage_mp4.write_bytes(rng.integers(0, 256, size=4096, dtype=np.uint8).tobytes())

        truncated_mp4 = self.tmp_dir / "truncated.mp4"
        truncated_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom\x00\x00\x04\x00moov")

        for bad_file in (empty_mp4, garbage_mp4, truncated_mp4):
            with self.assertRaises(AudioExtractionError):
                create_project_from_local_file(
                    bad_file,
                    bad_file.name,
                    projects_dir=projects_dir,
                    db_path=db_path,
                )

        leftover_dirs = [p for p in projects_dir.iterdir() if p.is_dir()]
        self.assertEqual(leftover_dirs, [])
        self.assertEqual(list_projects(db_path=db_path), [])

    def test_gpu_load_and_inference_failure_cpu_fallback(self) -> None:
        wav_path = self.tmp_dir / "fallback.wav"
        _write_synthetic_wav(wav_path, 1.5, with_tone_bursts=False)

        class _CpuModel:
            def transcribe(self, audio, language=None, vad_filter=False):
                return [_FakeSegment(0.0, 1.0, "hello cpu")], _FakeInfo()

        class _FailingInferenceCudaModel:
            def transcribe(self, audio, language=None, vad_filter=False):
                raise RuntimeError(r"cublas64_12.dll error at C:\secret\cuda\bin")

        def fake_load_fail_on_cuda(model_size, device, compute_type, download_root):
            if device == "cuda":
                raise RuntimeError(r"CUDA OOM while loading from C:\Users\Test\model")
            self.assertEqual(device, "cpu")
            self.assertEqual(compute_type, "int8")
            return _CpuModel()

        with patch.object(transcription_engine, "_load_whisper_model", side_effect=fake_load_fail_on_cuda):
            res_load = transcription_engine.transcribe_audio(
                wav_path,
                model_size="tiny",
                device_preference="auto",
                download_root=self.tmp_dir,
            )
        self.assertEqual(res_load["device_used"], "cpu")
        self.assertEqual(res_load["compute_type_used"], "int8")
        self.assertTrue(res_load["fallback_used"])
        self.assertIn("<local-path>", res_load["fallback_reason"])
        self.assertNotIn(r"C:\Users\Test", res_load["fallback_reason"])

        def fake_load_fail_on_infer(model_size, device, compute_type, download_root):
            if device == "cuda":
                return _FailingInferenceCudaModel()
            self.assertEqual(device, "cpu")
            self.assertEqual(compute_type, "int8")
            return _CpuModel()

        with patch.object(transcription_engine, "_load_whisper_model", side_effect=fake_load_fail_on_infer):
            res_infer = transcription_engine.transcribe_audio(
                wav_path,
                model_size="tiny",
                device_preference="cuda",
                download_root=self.tmp_dir,
            )
        self.assertEqual(res_infer["device_used"], "cpu")
        self.assertEqual(res_infer["compute_type_used"], "int8")
        self.assertTrue(res_infer["fallback_used"])
        self.assertIn("<local-path>", res_infer["fallback_reason"])
        self.assertNotIn(r"C:\secret", res_infer["fallback_reason"])

    def test_strict_offline_vad_and_whisper_tiny(self) -> None:
        wav_path = self.tmp_dir / "offline_test.wav"
        _write_synthetic_wav(wav_path, 2.0, with_tone_bursts=False)

        import faster_whisper

        orig_whisper_model = faster_whisper.WhisperModel
        local_only_calls: list[bool] = []

        def tracked_whisper_model(*args, **kwargs):
            local_only_calls.append(bool(kwargs.get("local_files_only", False)))
            if not kwargs.get("local_files_only", False):
                raise AssertionError("Unexpected online Whisper download attempt!")
            return orig_whisper_model(*args, **kwargs)

        # Ensure NVIDIA CUDA DLL dirs are registered on PATH before patch.dict snapshots os.environ.
        transcription_engine._register_windows_cuda_dll_paths()
        transcription_engine._clear_active_model()
        with (
            patch.dict(os.environ, {"HF_HUB_OFFLINE": "1"}),
            patch.object(faster_whisper, "WhisperModel", side_effect=tracked_whisper_model),
        ):
            vad_segments, vad_summary = analyze_audio_vad(wav_path)
            tx = transcription_engine.transcribe_audio(
                wav_path,
                model_size="tiny",
                language="en",
                device_preference="cpu",
            )

        _assert_gapless(self, vad_segments, 2.0)
        self.assertAlmostEqual(vad_summary["total_duration"], 2.0, delta=0.05)
        self.assertEqual(tx["model_size"], "tiny")
        self.assertEqual(tx["device_used"], "cpu")
        self.assertEqual(local_only_calls, [True])

    def test_project_recovery_after_db_deletion(self) -> None:
        projects_dir = self.tmp_dir / "projects_recover"
        db_path = projects_dir / "cutsense.db"
        source_mp4 = self.tmp_dir / "recover_sample.mp4"
        _create_synthetic_mp4(source_mp4, duration_seconds=2, fps=30)

        created = create_project_from_local_file(
            source_mp4,
            "recover_sample.mp4",
            projects_dir=projects_dir,
            db_path=db_path,
        )
        project_id = created["id"]
        project_dir = projects_dir / project_id

        vad_payload = {
            "project_id": project_id,
            "status": "vad_completed",
            "summary": {
                "total_duration": 2.0,
                "speech_duration": 1.0,
                "silence_duration": 1.0,
                "review_duration": 0.0,
                "segment_count": 2,
                "keep_count": 1,
                "delete_count": 1,
                "review_count": 0,
            },
            "segments": [
                {
                    "id": 1,
                    "start": 0.0,
                    "end": 1.0,
                    "duration": 1.0,
                    "segment_type": "speech",
                    "decision": "KEEP",
                    "reason": "Voice activity detected",
                    "rms_db": -20.0,
                },
                {
                    "id": 2,
                    "start": 1.0,
                    "end": 2.0,
                    "duration": 1.0,
                    "segment_type": "silence",
                    "decision": "DELETE",
                    "reason": "Extended silence detected",
                    "rms_db": -65.0,
                },
            ],
            "updated_at": "2026-12-30T00:00:00+00:00",
        }
        (project_dir / "vad_segments.json").write_text(json.dumps(vad_payload), encoding="utf-8")
        upsert_vad_result(
            project_id=project_id,
            status="vad_completed",
            summary=vad_payload["summary"],
            segments=vad_payload["segments"],
            updated_at=vad_payload["updated_at"],
            db_path=db_path,
        )

        analysis_payload = {
            "project_id": project_id,
            "status": "analyzed",
            "model_size": "tiny",
            "language_requested": "auto",
            "detected_language": "en",
            "language_probability": 0.95,
            "device_used": "cpu",
            "compute_type_used": "int8",
            "fallback_used": False,
            "fallback_reason": None,
            "summary": vad_payload["summary"],
            "segments": [
                {**vad_payload["segments"][0], "transcript": "hello world"},
                {**vad_payload["segments"][1], "transcript": ""},
            ],
            "updated_at": "2026-12-30T00:01:00+00:00",
        }
        (project_dir / "analysis.json").write_text(json.dumps(analysis_payload), encoding="utf-8")
        upsert_analysis_result(
            payload=analysis_payload,
            updated_at=analysis_payload["updated_at"],
            db_path=db_path,
        )

        tl_segments, tl_summary = initialize_timeline(
            analysis_payload["segments"],
            fps=30.0,
            total_duration=2.0,
        )
        tl_segments[1]["decision"] = "KEEP"
        tl_segments[1]["user_modified"] = True
        timeline_payload = {
            "project_id": project_id,
            "fps": 30.0,
            "total_duration": 2.0,
            "has_manual_edits": True,
            "summary": tl_summary,
            "segments": tl_segments,
            "updated_at": "2026-12-30T00:02:00+00:00",
        }
        (project_dir / "timeline_decisions.json").write_text(
            json.dumps(timeline_payload), encoding="utf-8"
        )
        upsert_timeline_state(
            payload=timeline_payload,
            updated_at=timeline_payload["updated_at"],
            db_path=db_path,
        )

        # Delete SQLite database completely and rebuild strictly from disk backups.
        db_path.unlink()
        self.assertFalse(db_path.exists())

        init_db(db_path)
        counts = recover_projects_from_disk(projects_dir=projects_dir, db_path=db_path)
        self.assertEqual(
            counts,
            {
                "projects_restored": 1,
                "vad_restored": 1,
                "analysis_restored": 1,
                "timeline_restored": 1,
                "skipped": 0,
            },
        )

        restored_project = get_project(project_id, db_path=db_path)
        self.assertIsNotNone(restored_project)
        assert restored_project is not None
        self.assertEqual(restored_project["status"], "analyzed")
        self.assertEqual(restored_project["source_filename"], "recover_sample.mp4")

        restored_vad = get_vad_result(project_id, db_path=db_path)
        self.assertIsNotNone(restored_vad)
        assert restored_vad is not None
        self.assertEqual(len(restored_vad["segments"]), 2)

        restored_analysis = get_analysis_result(project_id, db_path=db_path)
        self.assertIsNotNone(restored_analysis)
        assert restored_analysis is not None
        self.assertEqual(restored_analysis["segments"][0]["transcript"], "hello world")

        restored_timeline = get_timeline_state(project_id, db_path=db_path)
        self.assertIsNotNone(restored_timeline)
        assert restored_timeline is not None
        self.assertTrue(restored_timeline["has_manual_edits"])
        self.assertEqual(restored_timeline["segments"][1]["decision"], "KEEP")

    def test_recovery_preserves_existing_rows_status_and_skips_corrupt(self) -> None:
        projects_dir = self.tmp_dir / "projects_partial"
        db_path = projects_dir / "cutsense.db"
        source_mp4 = self.tmp_dir / "partial_sample.mp4"
        _create_synthetic_mp4(source_mp4, duration_seconds=2, fps=30)

        created = create_project_from_local_file(
            source_mp4,
            "partial_sample.mp4",
            projects_dir=projects_dir,
            db_path=db_path,
        )
        project_id = created["id"]
        project_dir = projects_dir / project_id

        summary = {
            "total_duration": 2.0,
            "speech_duration": 2.0,
            "silence_duration": 0.0,
            "review_duration": 0.0,
            "segment_count": 1,
            "keep_count": 1,
            "delete_count": 0,
            "review_count": 0,
        }
        seg = {
            "id": 1,
            "start": 0.0,
            "end": 2.0,
            "duration": 2.0,
            "segment_type": "speech",
            "decision": "KEEP",
            "reason": "DB authoritative",
            "rms_db": -18.0,
            "transcript": "newer db text",
        }
        # Only vad_results is missing from SQLite; analysis_results & timeline_states already exist.
        (project_dir / "vad_segments.json").write_text(
            json.dumps(
                {
                    "project_id": project_id,
                    "status": "vad_completed",
                    "summary": summary,
                    "segments": [{**seg, "reason": "Disk VAD"}],
                }
            ),
            encoding="utf-8",
        )
        analysis_db = {
            "project_id": project_id,
            "status": "analyzed",
            "model_size": "small",
            "language_requested": "en",
            "detected_language": "en",
            "language_probability": 0.99,
            "device_used": "cpu",
            "compute_type_used": "int8",
            "fallback_used": False,
            "fallback_reason": None,
            "summary": summary,
            "segments": [seg],
        }
        upsert_analysis_result(payload=analysis_db, updated_at="2026-12-30T00:10:00+00:00", db_path=db_path)
        (project_dir / "analysis.json").write_text(
            json.dumps({**analysis_db, "model_size": "tiny"}), encoding="utf-8"
        )

        tl_segments, tl_summary = initialize_timeline([seg], fps=30.0, total_duration=2.0)
        tl_segments[0]["reason"] = "newer manual edit"
        tl_segments[0]["user_modified"] = True
        upsert_timeline_state(
            payload={
                "project_id": project_id,
                "fps": 30.0,
                "total_duration": 2.0,
                "has_manual_edits": True,
                "summary": tl_summary,
                "segments": tl_segments,
            },
            updated_at="2026-12-30T00:11:00+00:00",
            db_path=db_path,
        )
        (project_dir / "timeline_decisions.json").write_text(
            json.dumps(
                {
                    "project_id": project_id,
                    "fps": 30.0,
                    "total_duration": 2.0,
                    "has_manual_edits": False,
                    "summary": tl_summary,
                    "segments": [{**tl_segments[0], "reason": "older disk edit"}],
                }
            ),
            encoding="utf-8",
        )

        # Corrupt JSON folder, escaping-path folder, and non-UUID directory (ignored silently).
        corrupt_id = generate_project_id()
        corrupt_dir = projects_dir / corrupt_id
        corrupt_dir.mkdir()
        (corrupt_dir / "project.json").write_text("{not valid json", encoding="utf-8")

        escape_id = generate_project_id()
        escape_dir = projects_dir / escape_id
        escape_dir.mkdir()
        (escape_dir / "project.json").write_text(
            json.dumps(
                {
                    "id": escape_id,
                    "name": "Escape",
                    "source_filename": "cmd.mp4",
                    "source_path": str(source_mp4),  # outside projects_dir
                    "audio_path": str(source_mp4),
                    "status": "ready",
                    "metadata": {},
                    "created_at": "2026-12-30T00:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )

        (projects_dir / "not_a_uuid_folder").mkdir()

        counts = recover_projects_from_disk(projects_dir=projects_dir, db_path=db_path)
        self.assertEqual(
            counts,
            {
                "projects_restored": 0,
                "vad_restored": 1,
                "analysis_restored": 0,
                "timeline_restored": 0,
                "skipped": 2,
            },
        )
        # Must stay "analyzed" (NOT downgraded to "vad_completed").
        self.assertEqual(get_project(project_id, db_path=db_path)["status"], "analyzed")
        self.assertIsNotNone(get_vad_result(project_id, db_path=db_path))
        self.assertEqual(get_analysis_result(project_id, db_path=db_path)["model_size"], "small")
        self.assertEqual(
            get_timeline_state(project_id, db_path=db_path)["segments"][0]["reason"],
            "newer manual edit",
        )
        self.assertIsNone(get_project(corrupt_id, db_path=db_path))
        self.assertIsNone(get_project(escape_id, db_path=db_path))


if __name__ == "__main__":
    unittest.main()
