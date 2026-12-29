"""Unit tests for v1.1 Delete Saved Project (SQLite cascade, disk bounds, API, recovery)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.projects import remove_project
from app.models.database import (
    get_analysis_result,
    get_project,
    get_timeline_state,
    get_vad_result,
    init_db,
    insert_project,
    upsert_analysis_result,
    upsert_timeline_state,
    upsert_vad_result,
)
from app.services.project_service import delete_project_by_id
from app.services.recovery_service import recover_projects_from_disk
from app.utils.paths import generate_project_id


def _seed_full_project(
    *,
    projects_dir: Path,
    exports_dir: Path,
    db_path: Path,
    name: str,
) -> str:
    project_id = generate_project_id()
    project_dir = projects_dir / project_id
    source_dir = project_dir / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    export_dir = exports_dir / project_id
    export_dir.mkdir(parents=True, exist_ok=True)

    source_file = source_dir / f"{name}.mp4"
    source_file.write_bytes(b"fake-video-bytes")
    wav_file = project_dir / "audio.wav"
    wav_file.write_bytes(b"fake-wav-bytes")
    (export_dir / f"{name}_cutsense.xml").write_text("<xmeml/>", encoding="utf-8")
    (export_dir / f"{name}_edited.mp4").write_bytes(b"fake-export-mp4")

    summary = {
        "total_duration": 2.0,
        "speech_duration": 2.0,
        "silence_duration": 0.0,
        "review_duration": 0.0,
        "estimated_output_duration": 2.0,
        "time_saved_seconds": 0.0,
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
        "start_frame": 0,
        "end_frame": 60,
        "segment_type": "speech",
        "decision": "KEEP",
        "ai_decision": "KEEP",
        "reason": "Speech",
        "rms_db": -20.0,
        "transcript": "hello",
        "user_modified": False,
    }
    manifest = {
        "id": project_id,
        "name": name,
        "source_filename": f"{name}.mp4",
        "source_path": str(source_file),
        "audio_path": str(wav_file),
        "status": "analyzed",
        "metadata": {"duration_seconds": 2.0, "fps": 30.0, "has_audio": True},
        "created_at": "2026-12-30T00:00:00+00:00",
    }
    (project_dir / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    (project_dir / "vad_segments.json").write_text(
        json.dumps({"project_id": project_id, "status": "vad_completed", "summary": summary, "segments": [seg]}),
        encoding="utf-8",
    )
    analysis = {
        "project_id": project_id,
        "status": "analyzed",
        "model_size": "tiny",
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
    (project_dir / "analysis.json").write_text(json.dumps(analysis), encoding="utf-8")
    timeline = {
        "project_id": project_id,
        "fps": 30.0,
        "total_duration": 2.0,
        "has_manual_edits": True,
        "summary": summary,
        "segments": [seg],
    }
    (project_dir / "timeline_decisions.json").write_text(json.dumps(timeline), encoding="utf-8")

    insert_project(manifest, db_path=db_path)
    upsert_vad_result(
        project_id=project_id,
        status="vad_completed",
        summary=summary,
        segments=[seg],
        updated_at="2026-12-30T00:00:01+00:00",
        db_path=db_path,
    )
    upsert_analysis_result(
        payload=analysis,
        updated_at="2026-12-30T00:00:02+00:00",
        db_path=db_path,
    )
    upsert_timeline_state(
        payload=timeline,
        updated_at="2026-12-30T00:00:03+00:00",
        db_path=db_path,
    )
    return project_id


class TestProjectDeletion(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir_obj = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp_dir_obj.name)
        self.projects_dir = self.tmp_dir / "projects"
        self.exports_dir = self.tmp_dir / "exports"
        self.db_path = self.projects_dir / "cutsense.db"
        self.projects_dir.mkdir()
        self.exports_dir.mkdir()
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.tmp_dir_obj.cleanup()

    def test_delete_one_project_cascades_preserves_other_and_no_resurrection(self) -> None:
        id1 = _seed_full_project(
            projects_dir=self.projects_dir,
            exports_dir=self.exports_dir,
            db_path=self.db_path,
            name="first",
        )
        id2 = _seed_full_project(
            projects_dir=self.projects_dir,
            exports_dir=self.exports_dir,
            db_path=self.db_path,
            name="second",
        )

        # Sentinel sibling file outside project folders must never be touched.
        sentinel = self.projects_dir / "keep_me.txt"
        sentinel.write_text("do-not-delete", encoding="utf-8")

        deleted = delete_project_by_id(
            id1,
            projects_dir=self.projects_dir,
            exports_dir=self.exports_dir,
            db_path=self.db_path,
        )
        self.assertTrue(deleted)

        # All cascaded SQLite rows for project 1 are gone.
        self.assertIsNone(get_project(id1, db_path=self.db_path))
        self.assertIsNone(get_vad_result(id1, db_path=self.db_path))
        self.assertIsNone(get_analysis_result(id1, db_path=self.db_path))
        self.assertIsNone(get_timeline_state(id1, db_path=self.db_path))

        # Both scoped directories for project 1 are gone.
        self.assertFalse((self.projects_dir / id1).exists())
        self.assertFalse((self.exports_dir / id1).exists())

        # Project 2 and sentinel remain completely intact.
        self.assertIsNotNone(get_project(id2, db_path=self.db_path))
        self.assertIsNotNone(get_vad_result(id2, db_path=self.db_path))
        self.assertIsNotNone(get_analysis_result(id2, db_path=self.db_path))
        self.assertIsNotNone(get_timeline_state(id2, db_path=self.db_path))
        self.assertTrue((self.projects_dir / id2 / "source" / "second.mp4").is_file())
        self.assertTrue((self.exports_dir / id2 / "second_cutsense.xml").is_file())
        self.assertTrue(sentinel.is_file())

        # Disk recovery must NOT resurrect deleted project 1.
        counts = recover_projects_from_disk(projects_dir=self.projects_dir, db_path=self.db_path)
        self.assertEqual(counts["projects_restored"], 0)
        self.assertIsNone(get_project(id1, db_path=self.db_path))

    def test_delete_nonexistent_and_traversal_ids(self) -> None:
        missing_id = "0" * 32
        for bad_id in (missing_id, "../etc/passwd", "..\\windows", "invalid", ""):
            self.assertFalse(
                delete_project_by_id(
                    bad_id,
                    projects_dir=self.projects_dir,
                    exports_dir=self.exports_dir,
                    db_path=self.db_path,
                )
            )
            with self.assertRaises(HTTPException) as ctx:
                remove_project(bad_id)
            self.assertEqual(ctx.exception.status_code, 404)

    def test_api_remove_project_success_and_sanitized_oserror(self) -> None:
        valid_id = generate_project_id()
        with patch("app.api.projects.delete_project_by_id", return_value=True):
            response = remove_project(valid_id)
        self.assertEqual(response, {"deleted": True, "project_id": valid_id})

        with patch(
            "app.api.projects.delete_project_by_id",
            side_effect=PermissionError(r"Access denied: C:\secret\projects\locked.mp4"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                remove_project(valid_id)
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertNotIn(r"C:\secret", str(ctx.exception.detail))
        self.assertNotIn("locked.mp4", str(ctx.exception.detail))


if __name__ == "__main__":
    unittest.main()
