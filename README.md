# CutSense AI

CutSense AI is a Windows-local AI video editing assistant. All media processing runs locally on your machine with no cloud uploads.

## Phase 1 Status

Phase 1 provides the verified local repository layout, a FastAPI backend health endpoint, and a minimal React + Vite frontend that verifies backend connectivity.

## Local Environment

- **Python:** 3.12 (`backend/.venv`)
- **Node.js / npm:** Node v24.22.1 / npm 11.19.1
- **FFmpeg & FFprobe:** 9.1 full build (available on `PATH`)
- **GPU:** NVIDIA GeForce RTX 2050 (4 GB VRAM, driver 617.42, CUDA UMD 13.4)

## Running Locally

### 1. Start the Backend (from `backend/`)

```powershell
Set-Location "C:\Users\Diganata\Desktop\CutSense AI\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Health check endpoint: `http://127.0.0.1:8000/api/health`

### 2. Start the Frontend (from `frontend/`)

```powershell
Set-Location "C:\Users\Diganata\Desktop\CutSense AI\frontend"
npm run dev
```

Frontend dev URL: `http://localhost:5173`

## Building & Linting the Frontend

```powershell
Set-Location "C:\Users\Diganata\Desktop\CutSense AI\frontend"
npm run build
npm run lint
```

## Notes

- Keep media files, project outputs, and model weights local inside `projects/`, `exports/`, and `models/` (all ignored by Git except `.gitkeep`).
- Do not install ML/video packages until their corresponding development phase is approved.
