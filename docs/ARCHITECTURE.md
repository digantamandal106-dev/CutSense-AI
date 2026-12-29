# CutSense AI Architecture

CutSense AI is a 100% Windows-local AI video editing assistant built around a React + Vite frontend and a FastAPI + Python 3.12 backend. All media files, AI models, SQLite state, and exports stay on the local machine.

## High-Level System Flow

```mermaid
flowchart LR
    User["User (Local Browser)"] --> UI["React + Vite Frontend (localhost:5173)"]
    UI -->|"REST + HTTP Range"| API["FastAPI Backend (127.0.0.1:8000)"]

    subgraph Backend["Backend Processing Pipeline"]
        API --> Extract["Audio Extractor (FFprobe + FFmpeg 16 kHz Mono WAV)"]
        Extract --> VAD["Silero VAD Engine (ONNX CPU, 0 MB VRAM)"]
        VAD --> Whisper["Faster-Whisper Engine (CUDA int8_float16 or CPU int8)"]
        Whisper --> Decision["Decision Engine (KEEP / DELETE / REVIEW)"]
        Decision --> Timeline["Timeline Engine (Integer Frame Math, Split / Merge)"]
        Timeline --> XML["FCP7 XML Exporter (xmeml v4)"]
        Timeline --> Render["Media Exporter (FFmpeg Filtergraph MP4 / WAV)"]
    end

    subgraph Storage["Local Storage (Git-Ignored)"]
        DB["SQLite Database (projects/cutsense.db)"]
        JSON["Project JSON Backups (projects/id/*.json)"]
        Models["Cached Models (models/faster-whisper)"]
        Exports["Exports Folder (exports/id/*)"]
    end

    API --> DB
    API --> JSON
    Whisper --> Models
    XML --> Exports
    Render --> Exports
```

## Frontend Architecture (`frontend/src/`)

