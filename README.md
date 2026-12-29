# CutSense AI

**100% local, privacy-first Windows AI video editing assistant.**

CutSense AI analyzes long recordings locally on your Windows PC, detects speech vs. silence and uncertain background audio, transcribes speech with Faster-Whisper, lets you review and fine-tune every cut on an interactive waveform timeline, and exports either a **Premiere Pro FCP7 XML (`xmeml` v4)** sequence (verified in Adobe Premiere Pro 26.0) or ready-to-share **MP4 / WAV** renders via FFmpeg.

No cloud uploads. No API keys. No subscriptions.

---

## Key Features

- **100% Local & Private:** Video files, extracted audio, transcripts, SQLite DB, AI models, and exports stay on your machine.
- **CPU-Only Silero VAD (ONNX):** Detects speech, short pauses, background audio, and extended silence using **0 MB GPU VRAM**.
- **Faster-Whisper Transcription with Auto Fallback:** Runs on NVIDIA CUDA 12 (`int8_float16`, optimized for 4 GB VRAM GPUs like RTX 2050) and automatically falls back to CPU (`int8`) on load or inference failure. Supports `auto`, `bn` (Bengali), and `en` (English).
- **Explainable 3-State Decisions:** Every segment is classified as `KEEP` (green), `DELETE` (red), or `REVIEW` (yellow) so quiet speech, short pauses, or background music are flagged rather than blindly deleted.
- **Interactive Waveform Timeline Editor:** Muted `<video>` preview synchronized to WaveSurfer.js v8 (single audio master clock), colored regions, zoom (`10`–`200` px/sec), `K`/`D`/`R` decision toggles, **Split at Playhead**, **Merge with Next**, **Undo/Redo** (`Ctrl+Z` / `Ctrl+Y`, 50 states), and local persistence.
- **Verified Premiere Pro FCP7 XML Export:** Excludes `DELETE` segments, keeps contiguous integer frame placement, links video + audio to a single master `<file id="file-1">`, and adds sequence + clip `<marker>` items for every `REVIEW` clip.
- **Optional Direct FFmpeg Rendering:** Exports edited H.264/AAC `.mp4` and 48 kHz 16-bit PCM `.wav` using temporary filtergraph scripts (FFmpeg 8/9+ `-/filter_complex` with automatic `< 8` fallback).
- **Startup Disk Recovery:** Rebuilds missing SQLite rows automatically from per-project JSON backups (`projects/<id>/*.json`) without overwriting newer edits.

---

## Architecture

```mermaid
flowchart LR
    UI["React + Vite Frontend (localhost:5173)"] -->|"REST + HTTP Range"| API["FastAPI Backend (127.0.0.1:8000)"]
    API --> FF["FFprobe + FFmpeg (16 kHz Mono WAV)"]
    FF --> VAD["Silero VAD (ONNX CPU, 0 MB VRAM)"]
    VAD --> TX["Faster-Whisper (CUDA int8_float16 / CPU int8)"]
    TX --> DEC["Decision Engine (KEEP / DELETE / REVIEW)"]
    DEC --> TL["Timeline Engine (Frame-Accurate Edits)"]
    TL --> XML["FCP7 XML (xmeml v4)"]
    TL --> MP4["FFmpeg MP4 / WAV Render"]
    API --> DB["Local SQLite + JSON Backups"]
```

For full details, security design, and recovery rules, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Technology Stack

- **Backend:** Python 3.12, FastAPI (`0.170.3`), Uvicorn, Pydantic, SQLite (stdlib), `soundfile`
- **AI / ML (Local):** `silero-vad[onnx-cpu]` (`6.3`) + CPU-only `torch`, `faster-whisper` (`1.2.1`) + `nvidia-cublas-cu12` / `nvidia-cudnn-cu12`
- **Media:** FFmpeg & FFprobe (full build, tested on `9.1`)
- **Frontend:** React (`19.3.1`), Vite (`8.4.6`), WaveSurfer.js (`8.1.7`), ESLint (`10.17.0`)

---

## Hardware Notes (4 GB VRAM & CPU-Only)

- **Tested GPU:** NVIDIA GeForce RTX 2050 (`4096 MiB` VRAM, driver `617.42`).
- Silero VAD stays strictly on CPU (`0 MB` VRAM) so all available GPU memory is reserved for Faster-Whisper (`tiny`, `base`, `small` recommended default, `medium`).
- Only one Whisper model is kept in memory/VRAM at a time.
- If no NVIDIA GPU is available — or if CUDA fails at runtime — transcription automatically falls back to CPU `int8`.

---

## Windows Installation

### Prerequisites

- **Python 3.12** (recommended; `py -3.11` fallback supported) with the Windows `py` launcher. *(Avoid pre-release Python such as 3.15.)*
- **Node.js LTS** (includes `npm`).
- **FFmpeg & FFprobe** added to `PATH` (full build, e.g., gyan.dev). Verify with:
  ```powershell
  ffmpeg -version
  ffprobe -version
  ```

