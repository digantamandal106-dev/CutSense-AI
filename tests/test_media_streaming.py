"""Unit tests for Phase 5 local video/audio streaming and HTTP Range support."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.projects import read_project_audio, read_project_video  # noqa: E402
from app.models.database import insert_project  # noqa: E402
from app.utils.paths import resolve_project_media_path  # noqa: E402


async def _invoke_file_response(
    response: FileResponse,
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/stream",
        "raw_path": b"/stream",
        "query_string": b"",
        "headers": headers or [],
    }
    sent: list[dict] = []
    done = asyncio.Event()

    async def receive() -> dict:
        await done.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            done.set()

    await asyncio.wait_for(response(scope, receive, send), timeout=10.0)
    start = next(m for m in sent if m["type"] == "http.response.start")
    resp_headers = {
        k.decode("latin1").lower(): v.decode("latin1")
        for k, v in start.get("headers", [])
    }
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], resp_headers, body


class Phase5MediaStreamingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir_obj = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp_dir_obj.name)
        self.projects_dir = self.tmp_dir / "projects"
        self.db_path = self.projects_dir / "cutsense.db"
        self.project_id = "f" * 32
        self.project_dir = self.projects_dir / self.project_id
        (self.project_dir / "source").mkdir(parents=True, exist_ok=True)

        self.video_bytes = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        self.audio_bytes = b"RIFFxxxxWAVEfmt 0123456789abcdefghijklmnopqrstuvwxyz"
        self.video_path = self.project_dir / "source" / "clip.mp4"
        self.audio_path = self.project_dir / "audio.wav"
        self.video_path.write_bytes(self.video_bytes)
        self.audio_path.write_bytes(self.audio_bytes)

        self.outside_file = self.tmp_dir / "secret.txt"
        self.outside_file.write_bytes(b"should never be served")

        insert_project(
            {
                "id": self.project_id,
                "name": "clip",
                "source_filename": "clip.mp4",
                "source_path": str(self.video_path),
                "audio_path": str(self.audio_path),
                "status": "ready",
                "metadata": {"duration_seconds": 2.0, "has_audio": True},
                "created_at": "2026-12-29T00:00:00+00:00",
            },
            db_path=self.db_path,
        )

    def tearDown(self) -> None:
        self.tmp_dir_obj.cleanup()

    def test_resolve_project_media_path_enforces_boundary(self) -> None:
        self.assertEqual(
            resolve_project_media_path(str(self.video_path), projects_dir=self.projects_dir),
            self.video_path.resolve(),
        )
        # Path outside projects_dir must be rejected.
        self.assertIsNone(
            resolve_project_media_path(str(self.outside_file), projects_dir=self.projects_dir)
        )
        # Traversal attempt must be rejected.
        traversal = str(self.project_dir / ".." / ".." / "secret.txt")
        self.assertIsNone(
            resolve_project_media_path(traversal, projects_dir=self.projects_dir)
        )
        # Missing or empty files return None.
        self.assertIsNone(
            resolve_project_media_path(str(self.project_dir / "missing.wav"), projects_dir=self.projects_dir)
        )
        empty = self.project_dir / "empty.wav"
        empty.write_bytes(b"")
        self.assertIsNone(
            resolve_project_media_path(str(empty), projects_dir=self.projects_dir)
        )

    def test_invalid_or_missing_project_returns_404_without_paths(self) -> None:
        from unittest import mock

        with mock.patch("app.api.projects.PROJECTS_DIR", self.projects_dir), mock.patch(
            "app.api.projects.get_project",
            side_effect=lambda pid: None,
        ):
            for bad_id in ("../etc/passwd", "not-valid", "a" * 32):
                with self.assertRaises(HTTPException) as v_ctx:
                    read_project_video(bad_id)
                self.assertEqual(v_ctx.exception.status_code, 404)
                self.assertNotIn(":\\", str(v_ctx.exception.detail))

                with self.assertRaises(HTTPException) as a_ctx:
                    read_project_audio(bad_id)
                self.assertEqual(a_ctx.exception.status_code, 404)
                self.assertNotIn(":\\", str(a_ctx.exception.detail))

    def test_video_and_audio_stream_full_and_range_206(self) -> None:
        from unittest import mock

        record = {
            "id": self.project_id,
            "source_path": str(self.video_path),
            "audio_path": str(self.audio_path),
        }
        with mock.patch("app.api.projects.PROJECTS_DIR", self.projects_dir), mock.patch(
            "app.api.projects.get_project",
            return_value=record,
        ):
            video_resp = read_project_video(self.project_id)
            audio_resp = read_project_audio(self.project_id)

        self.assertIsInstance(video_resp, FileResponse)
        self.assertIsInstance(audio_resp, FileResponse)
        self.assertEqual(audio_resp.media_type, "audio/wav")

        status_full, headers_full, body_full = asyncio.run(_invoke_file_response(audio_resp))
        self.assertEqual(status_full, 200)
        self.assertEqual(body_full, self.audio_bytes)
        self.assertEqual(headers_full.get("accept-ranges"), "bytes")

        status_r, headers_r, body_r = asyncio.run(
            _invoke_file_response(video_resp, headers=[(b"range", b"bytes=0-15")])
        )
        self.assertEqual(status_r, 206)
        self.assertEqual(body_r, self.video_bytes[:16])
        self.assertEqual(
            headers_r.get("content-range"),
            f"bytes 0-15/{len(self.video_bytes)}",
        )


if __name__ == "__main__":
    unittest.main()
