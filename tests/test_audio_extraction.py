"""Unit tests for Phase 2 audio extraction, path safety, and project storage."""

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

from app.engines.audio_extractor import (  # noqa: E402
    AudioExtractionError,
    extract_audio,
    parse_frame_rate,
    probe_video,
)
from app.models.database import get_project  # noqa: E402
from app.services.project_service import (  # noqa: E402
    create_project_from_local_file,
    get_project_by_id,
    get_recent_projects,
)
from app.utils.paths import sanitize_filename, validate_project_id  # noqa: E402


def _generate_synthetic_video(output_path: Path, *, include_audio: bool = True) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=2:size=320x240:rate=25",
    ]
    if include_audio:
        cmd.extend(["-f", "lavfi", "-i", "sine=frequency=440:duration=2"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest"])
    if include_audio:
        cmd.extend(["-c:a", "aac", "-ar", "48000", "-ac", "2"])
    else:
        cmd.append("-an")
    cmd.append(str(output_path))

    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to generate synthetic media {output_path.name}: {result.stderr}"
        )


class Phase2AudioExtractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir_obj = tempfile.TemporaryDirectory()
        cls.tmp_dir = Path(cls.tmp_dir_obj.name)

        cls.mp4_path = cls.tmp_dir / "sample.mp4"
        cls.mkv_path = cls.tmp_dir / "sample.mkv"
        cls.mov_path = cls.tmp_dir / "sample.mov"
        cls.no_audio_path = cls.tmp_dir / "silent_video_only.mp4"
        cls.corrupted_path = cls.tmp_dir / "corrupted.mp4"

        _generate_synthetic_video(cls.mp4_path, include_audio=True)
        _generate_synthetic_video(cls.mkv_path, include_audio=True)
        _generate_synthetic_video(cls.mov_path, include_audio=True)
        _generate_synthetic_video(cls.no_audio_path, include_audio=False)
        cls.corrupted_path.write_bytes(b"this is not a real mp4 file")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_dir_obj.cleanup()

    def test_sanitize_filename_strips_paths_and_rejects_bad_extensions(self) -> None:
        self.assertEqual(sanitize_filename(r"..\..\evil dir\my clip (1).MP4"), "my_clip_1.mp4")
        self.assertEqual(sanitize_filename("../../../tmp/demo video.mkv"), "demo_video.mkv")
        with self.assertRaises(ValueError):
            sanitize_filename("malware.exe")
        with self.assertRaises(ValueError):
            sanitize_filename("notes.txt")
        with self.assertRaises(ValueError):
            sanitize_filename("")

    def test_validate_project_id_blocks_traversal(self) -> None:
        valid_id = "a" * 32
        self.assertEqual(validate_project_id(valid_id), valid_id)
        for bad in ("../etc/passwd", "not-a-uuid", "A" * 32, ""):
            with self.assertRaises(ValueError):
                validate_project_id(bad)

    def test_parse_frame_rate_edge_cases(self) -> None:
        self.assertAlmostEqual(parse_frame_rate("30000/1001"), 29.97002997, places=4)
        self.assertAlmostEqual(parse_frame_rate("24/1"), 24.0, places=4)
        self.assertIsNone(parse_frame_rate("0/0"))
        self.assertIsNone(parse_frame_rate("bad/val"))
        self.assertIsNone(parse_frame_rate(None))

    def test_probe_and_extract_supported_containers(self) -> None:
        for video_path in (self.mp4_path, self.mkv_path, self.mov_path):
            with self.subTest(container=video_path.suffix):
                meta = probe_video(video_path)
                self.assertTrue(meta["has_audio"])
                self.assertGreater(meta["duration_seconds"], 1.5)
                self.assertEqual(meta["width"], 320)
                self.assertEqual(meta["height"], 240)
                self.assertIsNotNone(meta["fps"])
                self.assertFalse(meta["is_vfr"])

                wav_out = self.tmp_dir / f"out_{video_path.stem}_{video_path.suffix[1:]}.wav"
                wav_info = extract_audio(video_path, wav_out)
                self.assertTrue(wav_out.is_file())
                self.assertGreater(wav_out.stat().st_size, 0)
                self.assertEqual(wav_info["wav_sample_rate"], 16000)
                self.assertEqual(wav_info["wav_channels"], 1)

                with wave.open(str(wav_out), "rb") as wf:
                    self.assertEqual(wf.getframerate(), 16000)
                    self.assertEqual(wf.getnchannels(), 1)
                    self.assertEqual(wf.getsampwidth(), 2)
                    self.assertGreater(wf.getnframes(), 16000)

    def test_probe_corrupted_file_raises(self) -> None:
        with self.assertRaises(AudioExtractionError):
            probe_video(self.corrupted_path)

    def test_probe_no_audio_video_raises(self) -> None:
        with self.assertRaises(AudioExtractionError) as ctx:
            probe_video(self.no_audio_path)
        self.assertIn("audio", str(ctx.exception).lower())

    def test_project_service_persists_db_json_and_strips_public_paths(self) -> None:
        with tempfile.TemporaryDirectory() as sandbox:
            projects_dir = Path(sandbox) / "projects"
            db_path = projects_dir / "cutsense.db"

            public = create_project_from_local_file(
                self.mp4_path,
                original_filename=r"C:\Users\Demo\my test clip.mp4",
                projects_dir=projects_dir,
                db_path=db_path,
            )

            # Public payload must NOT expose internal filesystem paths.
            self.assertNotIn("source_path", public)
            self.assertNotIn("audio_path", public)
            self.assertTrue(public["audio_ready"])
            self.assertEqual(public["status"], "ready")
            self.assertEqual(public["source_filename"], "my_test_clip.mp4")

            # Internal SQLite row and project.json MUST keep source_path and audio_path.
            db_row = get_project(public["id"], db_path=db_path)
            self.assertIsNotNone(db_row)
            self.assertIn("source_path", db_row)
            self.assertIn("audio_path", db_row)
            self.assertTrue(Path(db_row["source_path"]).is_file())
            self.assertTrue(Path(db_row["audio_path"]).is_file())

            manifest_path = projects_dir / public["id"] / "project.json"
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["id"], public["id"])
            self.assertIn("source_path", manifest)
            self.assertIn("audio_path", manifest)

            # Listing & fetching return safe public payloads.
            recent = get_recent_projects(db_path=db_path)
            self.assertEqual(len(recent), 1)
            self.assertNotIn("source_path", recent[0])
            self.assertNotIn("audio_path", recent[0])

            fetched = get_project_by_id(public["id"], db_path=db_path)
            self.assertEqual(fetched["id"], public["id"])
            self.assertIsNone(get_project_by_id("../etc/passwd", db_path=db_path))

            # Original file remains untouched.
            self.assertTrue(self.mp4_path.is_file())

    def test_project_service_cleans_up_partial_folder_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as sandbox:
            projects_dir = Path(sandbox) / "projects"
            db_path = projects_dir / "cutsense.db"

            for bad_video in (self.no_audio_path, self.corrupted_path):
                with self.assertRaises(AudioExtractionError):
                    create_project_from_local_file(
                        bad_video,
                        projects_dir=projects_dir,
                        db_path=db_path,
                    )

            remaining_dirs = [p for p in projects_dir.iterdir() if p.is_dir()]
            self.assertEqual(remaining_dirs, [])
            self.assertEqual(get_recent_projects(db_path=db_path), [])


if __name__ == "__main__":
    unittest.main()
