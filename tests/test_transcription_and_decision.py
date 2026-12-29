"""Unit and smoke tests for Phase 4 Faster-Whisper, fallback, decision engine, and persistence."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.engines.decision_engine import apply_decision_engine  # noqa: E402
from app.engines.transcription_engine import (  # noqa: E402
    WHISPER_MODELS_DIR,
    _register_windows_cuda_dll_paths,
    transcribe_audio,
)
from app.engines.vad_engine import SAMPLE_RATE  # noqa: E402
from app.models.database import get_project, insert_project  # noqa: E402
from app.services.analysis_service import (  # noqa: E402
    get_analysis_for_project,
    run_analysis_for_project,
)
from app.services.vad_service import ProjectNotFoundError  # noqa: E402


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
    sf.write(str(path), samples.astype(np.float32), sample_rate, subtype="PCM_16")


class Phase4DecisionAndTranscriptionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir_obj = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp_dir_obj.name)

    def tearDown(self) -> None:
        self.tmp_dir_obj.cleanup()

    def test_decision_engine_covers_all_five_cases(self) -> None:
        vad_segments = [
            {
                "id": 1,
                "start": 0.0,
                "end": 2.0,
                "duration": 2.0,
                "segment_type": "speech",
                "decision": "KEEP",
                "reason": "Voice activity detected",
                "rms_db": -18.0,
            },
            {
                "id": 2,
                "start": 2.0,
                "end": 4.0,
                "duration": 2.0,
                "segment_type": "speech",
                "decision": "KEEP",
                "reason": "Voice activity detected",
                "rms_db": -25.0,
            },
            {
                "id": 3,
                "start": 4.0,
                "end": 6.0,
                "duration": 2.0,
                "segment_type": "silence",
                "decision": "DELETE",
                "reason": "Extended silence detected",
                "rms_db": -55.0,
            },
            {
                "id": 4,
                "start": 6.0,
                "end": 6.7,
                "duration": 0.7,
                "segment_type": "uncertain",
                "decision": "REVIEW",
                "reason": "Short pause — review before deleting",
                "rms_db": -50.0,
            },
            {
                "id": 5,
                "start": 6.7,
                "end": 8.7,
                "duration": 2.0,
                "segment_type": "uncertain",
                "decision": "REVIEW",
                "reason": "Background audio detected without speech",
                "rms_db": -28.0,
            },
            {
                "id": 6,
                "start": 8.7,
                "end": 11.0,
                "duration": 2.3,
                "segment_type": "silence",
                "decision": "DELETE",
                "reason": "Extended silence detected",
                "rms_db": -80.0,
            },
        ]

        tx_chunks = [
            {
                "start": 0.1,
                "end": 1.9,
                "text": "Hello and welcome",
                "avg_logprob": -0.25,
                "no_speech_prob": 0.05,
            },
            {
                "start": 2.1,
                "end": 3.9,
                "text": "muffled word",
                "avg_logprob": -1.35,  # < -1.0 -> low confidence REVIEW
                "no_speech_prob": 0.2,
            },
            {
                "start": 4.3,
                "end": 5.5,
                "text": "whispered remark",
                "avg_logprob": -0.4,
                "no_speech_prob": 0.1,
            },
        ]

        analyzed, summary = apply_decision_engine(vad_segments, tx_chunks)
        by_id = {s["id"]: s for s in analyzed}

        # 1. Clear speech -> KEEP
        self.assertEqual(by_id[1]["decision"], "KEEP")
        self.assertEqual(by_id[1]["transcript"], "Hello and welcome")
        self.assertEqual(by_id[1]["reason"], "Speech detected with clear transcript")

        # 2. Low-confidence speech -> REVIEW
        self.assertEqual(by_id[2]["decision"], "REVIEW")
        self.assertEqual(
            by_id[2]["reason"],
            "Unclear speech or low transcription confidence — review manually",
        )

        # 3. Quiet speech inside silence -> REVIEW
        self.assertEqual(by_id[3]["decision"], "REVIEW")
        self.assertEqual(by_id[3]["transcript"], "whispered remark")
        self.assertEqual(
            by_id[3]["reason"],
            "Possible quiet speech detected by transcription — review manually",
        )

        # 4. Short pause and ambient audio without transcript -> REVIEW
        self.assertEqual(by_id[4]["decision"], "REVIEW")
        self.assertEqual(by_id[4]["reason"], "Short pause — review before deleting")
        self.assertEqual(by_id[5]["decision"], "REVIEW")
        self.assertEqual(by_id[5]["reason"], "Background audio detected without speech")

        # 5. Confirmed extended quiet silence without transcript -> DELETE
        self.assertEqual(by_id[6]["decision"], "DELETE")
        self.assertEqual(by_id[6]["transcript"], "")
        self.assertEqual(by_id[6]["reason"], "Extended silence with no speech")

        self.assertEqual(summary["keep_count"], 1)
        self.assertEqual(summary["review_count"], 4)
        self.assertEqual(summary["delete_count"], 1)
        self.assertAlmostEqual(summary["speech_duration"], 2.0, places=3)
        self.assertAlmostEqual(summary["silence_duration"], 2.3, places=3)
        self.assertAlmostEqual(summary["review_duration"], 6.7, places=3)
        self.assertAlmostEqual(summary["total_duration"], 11.0, places=3)

    def test_cuda_failure_falls_back_to_cpu_int8(self) -> None:
        wav_path = self.tmp_dir / "fallback.wav"
        _write_wav(wav_path, np.zeros(SAMPLE_RATE * 1, dtype=np.float32))

        calls: list[tuple[str, str]] = []

        def fake_attempt(*, device: str, compute_type: str, **kwargs):
            calls.append((device, compute_type))
            if device == "cuda":
                raise RuntimeError("CUDA out of memory at C:\\secret\\path")
            return {
                "segments": [],
                "detected_language": "en",
                "language_probability": 0.99,
                "model_size": "tiny",
                "device_used": device,
                "compute_type_used": compute_type,
            }

        with mock.patch(
            "app.engines.transcription_engine._run_transcribe_attempt",
            side_effect=fake_attempt,
        ):
            result = transcribe_audio(
                wav_path,
                model_size="tiny",
                language="auto",
                device_preference="auto",
            )

        self.assertEqual(calls, [("cuda", "int8_float16"), ("cpu", "int8")])
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["device_used"], "cpu")
        self.assertEqual(result["compute_type_used"], "int8")
        self.assertIsNotNone(result["fallback_reason"])
        self.assertNotIn("C:\\secret", result["fallback_reason"])

    def test_real_faster_whisper_tiny_cache_and_offline_reload(self) -> None:
        _register_windows_cuda_dll_paths()
        wav_path = self.tmp_dir / "tiny_smoke.wav"
        _write_wav(wav_path, np.zeros(SAMPLE_RATE * 2, dtype=np.float32))

        first = transcribe_audio(
            wav_path,
            model_size="tiny",
            language="auto",
            device_preference="auto",
            download_root=WHISPER_MODELS_DIR,
        )
        self.assertEqual(first["model_size"], "tiny")
        self.assertIn(first["device_used"], ("cuda", "cpu"))
        self.assertTrue(WHISPER_MODELS_DIR.is_dir())

        # Verify strict offline reload works directly with local_files_only=True.
        from faster_whisper import WhisperModel

        offline_model = WhisperModel(
            "tiny",
            device=first["device_used"],
            compute_type=first["compute_type_used"],
            download_root=str(WHISPER_MODELS_DIR),
            local_files_only=True,
        )
        self.assertIsNotNone(offline_model)

    def test_analysis_service_persists_without_leaking_paths(self) -> None:
        projects_dir = self.tmp_dir / "projects"
        db_path = projects_dir / "cutsense.db"
        project_id = "d" * 32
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

        fake_tx = {
            "segments": [],
            "detected_language": "en",
            "language_probability": 0.95,
            "model_size": "tiny",
            "device_used": "cuda",
            "compute_type_used": "int8_float16",
            "fallback_used": False,
            "fallback_reason": None,
        }
        with mock.patch(
            "app.services.analysis_service.transcribe_audio",
            return_value=fake_tx,
        ):
            result = run_analysis_for_project(
                project_id,
                model_size="tiny",
                language="auto",
                device_preference="auto",
                projects_dir=projects_dir,
                db_path=db_path,
            )

        self.assertEqual(result["status"], "analyzed")
        self.assertEqual(result["device_used"], "cuda")
        self.assertNotIn("audio_path", result)
        self.assertNotIn("source_path", result)

        # Auto-ran VAD first, wrote analysis.json, and updated SQLite status.
        self.assertTrue((project_dir / "vad_segments.json").is_file())
        self.assertTrue((project_dir / "analysis.json").is_file())
        saved_json = json.loads((project_dir / "analysis.json").read_text(encoding="utf-8"))
        self.assertNotIn("audio_path", saved_json)
        self.assertNotIn("source_path", saved_json)

        project_row = get_project(project_id, db_path=db_path)
        self.assertEqual(project_row["status"], "analyzed")

        fetched = get_analysis_for_project(project_id, db_path=db_path)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["summary"], result["summary"])

        # Unknown/invalid IDs handled cleanly.
        self.assertIsNone(get_analysis_for_project("../etc/passwd", db_path=db_path))
        with self.assertRaises(ProjectNotFoundError):
            run_analysis_for_project("e" * 32, projects_dir=projects_dir, db_path=db_path)


if __name__ == "__main__":
    unittest.main()
