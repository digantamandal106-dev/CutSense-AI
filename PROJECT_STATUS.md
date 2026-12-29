# CutSense AI — Project Status

**Last updated:** 2026-12-29

## Phase Overview

| Phase | Name | Status |
| --- | --- | --- |
| Phase 0 | Research & Environment Verification | Completed |
| Phase 1 | Environment Setup | Completed (manual browser visual check pending) |
| Phase 2 | Audio Extraction | Completed (manual browser UI upload check pending) |

## Verified Local Environment

- **Workspace root:** `C:\Users\Diganata\Desktop\CutSense AI`
- **Python (default on PATH):** `Python 3.15.1` (`C:\Python315\python.exe`) — **not** used for this project
- **Python (project venv):** `Python 3.12.10` (`backend\.venv\Scripts\python.exe`, created via `py -3.12 -m venv backend/.venv`)
- **Node.js:** `v24.22.1`
- **npm:** `11.19.1`
- **FFmpeg / FFprobe:** `9.1-full_build-www.gyan.dev`
- **Git:** `git version 2.56.1.windows.1` (repository initialized; **no commit created**)
- **GPU:** `NVIDIA GeForce RTX 2050` (WDDM, `4096 MiB` VRAM, driver `617.42`, CUDA UMD `13.4`)

## Installed Dependencies

- **Phase 1 Backend (`backend\.venv`):** `fastapi 0.170.3`, `uvicorn[standard] 0.58.0`, `pydantic 2.14.4`, `python-multipart 0.0.37` (plus transitive deps).
- **Phase 1 Frontend (`frontend\node_modules`):** `react ^19.3.1`, `react-dom ^19.3.1`, `vite ^8.4.5` (`v8.4.6`), `@vitejs/plugin-react ^6.3.1`, `eslint ^10.17.0`, `@eslint/js ^10.0.1`, `eslint-plugin-react-hooks ^7.1.1`, `eslint-plugin-react-refresh ^0.5.8`, `globals ^17.15.0`, `@types/react ^19.3.4`, `@types/react-dom ^19.3.0`.
- **Phase 2 New Packages:** **None** (0 Python packages, 0 npm packages).

## Phase 2 Files Created / Modified

