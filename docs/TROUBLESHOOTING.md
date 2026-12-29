# Troubleshooting (Windows)

## 1. Python 3.15 vs Python 3.12 Virtual Environment

If multiple Python versions are installed (for example `Python 3.15` as default on `PATH` alongside `Python 3.12`):

- CutSense AI requires **Python 3.12** (or 3.11 fallback) inside `backend\.venv`. Newer pre-release Python versions may lack prebuilt wheels for `onnxruntime`, `torch`, or `ctranslate2`.
- Check installed versions:
  ```powershell
  py -0p
  ```
- Recreate `backend\.venv` explicitly with Python 3.12:
  ```powershell
  py -3.12 -m venv "backend\.venv"
  ```
- **Important:** When installing dependencies manually, install CPU-only `torch` **before** `backend\requirements.txt` so `pip` does not download ~2.5 GB CUDA PyTorch wheels:
  ```powershell
  .\backend\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
  .\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
  ```

## 2. FFmpeg / FFprobe Not Found or Filtergraph Errors

- Verify both tools are on `PATH`:
  ```powershell
  ffmpeg -version
  ffprobe -version
  ```
- If either is missing, install a full Windows build (such as the gyan.dev full build) and add its `bin\` folder to your User or System `PATH`, then open a new terminal.
- **FFmpeg 8/9+ `-/filter_complex` compatibility:** FFmpeg 8/9 removed the legacy `-filter_complex_script` flag. CutSense AI automatically uses `-/filter_complex <script_path>` and falls back to `-filter_complex_script <script_path>` if an older FFmpeg build reports an unrecognized option.
- **Spaces in folder paths:** Always launch CutSense AI using `start_app.bat` / `start_backend.bat` / `start_frontend.bat` or quote paths manually in PowerShell (e.g., `"C:\Users\...\CutSense AI"`).

## 3. CUDA / cuDNN DLL Errors & Automatic CPU Fallback

If you have an NVIDIA GPU (such as RTX 2050, 4 GB VRAM) and see messages such as `cublas64_12.dll is not found` or `CUDA out of memory`:

- CutSense AI automatically registers pip-installed `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` DLL directories in-process before importing `ctranslate2`. You do **not** need to install the full system CUDA Toolkit.
- If CUDA fails at load time or inference time (for example due to an older driver, VRAM exhaustion on `medium`, or missing DLL), CutSense AI automatically falls back to **CPU `int8`** mode and displays a fallback notice in the Analysis panel.
- To avoid VRAM pressure on 4 GB GPUs:
  - Prefer `small` (recommended default), `base`, or `tiny`.
  - Close GPU-heavy apps (games, video editors, local LLMs) while running `medium`.
  - Or select **CPU Only** in the device dropdown.
- Confirm CUDA detection inside `backend\.venv`:
  ```powershell
  Set-Location backend
  .\.venv\Scripts\python.exe -c "from app.engines.transcription_engine import get_cuda_status; print(get_cuda_status())"
  ```

## 4. Variable Frame Rate (VFR) Audio/Video Sync Drift

- Many screen recorders and phones produce VFR videos where `r_frame_rate` and `avg_frame_rate` differ.
- If Premiere Pro XML or exported video drifts out of sync, convert the source video to Constant Frame Rate (CFR) before importing into CutSense AI, for example with FFmpeg:
  ```powershell
  ffmpeg -i input_vfr.mp4 -vsync cfr -r 30 -c:v libx264 -crf 18 -c:a aac -b:a 192k output_cfr.mp4
  ```
  *(On FFmpeg 8/9+, use `-fps_mode cfr` if `-vsync` shows a deprecation notice.)*

## 5. Browser Video Preview Shows Black Screen or No Video

- CutSense AI uses **WaveSurfer.js** playing the extracted 16 kHz mono `audio.wav` as the master clock (with the `<video>` element muted), so **audio waveform playback works even when the browser cannot decode exotic audio codecs** such as `pcm_f32le`.
- If the `<video>` picture itself does not display, the container/video codec (for example certain `.mkv` or H.265/HEVC streams) may not be natively decoded by your browser. Analysis, Premiere Pro XML export, and FFmpeg MP4/WAV export still work normally.

## 6. Port 8000 or Port 5173 Already in Use

Check which process is holding the port:

```powershell
netstat -ano | findstr ":8000"
netstat -ano | findstr ":5173"
```

Stop the existing CutSense AI window or terminate the reported PID only if you know it is safe:

```powershell
taskkill /PID <PID_NUMBER> /F
```

## 7. Missing Projects After Deleting `cutsense.db`

CutSense AI writes JSON backups (`project.json`, `vad_segments.json`, `analysis.json`, `timeline_decisions.json`) inside each `projects/<project_id>/` folder. Restarting the backend automatically invokes `recover_projects_from_disk()` on startup to rebuild missing SQLite rows without overwriting existing database edits.

## 8. Harmless `huggingface_hub` Windows Symlink Notice

When downloading a Faster-Whisper model for the first time into `models/faster-whisper/`, `huggingface_hub` may print a warning about Windows symlinks / Developer Mode. This is harmless; caching and offline reloads (`local_files_only=True`) work normally.

## 9. Offline Model Check

After a model (such as `tiny` or `small`) has been downloaded once into `models/faster-whisper/`, CutSense AI always tries `local_files_only=True` first and runs fully offline without internet access. If you switch to a model size that has never been downloaded while offline, connect once to cache it or switch back to an already-cached model.
