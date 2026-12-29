"""Unit tests for Phase 3 Silero VAD (ONNX CPU) engine and persistence."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.engines.vad_engine import (  # noqa: E402
    SAMPLE_RATE,
    SILENCE_FLOOR_DB,
    analyze_audio_vad,
    build_segments,
    compute_rms_db,
)
from app.models.database import get_project, insert_project  # noqa: E402
from app.services.vad_service import (  # noqa: E402
    ProjectNotFoundError,
    get_vad_for_project,
    run_vad_for_project,
)


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
    sf.write(str(path), samples.astype(np.float32), sample_rate, subtype="PCM_16")


def _assert_gapless_timeline(
    test_case: unittest.TestCase,
    segments: list[dict],
    summary: dict,
    expected_duration: float,
) -> None:
    test_case.assertGreaterEqual(len(segments), 1)
    test_case.assertAlmostEqual(segments[0]["start"], 0.0, places=3)
    prev_end = 0.0
    for idx, seg in enumerate(segments, start=1):
        test_case.assertEqual(seg["id"], idx)
        test_case.assertAlmostEqual(seg["start"], prev_end, places=3)
        test_case.assertGreater(seg["end"], seg["start"])
        test_case.assertAlmostEqual(seg["duration"], seg["end"] - seg["start"], places=3)
        prev_end = seg["end"]
    test_case.assertAlmostEqual(prev_end, expected_duration, places=2)
    test_case.assertAlmostEqual(summary["total_duration"], expected_duration, places=2)
    test_case.assertEqual(summary["segment_count"], len(segments))
    test_case.assertAlmostEqual(
        summary["speech_duration"]
        + summary["silence_duration"]
        + summary["review_duration"],
        summary["total_duration"],
        places=2,
    )


class Phase3VadEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp_obj.name)

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def test_pure_silence_produces_single_delete_segment(self) -> None:
        silence = np.zeros(SAMPLE_RATE * 3, dtype=np.float32)
        wav_path = self.tmp_dir / "silence.wav"
        _write_wav(wav_path, silence)

        segments, summary = analyze_audio_vad(wav_path)
        _assert_gapless_timeline(self, segments, summary, 3.0)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["segment_type"], "silence")
        self.assertEqual(segments[0]["decision"], "DELETE")
        self.assertEqual(segments[0]["rms_db"], SILENCE_FLOOR_DB)
        self.assertEqual(summary["keep_count"], 0)
        self.assertEqual(summary["delete_count"], 1)
        self.assertEqual(summary["review_count"], 0)

    def test_nonspeech_high_energy_ambient_classified_as_review(self) -> None:
        # 3-second steady 440 Hz tone at ~ -17 dBFS (> -38.0 dBFS threshold).
        t = np.linspace(0, 3.0, SAMPLE_RATE * 3, endpoint=False, dtype=np.float32)
        tone = 0.2 * np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32)
        wav_path = self.tmp_dir / "ambient_tone.wav"
        _write_wav(wav_path, tone)

        segments, summary = analyze_audio_vad(wav_path)
        _assert_gapless_timeline(self, segments, summary, 3.0)
        self.assertEqual(summary["delete_count"], 0)
        self.assertGreaterEqual(summary["review_count"], 1)
        for seg in segments:
            self.assertNotEqual(seg["decision"], "DELETE")
            self.assertGreater(seg["rms_db"], -38.0)

    def test_build_segments_classifies_short_pause_and_gapless_timeline(self) -> None:
        # 4 seconds total: speech [0.6, 1.5], short gap [1.5, 2.2] (0.7s -> REVIEW),
        # speech [2.2, 3.0], long quiet tail [3.0, 4.0] (1.0s -> DELETE).
        audio = np.zeros(SAMPLE_RATE * 4, dtype=np.float32)
        # Put energy inside the first gap [0.0, 0.6] to ensure short pause still triggers REVIEW.
        segments, summary = build_segments(
            audio,
            SAMPLE_RATE,
            [{"start": 0.6, "end": 1.5}, {"start": 2.2, "end": 3.0}],
        )
        _assert_gapless_timeline(self, segments, summary, 4.0)
        self.assertEqual([s["decision"] for s in segments], ["REVIEW", "KEEP", "REVIEW", "KEEP", "DELETE"])
        self.assertEqual(segments[2]["reason"], "Short pause — review before deleting")
        self.assertEqual(segments[4]["reason"], "Extended silence detected")
        self.assertEqual(compute_rms_db(np.zeros(100, dtype=np.float32)), SILENCE_FLOOR_DB)

    def test_vad_service_persists_json_and_sqlite_without_exposing_paths(self) -> None:
        projects_dir = self.tmp_dir / "projects"
        db_path = projects_dir / "cutsense.db"
        project_id = "b" * 32
        project_dir = projects_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)

        wav_path = project_dir / "audio.wav"
        _write_wav(wav_path, np.zeros(SAMPLE_RATE * 2, dtype=np.float32))

        source_path = project_dir / "source" / "demo.mp4"
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_bytes(b"placeholder")

        manifest = {
            "id": project_id,
            "name": "demo",
            "source_filename": "demo.mp4",
            "source_path": str(source_path),
            "audio_path": str(wav_path),
            "status": "ready",
            "metadata": {"duration_seconds": 2.0, "has_audio": True},
            "created_at": "2026-12-29T00:00:00+00:00",
        }
        (project_dir / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
        insert_project(manifest, db_path=db_path)

        result = run_vad_for_project(
            project_id,
            projects_dir=projects_dir,
            db_path=db_path,
        )
        self.assertEqual(result["project_id"], project_id)
        self.assertEqual(result["status"], "vad_completed")
        self.assertNotIn("audio_path", result)
        self.assertNotIn("source_path", result)
        _assert_gapless_timeline(self, result["segments"], result["summary"], 2.0)

        vad_json = project_dir / "vad_segments.json"
        self.assertTrue(vad_json.is_file())
        saved_file = json.loads(vad_json.read_text(encoding="utf-8"))
        self.assertEqual(saved_file["status"], "vad_completed")
        self.assertNotIn("audio_path", saved_file)

        # Verify SQLite project row preserved and status updated.
        project_row = get_project(project_id, db_path=db_path)
        self.assertIsNotNone(project_row)
        self.assertEqual(project_row["status"], "vad_completed")
        self.assertEqual(project_row["source_filename"], "demo.mp4")

        # Verify project.json kept internal paths while updating status.
        updated_manifest = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(updated_manifest["status"], "vad_completed")
        self.assertIn("source_path", updated_manifest)
        self.assertIn("audio_path", updated_manifest)

        fetched = get_vad_for_project(project_id, db_path=db_path)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["summary"], result["summary"])

        # Invalid/unknown IDs return None / raise ProjectNotFoundError.
        self.assertIsNone(get_vad_for_project("../etc/passwd", db_path=db_path))
        with self.assertRaises(ProjectNotFoundError):
            run_vad_for_project("c" * 32, projects_dir=projects_dir, db_path=db_path)


if __name__ == "__main__":
    unittest.main()
