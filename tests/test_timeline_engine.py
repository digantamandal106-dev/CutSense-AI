"""Unit tests for Phase 6 frame-accurate timeline engine and persistence."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.engines.timeline_engine import (  # noqa: E402
    initialize_timeline,
    merge_with_next,
    normalize_and_validate_timeline,
    seconds_to_frame,
    split_segment,
)
from app.models.database import (  # noqa: E402
    get_analysis_result,
    insert_project,
    upsert_analysis_result,
)
from app.services.timeline_service import (  # noqa: E402
    get_timeline_for_project,
    reset_timeline_for_project,
    save_timeline_for_project,
)
from app.services.vad_service import ProjectNotFoundError  # noqa: E402


class Phase6TimelineEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir_obj = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp_dir_obj.name)
        self.fps = 30.0
        self.total_duration = 10.0
        self.seed_segments = [
            {
                "id": 1,
                "start": 0.0,
                "end": 3.333,
                "duration": 3.333,
                "segment_type": "speech",
                "decision": "KEEP",
                "reason": "Speech detected with clear transcript",
                "rms_db": -18.0,
                "transcript": "Hello world",
            },
            {
                "id": 2,
                "start": 3.333,
                "end": 6.667,
                "duration": 3.334,
                "segment_type": "silence",
                "decision": "DELETE",
                "reason": "Extended silence with no speech",
                "rms_db": -70.0,
                "transcript": "",
            },
            {
                "id": 3,
                "start": 6.667,
                "end": 10.0,
                "duration": 3.333,
                "segment_type": "uncertain",
                "decision": "REVIEW",
                "reason": "Background audio detected without speech",
                "rms_db": -32.0,
                "transcript": "hmm okay",
            },
        ]

    def tearDown(self) -> None:
        self.tmp_dir_obj.cleanup()

    def test_seconds_to_frame_and_shared_boundaries(self) -> None:
        self.assertEqual(seconds_to_frame(0.0, 30.0), 0)
        self.assertEqual(seconds_to_frame(1.0, 29.97), 30)
        self.assertEqual(seconds_to_frame(10.0, 60.0), 600)

        segments, summary = initialize_timeline(
            self.seed_segments,
            fps=self.fps,
            total_duration=self.total_duration,
        )
        self.assertEqual(len(segments), 3)
        self.assertEqual(segments[0]["start_frame"], 0)
        # Adjacent segments must share exact frame boundaries (zero 1-frame gaps).
        self.assertEqual(segments[1]["start_frame"], segments[0]["end_frame"])
        self.assertEqual(segments[2]["start_frame"], segments[1]["end_frame"])
        self.assertEqual(segments[2]["end_frame"], 300)
        self.assertAlmostEqual(summary["total_duration"], 10.0, places=3)
        self.assertAlmostEqual(summary["estimated_output_duration"], 6.666, places=3)
        self.assertAlmostEqual(summary["time_saved_seconds"], 3.334, places=3)

    def test_split_segment_valid_and_edge_rejection(self) -> None:
        initial, _ = initialize_timeline(self.seed_segments, self.fps, self.total_duration)

        split_segs, summary = split_segment(initial, 1, 1.5, self.fps, self.total_duration)
        self.assertEqual(len(split_segs), 4)
        self.assertEqual(split_segs[0]["end"], 1.5)
        self.assertEqual(split_segs[1]["start"], 1.5)
        self.assertEqual(split_segs[1]["start_frame"], split_segs[0]["end_frame"])
        self.assertTrue(split_segs[0]["user_modified"])
        self.assertTrue(split_segs[1]["user_modified"])
        self.assertEqual(summary["segment_count"], 4)

        # Too close to edge (< 0.1s margin) must raise ValueError.
        with self.assertRaises(ValueError):
            split_segment(initial, 1, 0.05, self.fps, self.total_duration)
        with self.assertRaises(ValueError):
            split_segment(initial, 1, 3.28, self.fps, self.total_duration)

    def test_merge_with_next_concatenates_transcript_and_aligns_frames(self) -> None:
        initial, _ = initialize_timeline(self.seed_segments, self.fps, self.total_duration)

        # Merge segment 2 (DELETE, "") and segment 3 (REVIEW, "hmm okay").
        merged, summary = merge_with_next(initial, 2, self.fps, self.total_duration)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[1]["start"], 3.333)
        self.assertEqual(merged[1]["end"], 10.0)
        self.assertEqual(merged[1]["start_frame"], merged[0]["end_frame"])
        self.assertEqual(merged[1]["decision"], "DELETE")
        self.assertEqual(merged[1]["transcript"], "hmm okay")
        self.assertTrue(merged[1]["user_modified"])
        self.assertEqual(summary["delete_count"], 1)
        self.assertEqual(summary["review_count"], 0)

        with self.assertRaises(ValueError):
            merge_with_next(merged, 2, self.fps, self.total_duration)

    def test_normalize_rejects_overlapping_segments(self) -> None:
        overlapping = [
            {**self.seed_segments[0], "start": 0.0, "end": 4.0},
            {**self.seed_segments[1], "start": 3.5, "end": 6.0},
        ]
        with self.assertRaises(ValueError):
            normalize_and_validate_timeline(overlapping, self.fps, self.total_duration)

    def test_timeline_service_init_save_reload_and_reset(self) -> None:
        projects_dir = self.tmp_dir / "projects"
        db_path = projects_dir / "cutsense.db"
        project_id = "1" * 32
        project_dir = projects_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)

        insert_project(
            {
                "id": project_id,
                "name": "demo",
                "source_filename": "demo.mp4",
                "source_path": "projects/demo/source/demo.mp4",
                "audio_path": "projects/demo/audio.wav",
                "status": "analyzed",
                "metadata": {"duration_seconds": 10.0, "fps": 30.0, "has_audio": True},
                "created_at": "2026-12-29T00:00:00+00:00",
            },
            db_path=db_path,
        )
        upsert_analysis_result(
            payload={
                "project_id": project_id,
                "status": "analyzed",
                "model_size": "tiny",
                "language_requested": "auto",
                "detected_language": "en",
                "language_probability": 0.9,
                "device_used": "cuda",
                "compute_type_used": "int8_float16",
                "fallback_used": False,
                "fallback_reason": None,
                "summary": {"total_duration": 10.0},
                "segments": self.seed_segments,
            },
            updated_at="2026-12-29T00:00:00+00:00",
            db_path=db_path,
        )

        # Initial load derives cleanly from analysis without manual edits.
        initial = get_timeline_for_project(project_id, db_path=db_path)
        self.assertFalse(initial["has_manual_edits"])
        self.assertEqual(initial["segments"][1]["decision"], "DELETE")
        self.assertNotIn("source_path", initial)
        self.assertNotIn("audio_path", initial)

        # Toggle segment 2 DELETE -> KEEP and save.
        edited_segments = [dict(s) for s in initial["segments"]]
        edited_segments[1]["decision"] = "KEEP"
        edited_segments[1]["user_modified"] = True
        saved = save_timeline_for_project(
            project_id,
            edited_segments,
            projects_dir=projects_dir,
            db_path=db_path,
        )
        self.assertTrue(saved["has_manual_edits"])
        self.assertEqual(saved["summary"]["delete_count"], 0)
        self.assertEqual(saved["summary"]["keep_count"], 2)

        decisions_file = project_dir / "timeline_decisions.json"
        self.assertTrue(decisions_file.is_file())
        file_json = json.loads(decisions_file.read_text(encoding="utf-8"))
        self.assertNotIn("source_path", file_json)
        self.assertNotIn("audio_path", file_json)
        self.assertEqual(file_json["segments"][1]["decision"], "KEEP")

        # Reload returns saved override.
        reloaded = get_timeline_for_project(project_id, db_path=db_path)
        self.assertTrue(reloaded["has_manual_edits"])
        self.assertEqual(reloaded["segments"][1]["decision"], "KEEP")

        # Reset removes override JSON + row and restores AI suggestion without touching analysis.
        reset = reset_timeline_for_project(
            project_id,
            projects_dir=projects_dir,
            db_path=db_path,
        )
        self.assertFalse(reset["has_manual_edits"])
        self.assertFalse(decisions_file.exists())
        self.assertEqual(reset["segments"][1]["decision"], "DELETE")
        self.assertIsNotNone(get_analysis_result(project_id, db_path=db_path))

        # Unknown/traversal IDs raise ProjectNotFoundError.
        with self.assertRaises(ProjectNotFoundError):
            get_timeline_for_project("../etc/passwd", db_path=db_path)


if __name__ == "__main__":
    unittest.main()