- **Screen 1 — Home (`pages/HomePage.jsx`):** Backend health check badge, local video upload (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`, `.m4v`), FFprobe metadata display with VFR warning, recent projects list, Silero VAD trigger, and Full Analysis controls (model size, language, device preference).
- **Screen 2 & 3 — Timeline Editor (`pages/EditorPage.jsx` + `components/TimelineWaveform.jsx`):**
  - Muted `<video>` preview synchronized to **WaveSurfer.js v8** as the single audio and playback clock master (eliminates echo and works even when source video audio uses codecs such as `pcm_f32le`).
  - Colored region overlays for `KEEP` (green), `DELETE` (red), and `REVIEW` (yellow) plus timeline zoom (`10`–`200` px/sec).
  - Manual decision controls (`K`, `D`, `R`), **Split at Playhead**, **Merge with Next**, **Undo / Redo** (`Ctrl+Z` / `Ctrl+Y`, up to 50 history states), `Space` play/pause, Save Decisions, and Reset to AI.
- **Screen 4 — Export (`pages/ExportPage.jsx`):** Generates and downloads Premiere Pro FCP7 XML (`.xml`), analysis backup (`.json`), edited H.264/AAC video (`.mp4`), and edited 48 kHz PCM audio (`.wav`).
- **API Client (`services/api.js`):** Talks exclusively to `http://127.0.0.1:8000` with explicit helpers for project upload, VAD, analysis, timeline persistence, media streaming URLs, and exports.

## Backend Layering (`backend/app/`)

| Layer | Modules | Responsibility |
| --- | --- | --- |
| Entry point | `main.py` | FastAPI app, restricted CORS, `lifespan` calling `init_db()` and `recover_projects_from_disk()`, `GET /api/health` |
| API Routes | `api/projects.py` | Upload, project list/detail, VAD, analysis, media streaming (`Range`/`206`), timeline CRUD/reset, XML/JSON/MP4/WAV exports, safe downloads |
| Services | `services/project_service.py`, `vad_service.py`, `analysis_service.py`, `timeline_service.py`, `export_service.py`, `recovery_service.py` | Orchestration, atomic SQLite + JSON persistence, path stripping, startup recovery |
| Engines | `engines/audio_extractor.py`, `vad_engine.py`, `transcription_engine.py`, `decision_engine.py`, `timeline_engine.py`, `fcp7_xml_exporter.py`, `media_exporter.py` | Pure media, AI, frame-math, XML, and FFmpeg processing |
| Storage | `models/database.py` | SQLite access layer (`PRAGMA foreign_keys = ON`) |
| Schemas | `schemas/project.py`, `segment.py`, `analysis.py`, `timeline.py`, `export.py` | Pydantic validation and safe public response contracts |
| Utilities | `utils/paths.py` | Controlled directories, UUID validation, filename sanitization, chunked upload streaming, boundary checks |

## Persistence & Startup Recovery Design

SQLite (`projects/cutsense.db`) uses four tables with `FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE`:

1. `projects` — source metadata, internal media paths, lifecycle `status` (`ready`, `vad_completed`, `analyzed`).
2. `vad_results` — Phase 3 Silero VAD summary and gapless segments.
3. `analysis_results` — Phase 4 Faster-Whisper metadata (model, language, device, fallback status) and combined segments.
4. `timeline_states` — Phase 6 manual editor overrides (`has_manual_edits`, integer frames, summary, segments).

Each project directory (`projects/<project_id>/`) also stores JSON backups alongside `source/<safe_filename>` and `audio.wav`:

- `project.json`
- `vad_segments.json`
- `analysis.json`
- `timeline_decisions.json`

### Startup Recovery (`recovery_service.py`)

On backend startup, `recover_projects_from_disk()` runs immediately after `init_db()`:

- Scans only valid 32-character lowercase hex UUID folders under `projects/`.
- Validates `project.json` required fields, ID/folder match, and ensures `source_path` / `audio_path` resolve strictly inside `projects/`.
- Restores missing `projects` rows first (respecting foreign keys), then restores missing `vad_results`, `analysis_results`, and `timeline_states` rows.
- **Never overwrites existing SQLite rows**, keeping newer database edits intact.
- Tracks and preserves the highest lifecycle status (`analyzed` > `vad_completed` > `ready`) so restoring an earlier backup never downgrades an already-analyzed project.
- Logs concise warnings and skips unreadable/corrupt/escaping folders without crashing startup or leaking raw OS paths.

## 4 GB VRAM Memory Strategy

CutSense AI is tuned to run comfortably on entry-level NVIDIA GPUs such as the **RTX 2050 (4 GB VRAM)** as well as CPU-only machines:

1. **Silero VAD (`vad_engine.py`):** Runs strictly on **CPU** via `onnxruntime` (`load_silero_vad(onnx=True)`, `torch.set_num_threads(1)`), consuming **0 MB GPU VRAM** and avoiding `torchaudio`/`torchcodec` and ~2.5 GB CUDA PyTorch wheels.
2. **Faster-Whisper (`transcription_engine.py`):** Reserves the full 4 GB VRAM for a single active model at a time:
   - Unloads any previously loaded model and calls `gc.collect()` before loading a new model size/device.
   - Registers pip-installed Windows NVIDIA CUDA 12 / cuDNN 9 DLL directories (`nvidia/cuda_runtime`, `nvidia/cuda_nvrtc`, `nvidia/cublas`, `nvidia/cudnn`) in-process via `os.add_dll_directory()` and prepends them to `PATH` before importing `ctranslate2`/`faster_whisper`.
   - Reads 16 kHz mono WAV files via `soundfile` into a contiguous 1-D `float32` NumPy array (bypassing PyAV version incompatibilities).
   - Uses `device="cuda"` with `compute_type="int8_float16"` when available (`auto` / `cuda`).
   - Automatically catches both load-time and inference-time CUDA failures (DLL issues, OOM, etc.), releases the model, and falls back to `device="cpu"` with `compute_type="int8"`, recording `fallback_used=True` and a path-sanitized `fallback_reason`.
   - Prefers `local_files_only=True` from `models/faster-whisper/` for offline usage after initial caching.

## Security Model

- **Local-only processing:** No media, audio, transcript, or telemetry leaves the machine.
- **Strict CORS:** Restricted exclusively to `http://localhost:5173` and `http://127.0.0.1:5173`.
- **Upload safety:** Streams uploads in 1 MB chunks, enforces a 4 GB local limit, sanitizes filenames across both Windows and POSIX separators, restricts allowed video extensions, and cleans up partial project folders on failure.
- **Path traversal protection:** Validates `project_id` with a strict 32-char lowercase hex UUID regex, enforces export filename allow-lists and extensions (`.xml`, `.json`, `.mp4`, `.wav`), and verifies resolved paths stay strictly inside `projects/` or `exports/` using `Path.is_relative_to()`.
- **No raw OS path leakage:** `source_path` and `audio_path` stay internal to SQLite and `project.json`. Public API responses, JSON analysis backups, error strings, and recovery logs omit or redact absolute filesystem paths (`<local-path>`).
- **Safe subprocess calls:** FFprobe and FFmpeg always run with argument lists (`subprocess.run([...], check=False)`), never `shell=True`.
- **Immutable source files:** Uploaded/copied source videos are never overwritten or deleted during analysis, XML generation, or MP4/WAV rendering.

## FFmpeg Filtergraph Portability

`media_exporter.py` writes multi-cut `trim`/`atrim`/`concat` filtergraphs to a temporary `.cutsense_filter_<uuid>.txt` file inside the export folder (avoiding Windows command-line length limits) and removes it in a `finally:` block:

- Primary flag: `-/filter_complex <script_path>` (FFmpeg 8/9+).
- Automatic fallback: `-filter_complex_script <script_path>` if an older FFmpeg build reports an unrecognized option.
