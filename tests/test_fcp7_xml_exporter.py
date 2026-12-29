"""Unit tests for Phase 7 Premiere Pro FCP7 XML export, JSON backup, and download safety."""

import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.engines.fcp7_xml_exporter import (  # noqa: E402
    fps_to_fcp7_rate,
    generate_fcp7_xml,
    path_to_fcp7_pathurl,
)
from app.models.database import insert_project, upsert_analysis_result  # noqa: E402
from app.services.export_service import (  # noqa: E402
    export_project_json,
    export_project_xml,
)
from app.utils.paths import resolve_export_file_path  # noqa: E402


class Phase7Fcp7XmlExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir_obj = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp_dir_obj.name)

    def tearDown(self) -> None:
        self.tmp_dir_obj.cleanup()

    def test_fps_to_fcp7_rate_mapping(self) -> None:
        self.assertEqual(fps_to_fcp7_rate(23.976), (24, True, None))
        self.assertEqual(fps_to_fcp7_rate(29.97), (30, True, None))
        self.assertEqual(fps_to_fcp7_rate(59.94), (60, True, None))
        self.assertEqual(fps_to_fcp7_rate(30.0), (30, False, None))
        self.assertEqual(fps_to_fcp7_rate(60.0), (60, False, None))
        tb, ntsc, warn = fps_to_fcp7_rate(48.0)
        self.assertEqual((tb, ntsc), (48, False))
        self.assertIsNotNone(warn)

    def test_path_to_fcp7_pathurl_encodes_windows_spaces(self) -> None:
        sample = Path(r"C:\Users\Demo\CutSense AI\my clip (1).mp4")
        url = path_to_fcp7_pathurl(sample)
        self.assertTrue(url.startswith("file://localhost/C%3a/"))
        self.assertIn("CutSense%20AI", url)
        self.assertIn("my%20clip%20%281%29.mp4", url)
        self.assertNotIn("\\", url)

    def test_generate_fcp7_xml_structure_links_master_file_and_markers(self) -> None:
        segments = [
            {
                "id": 1,
                "start": 0.0,
                "end": 2.0,
                "duration": 2.0,
                "start_frame": 0,
                "end_frame": 60,
                "segment_type": "speech",
                "decision": "KEEP",
                "reason": "Speech detected with clear transcript",
                "transcript": "Opening sentence",
            },
            {
                "id": 2,
                "start": 2.0,
                "end": 4.0,
                "duration": 2.0,
                "start_frame": 60,
                "end_frame": 120,
                "segment_type": "silence",
                "decision": "DELETE",
                "reason": "Extended silence with no speech",
                "transcript": "",
            },
            {
                "id": 3,
                "start": 4.0,
                "end": 6.5,
                "duration": 2.5,
                "start_frame": 120,
                "end_frame": 195,
                "segment_type": "uncertain",
                "decision": "REVIEW",
                "reason": "Background audio detected without speech",
                "transcript": "quiet line",
            },
        ]

        xml_text, stats = generate_fcp7_xml(
            sequence_name="Demo Sequence",
            source_file_path=r"C:\Users\Demo\CutSense AI\demo clip.mp4",
            source_filename="demo clip.mp4",
            segments=segments,
            fps=30.0,
            metadata={
                "duration_seconds": 6.5,
                "width": 1920,
                "height": 1080,
                "sample_rate": 48000,
                "channels": 2,
                "is_vfr": True,
            },
        )

        self.assertTrue(xml_text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n'))
        self.assertEqual(stats["clip_count"], 2)
        self.assertEqual(stats["deleted_segment_count"], 1)
        self.assertEqual(stats["review_marker_count"], 1)
        self.assertEqual(stats["sequence_duration_frames"], 135)
        self.assertTrue(stats["is_vfr"])
        self.assertTrue(any("VFR" in w for w in stats["warnings"]))

        root = ET.fromstring(xml_text.split("<!DOCTYPE xmeml>\n", 1)[1])
        self.assertEqual(root.tag, "xmeml")
        self.assertEqual(root.attrib.get("version"), "4")

        # Master <file id="file-1"> must be defined ONCE (with <pathurl>), referenced everywhere else.
        all_files = root.findall(".//file[@id='file-1']")
        full_defs = [f for f in all_files if f.find("pathurl") is not None]
        self.assertEqual(len(full_defs), 1)
        self.assertEqual(len(all_files), 6)  # 2 video clips + 2*2 stereo audio clips

        # Check contiguous integer frames on video track.
        v_clips = root.findall("./sequence/media/video/track/clipitem")
        self.assertEqual(len(v_clips), 2)
        self.assertEqual(
            (v_clips[0].findtext("start"), v_clips[0].findtext("end"), v_clips[0].findtext("in"), v_clips[0].findtext("out")),
            ("0", "60", "0", "60"),
        )
        self.assertEqual(
            (v_clips[1].findtext("start"), v_clips[1].findtext("end"), v_clips[1].findtext("in"), v_clips[1].findtext("out")),
            ("60", "135", "120", "195"),
        )

        # Stereo audio tracks + <link> locking video & both audio tracks.
        a_tracks = root.findall("./sequence/media/audio/track")
        self.assertEqual(len(a_tracks), 2)
        links = v_clips[0].findall("./link")
        self.assertEqual(len(links), 3)
        self.assertEqual(
            [lk.findtext("linkclipref") for lk in links],
            ["clipitem-v-1", "clipitem-a1-1", "clipitem-a2-1"],
        )

        # Sequence-level AND clip-level REVIEW markers.
        seq_markers = root.findall("./sequence/marker")
        self.assertEqual(len(seq_markers), 1)
        self.assertTrue(seq_markers[0].findtext("name", "").startswith("REVIEW:"))
        self.assertEqual(seq_markers[0].findtext("comment"), "quiet line")
        self.assertEqual(seq_markers[0].findtext("in"), "60")
        self.assertEqual(seq_markers[0].findtext("out"), "135")

        clip_markers = v_clips[1].findall("./marker")
        self.assertEqual(len(clip_markers), 1)
        self.assertEqual(clip_markers[0].findtext("in"), "120")
        self.assertEqual(clip_markers[0].findtext("out"), "195")

    def test_all_delete_segments_raise_error(self) -> None:
        only_delete = [
            {
                "id": 1,
                "start": 0.0,
                "end": 2.0,
                "duration": 2.0,
                "start_frame": 0,
                "end_frame": 60,
                "segment_type": "silence",
                "decision": "DELETE",
                "reason": "Silence",
                "transcript": "",
            }
        ]
        with self.assertRaises(ValueError):
            generate_fcp7_xml(
                sequence_name="Empty",
                source_file_path=r"C:\demo.mp4",
                source_filename="demo.mp4",
                segments=only_delete,
                fps=30.0,
                metadata={"duration_seconds": 2.0},
            )

    def test_export_service_xml_json_and_download_traversal_safety(self) -> None:
        projects_dir = self.tmp_dir / "projects"
        exports_dir = self.tmp_dir / "exports"
        db_path = projects_dir / "cutsense.db"
        project_id = "2" * 32
        video_path = projects_dir / project_id / "source" / "sample.mp4"
        video_path.parent.mkdir(parents=True, exist_ok=True)
        video_path.write_bytes(b"fake video bytes")

        insert_project(
            {
                "id": project_id,
                "name": "My Sample Video",
                "source_filename": "sample.mp4",
                "source_path": str(video_path),
                "audio_path": str(projects_dir / project_id / "audio.wav"),
                "status": "analyzed",
                "metadata": {
                    "duration_seconds": 4.0,
                    "width": 1280,
                    "height": 720,
                    "fps": 29.97,
                    "sample_rate": 48000,
                    "channels": 1,
                    "has_audio": True,
                    "is_vfr": False,
                },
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
                "segments": [
                    {
                        "id": 1,
                        "start": 0.0,
                        "end": 2.5,
                        "duration": 2.5,
                        "segment_type": "speech",
                        "decision": "KEEP",
                        "reason": "Clear speech",
                        "rms_db": -16.0,
                        "transcript": "Test clip",
                    },
                    {
                        "id": 2,
                        "start": 2.5,
                        "end": 4.0,
                        "duration": 1.5,
                        "segment_type": "silence",
                        "decision": "DELETE",
                        "reason": "Silence",
                        "rms_db": -75.0,
                        "transcript": "",
                    },
                ],
            },
            updated_at="2026-12-30T00:00:00+00:00",
            db_path=db_path,
        )

        xml_res = export_project_xml(
            project_id,
            projects_dir=projects_dir,
            exports_dir=exports_dir,
            db_path=db_path,
        )
        self.assertEqual(xml_res["export_type"], "fcp7_xml")
        self.assertEqual(xml_res["timebase"], 30)
        self.assertTrue(xml_res["ntsc"])
        self.assertTrue(xml_res["download_url"].startswith(f"/api/projects/{project_id}/exports/"))
        self.assertNotIn(":\\", json.dumps(xml_res))

        resolved_xml = resolve_export_file_path(
            project_id,
            xml_res["filename"],
            exports_dir=exports_dir,
        )
        self.assertIsNotNone(resolved_xml)
        self.assertTrue(resolved_xml.is_file())

        # Traversal attempts must be rejected.
        self.assertIsNone(resolve_export_file_path(project_id, "../secret.xml", exports_dir=exports_dir))
        self.assertIsNone(resolve_export_file_path(project_id, "sub/file.xml", exports_dir=exports_dir))
        self.assertIsNone(resolve_export_file_path(project_id, "notes.txt", exports_dir=exports_dir))

        json_res = export_project_json(
            project_id,
            exports_dir=exports_dir,
            db_path=db_path,
        )
        self.assertEqual(json_res["export_type"], "analysis_json")
        resolved_json = resolve_export_file_path(
            project_id,
            json_res["filename"],
            exports_dir=exports_dir,
        )
        backup = json.loads(resolved_json.read_text(encoding="utf-8"))
        self.assertNotIn("source_path", backup["project"])
        self.assertNotIn("audio_path", backup["project"])


if __name__ == "__main__":
    unittest.main()