### Created
- `backend/app/utils/paths.py` — controlled `pathlib` paths, filename sanitization, allowed video extension check (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`, `.m4v`), UUID project ID validation with traversal boundary check, 1 MB chunked upload streaming with 4 GB max limit, internal-path resolution helpers.
- `backend/app/models/database.py` — stdlib `sqlite3` persistence at `projects/cutsense.db` (`projects` table) with `contextlib.closing(...)` for clean Windows handle closing.
- `backend/app/schemas/project.py` — Pydantic schemas (`VideoMetadata` and safe public `ProjectResponse` omitting `source_path` and `audio_path`).
- `backend/app/engines/audio_extractor.py` — safe `subprocess.run([...], check=False)` wrappers (no `shell=True`) for `ffprobe` metadata/VFR probing and `ffmpeg` 16 kHz mono 16-bit PCM WAV extraction with stdlib `wave` verification.
- `backend/app/services/project_service.py` — local project orchestration, `project.json` + SQLite persistence (storing `source_path` & `audio_path` internally), safe public payload conversion (`audio_ready` boolean), and partial-folder cleanup on failure.
- `backend/app/api/projects.py` — `POST /api/projects/upload` (`201` / `400` / `413` / `500`), `GET /api/projects`, and `GET /api/projects/{project_id}` (`404`).
- `frontend/src/pages/HomePage.jsx` — beginner-friendly Screen 1: header + backend health badge, video picker + **Extract Audio** button with loading/success/error states, extracted metadata panel + VFR warning, and clickable **Recent Projects** list.
- `tests/test_audio_extraction.py` — stdlib `unittest` suite generating synthetic `.mp4`, `.mkv`, `.mov`, video-only `.mp4`, and corrupted `.mp4` in temp dirs.

### Modified
- `backend/app/main.py` — initializes SQLite DB via FastAPI `lifespan` and mounts `projects_router`.
- `frontend/src/services/api.js` — added `listProjects()`, `getProject()`, and `uploadVideo()`.
- `frontend/src/App.jsx` — renders `HomePage`.
- `frontend/src/styles/app.css` — added layout/panel/upload/metadata/VFR/recent-projects styles.
- `PROJECT_STATUS.md` — updated with Phase 2 results.

## Phase 2 Verification Results

- **Backend `unittest` (`backend\.venv\Scripts\python.exe -m unittest discover -s tests -v`):**
  - `Ran 8 tests in 0.834s` — **`OK`** (PASS)
  - Verified `.mp4`, `.mkv`, `.mov` probe & 16 kHz / 1-ch / 16-bit PCM WAV extraction via `wave`.
  - Verified error handling for corrupted file and video-only (no audio) file.
  - Verified SQLite + `project.json` store internal `source_path`/`audio_path`, while public API payload strips them and exposes `audio_ready: true`.
  - Verified partial folder cleanup on failed extraction and path-traversal blocking.
- **Frontend `npm run lint`:** exit code `0` (PASS, 0 errors, 0 warnings).
- **Frontend `npm run build`:** `vite v8.4.6` built in `115ms`, exit code `0` (PASS).
- **Live HTTP smoke checks (restarted backend `task-144` PID `4932`, frontend `task-107`):**
  - `GET /api/health` (`Origin: http://localhost:5173`) → `200`, `ACAO=http://localhost:5173`, `{"status":"ok","app":"CutSense AI","python_version":"3.12.10","ffmpeg_available":true}` (PASS)
  - `GET /api/projects` → `200`, `[]` (PASS)
  - `GET /api/projects/nonexistent` → `404`, `{"detail":"Project not found."}` (PASS)
  - `POST /api/projects/upload` (`notes.txt`) → `400`, `{"detail":"Unsupported video format '.txt'. Allowed: .avi, .m4v, .mkv, .mov, .mp4, .webm."}` (PASS)
  - `POST /api/projects/upload` (`broken.mp4`) → `400`, `{"detail":"Could not read media file. It may be corrupted or unsupported."}` (PASS)
  - `openapi.json` `ProjectResponse` keys → `['id', 'name', 'source_filename', 'audio_ready', 'status', 'metadata', 'created_at']` (`source_path` and `audio_path` NOT exposed) (PASS)
  - `GET http://localhost:5173/` → `200`, `<title>CutSense AI</title>` present (PASS)
  - `projects/` contents → `['.gitkeep', 'cutsense.db']` (no leftover failed folders) (PASS)

## Running Local Servers

- **Backend:** `http://127.0.0.1:8000` (PID `4932`, task `task-144`)
- **Frontend:** `http://localhost:5173/` (Vite `v8.4.6`, task `task-107`)

## Known Issues

- Automated browser visual check could not run earlier because Chrome remote debugging was not active; please test uploading a real short video in your browser at `http://localhost:5173/`.
- `httpx` is intentionally not installed, so `fastapi.testclient.TestClient` was skipped in favor of `project_service` unit tests plus live HTTP smoke checks.
- Unused Vite template files from Phase 1 (`frontend/src/App.css`, `frontend/src/assets/*`) remain untouched until deletion is approved.
- Synthetic end-to-end upload of a *valid* video over HTTP was covered in isolated temp directories via `unittest`, not into the real `projects/cutsense.db`, to avoid leaving test data in your workspace.

## Next Recommended Task

- Open `http://localhost:5173/`, upload a real local video (short `.mp4`/`.mkv`/`.mov`), confirm metadata, VFR warning (if applicable), WAV Ready status, and Recent Projects list update cleanly.
- Share approval and spec when ready for **Phase 3 (Silero VAD)**.
