"""Unit tests for Phase 8 FFmpeg MP4 and WAV rendering engine and export service."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.engines.audio_extractor import probe_video  # noqa: E402
from app.engines.media_exporter import (  # noqa: E402
    render_edited_mp4,
    render_edited_wav,
)
from app.models.database import insert_project, upsert_analysis_result  # noqa: E402
from app.services.export_service import (  # noqa: E402
    export_project_mp4,
    export_project_wav,
)
from app.utils.paths import resolve_export_file_path  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _create_synthetic_mp4(path: Path) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=4:size=320x240:rate=30",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=4",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-shortest",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to create synthetic video: {res.stderr}")


class Phase8VideoExporterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir_obj = tempfile.TemporaryDirectory()
        cls.tmp_dir = Path(cls.tmp_dir_obj.name)
        cls.src_mp4 = cls.tmp_dir / "source_4s.mp4"
        _create_synthetic_mp4(cls.src_mp4)
        cls.src_hash = _sha256(cls.src_mp4)
        cls.segments = [
            {
                "id": 1,
                "start": 0.0,
                "end": 1.5,
                "duration": 1.5,
                "start_frame": 0,
                "end_frame": 45,
                "segment_type": "speech",
                "decision": "KEEP",
                "reason": "Keep start",
            },
            {
                "id": 2,
                "start": 1.5,
                "end": 2.5,
                "duration": 1.0,
                "start_frame": 45,
                "end_frame": 75,
                "segment_type": "silence",
                "decision": "DELETE",
                "reason": "Delete middle",
            },
            {
                "id": 3,
                "start": 2.5,
                "end": 4.0,
                "duration": 1.5,
                "start_frame": 75,
                "end_frame": 120,
                "segment_type": "uncertain",
                "decision": "REVIEW",
                "reason": "Keep review end",
            },
        ]

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_dir_obj.cleanup()

    def test_render_edited_mp4_and_wav_cut_middle_and_cleanup_temp_script(self) -> None:
        with tempfile.TemporaryDirectory() as sandbox:
            out_dir = Path(sandbox)
            mp4_out = out_dir / "edited.mp4"
            wav_out = out_dir / "edited.wav"

            mp4_stats = render_edited_mp4(
                source_path=self.src_mp4,
                output_path=mp4_out,
                segments=self.segments,
                fps=30.0,
                metadata={"is_vfr": False},
            )
            self.assertTrue(mp4_out.is_file())
            self.assertGreater(mp4_stats["file_size_bytes"], 0)
            self.assertEqual(mp4_stats["clip_count"], 2)
            self.assertEqual(mp4_stats["deleted_segment_count"], 1)

            probed = probe_video(mp4_out)
            self.assertEqual(probed["video_codec"], "h264")
            self.assertEqual(probed["audio_codec"], "aac")
            self.assertTrue(probed["has_audio"])
            self.assertAlmostEqual(probed["duration_seconds"], 3.0, delta=0.35)

            wav_stats = render_edited_wav(
                source_path=self.src_mp4,
                output_path=wav_out,
                segments=self.segments,
                fps=30.0,
                metadata={"is_vfr": False},
            )
            self.assertTrue(wav_out.is_file())
            self.assertGreater(wav_stats["file_size_bytes"], 0)
            with wave.open(str(wav_out), "rb") as wf:
                self.assertEqual(wf.getframerate(), 48000)
                self.assertEqual(wf.getsampwidth(), 2)
                wav_dur = wf.getnframes() / wf.getframerate()
                self.assertAlmostEqual(wav_dur, 3.0, delta=0.35)

            # Temporary filtergraph scripts must be cleaned up.
            leftover_scripts = list(out_dir.glob(".cutsense_filter_*.txt"))
            self.assertEqual(leftover_scripts, [])

            # Source media must remain completely untouched.
            self.assertEqual(_sha256(self.src_mp4), self.src_hash)

    def test_all_delete_raises_value_error(self) -> None:
        only_delete = [{**self.segments[1], "decision": "DELETE"}]
        with tempfile.TemporaryDirectory() as sandbox:
            with self.assertRaises(ValueError):
                render_edited_mp4(
                    source_path=self.src_mp4,
                    output_path=Path(sandbox) / "none.mp4",
                    segments=only_delete,
                    fps=30.0,
                    metadata={},
                )
            with self.assertRaises(ValueError):
                render_edited_wav(
                    source_path=self.src_mp4,
                    output_path=Path(sandbox) / "none.wav",
                    segments=only_delete,
                    fps=30.0,
                    metadata={},
                )

    def test_export_service_mp4_wav_strips_paths_and_allows_download_resolve(self) -> None:
        with tempfile.TemporaryDirectory() as sandbox:
            projects_dir = Path(sandbox) / "projects"
            exports_dir = Path(sandbox) / "exports"
            db_path = projects_dir / "cutsense.db"
            project_id = "3" * 32
            src_copy = projects_dir / project_id / "source" / "clip.mp4"
            src_copy.parent.mkdir(parents=True, exist_ok=True)
            src_copy.write_bytes(self.src_mp4.read_bytes())

            insert_project(
                {
                    "id": project_id,
                    "name": "Phase8 Clip",
                    "source_filename": "clip.mp4",
                    "source_path": str(src_copy),
                    "audio_path": str(projects_dir / project_id / "audio.wav"),
                    "status": "analyzed",
                    "metadata": {"duration_seconds": 4.0, "fps": 30.0, "has_audio": True},
                    "created_at": "2026-12-30T00:00:00+00:00",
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
                    "summary": {"total_duration": 4.0},
                    "segments": self.segments,
                },
                updated_at="2026-12-30T00:00:00+00:00",
                db_path=db_path,
            )

            mp4_res = export_project_mp4(
                project_id,
                projects_dir=projects_dir,
                exports_dir=exports_dir,
                db_path=db_path,
            )
            wav_res = export_project_wav(
                project_id,
                projects_dir=projects_dir,
                exports_dir=exports_dir,
                db_path=db_path,
            )

            self.assertEqual(mp4_res["export_type"], "mp4")
            self.assertEqual(wav_res["export_type"], "wav")
            self.assertNotIn(":\\", json.dumps(mp4_res))
            self.assertNotIn(":\\", json.dumps(wav_res))
            self.assertIsNotNone(
                resolve_export_file_path(project_id, mp4_res["filename"], exports_dir=exports_dir)
            )
            self.assertIsNotNone(
                resolve_export_file_path(project_id, wav_res["filename"], exports_dir=exports_dir)
            )


if __name__ == "__main__":
    unittest.main()