### Option A: One-Click Windows Setup

Double-click or run:

```powershell
.\scripts\install_windows.bat
```

This script verifies Python 3.12/3.11, Node.js, and FFmpeg; creates `backend\.venv`; installs **CPU-only PyTorch first** (avoiding ~2.5 GB CUDA PyTorch wheels); installs `backend\requirements.txt`; and runs `npm install` in `frontend\`.

### Option B: Manual Setup

```powershell
# 1. Create Python 3.12 virtual environment
py -3.12 -m venv "backend\.venv"

# 2. Install CPU-only PyTorch FIRST (important!)
.\backend\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu

# 3. Install remaining backend dependencies
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 4. Install frontend dependencies
Set-Location frontend
npm install
Set-Location ..
```

---

## Faster-Whisper Model Caching & Offline Use

- Models are downloaded and cached strictly inside `models/faster-whisper/` (ignored by Git).
- CutSense AI always loads with `local_files_only=True` first so cached models (`tiny`, `base`, `small`, `medium`) run **100% offline** with no network traffic required.
- Only the first run of a model size requires internet access to cache its weights locally.

---

## Running CutSense AI

### One-Click Launcher

Double-click:

```text
start_app.bat
```

This launches the backend (`start_backend.bat` → `http://127.0.0.1:8000`) and frontend (`start_frontend.bat` → `http://localhost:5173`) in separate titled windows and opens your default browser automatically.

### Running Manually (Two PowerShell Terminals)

Open two PowerShell terminals inside your `CutSense AI` folder:

- **Terminal 1 — Backend (`http://127.0.0.1:8000`):**
  ```powershell
  Set-Location backend
  .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  ```
  Health check: `http://127.0.0.1:8000/api/health` *(or run `.\start_backend.bat`)*

- **Terminal 2 — Frontend (`http://localhost:5173`):**
  ```powershell
  Set-Location frontend
  npm run dev -- --host localhost --port 5173
  ```
  *(or run `.\start_frontend.bat`)*

Then open **`http://localhost:5173`** in your browser. Press `Ctrl + C` in either terminal to stop it.

---

## 4-Screen User Guide

1. **Home:** Check the green backend status badge, select a local video (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`, `.m4v`), and click **Extract Audio** to inspect metadata (duration, resolution, FPS, VFR warning) and create a 16 kHz mono WAV.
2. **Analysis:** Run **Voice Detection** (Silero VAD on CPU) or **Full Analysis (VAD + Transcription)** with your chosen Whisper model (`tiny` / `base` / `small` / `medium`), language (`Auto` / `Bengali` / `English`), and device (`Auto` / `CPU Only`).
3. **Timeline Editor:** Click **Open Timeline Editor** to review color-coded waveform regions synced to video preview.
   - `Space` — Play / Pause
   - `K` / `D` / `R` — Mark active segment `KEEP` / `DELETE` / `REVIEW`
   - **Split at Playhead** / **Merge with Next**
   - `Ctrl+Z` / `Ctrl+Y` — Undo / Redo (up to 50 steps)
   - **Save Decisions** / **Reset to AI**
4. **Export:** Click **Export** to generate and download:
   - **Premiere Pro XML (`.xml`)** — see [docs/PREMIERE_PRO_XML_GUIDE.md](docs/PREMIERE_PRO_XML_GUIDE.md)
   - **Analysis Backup (`.json`)**
   - **Edited MP4 (`.mp4`)** — H.264/AAC via FFmpeg
   - **Edited WAV (`.wav`)** — 48 kHz 16-bit PCM via FFmpeg

---

## Screenshots

Add screenshots of the Home, Analysis, Timeline Editor, and Export screens inside `docs/screenshots/` and embed them here.

---

## Testing & Verification

```powershell
# Run full automated backend test suite (Phase 2–9, 40 tests)
.\backend\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Lint and build frontend
Set-Location frontend
npm run lint
npm run build
```

---

## Documentation & Support

- [Architecture & Security](docs/ARCHITECTURE.md)
- [Premiere Pro FCP7 XML Import Guide](docs/PREMIERE_PRO_XML_GUIDE.md)
- [Windows Troubleshooting](docs/TROUBLESHOOTING.md)
- [Project Status & Test Log](PROJECT_STATUS.md)

---

## Known Limitations

- Software `libx264` MP4 re-encoding can take time on long or 4K recordings (using Premiere Pro XML avoids re-encoding).
- Variable Frame Rate (VFR) footage may show sync drift in Premiere Pro; warnings are surfaced automatically — see [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).
- Browser `<video>` preview depends on codecs supported by your browser; audio playback always uses the extracted `audio.wav` through WaveSurfer.js.
- All user data, media, SQLite DBs, exports, and model weights live in `projects/`, `exports/`, and `models/` (all ignored by Git except `.gitkeep`).

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 CutSense AI Contributors / Diganta Mandal.
