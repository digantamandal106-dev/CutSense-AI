"""Local Faster-Whisper transcription engine with Windows CUDA 12 DLL setup and CPU fallback."""

import gc
import logging
import os
import re
import site
import sys
import threading
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from app.utils.paths import PROJECT_ROOT

logger = logging.getLogger(__name__)

EXPECTED_SAMPLE_RATE = 16000
WHISPER_MODELS_DIR = PROJECT_ROOT / "models" / "faster-whisper"
ALLOWED_MODELS = frozenset({"tiny", "base", "small", "medium"})
ALLOWED_LANGUAGES = frozenset({"auto", "bn", "en"})
ALLOWED_DEVICES = frozenset({"auto", "cuda", "cpu"})

CUDA_COMPUTE_TYPE = "int8_float16"
CPU_COMPUTE_TYPE = "int8"

_DLL_LOCK = threading.Lock()
_DLL_INITIALIZED = False
_DLL_DIR_HANDLES: list[Any] = []

_MODEL_LOCK = threading.Lock()
_ACTIVE_MODEL_KEY: tuple[str, str, str] | None = None
_ACTIVE_MODEL: Any = None

_WIN_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s'\"]+")


class TranscriptionError(ValueError):
    """Raised when transcription inputs are invalid or local inference fails."""


def _register_windows_cuda_dll_paths() -> list[str]:
    """Register pip-installed NVIDIA CUDA 12 / cuDNN 9 DLL dirs in-process before imports."""
    global _DLL_INITIALIZED
    registered: list[str] = []
    if sys.platform != "win32":
        return registered

    with _DLL_LOCK:
        if _DLL_INITIALIZED:
            return registered

        candidates: list[Path] = []
        roots = [Path(sys.prefix) / "Lib" / "site-packages"]
        try:
            for sp in site.getsitepackages():
                sp_path = Path(sp)
                if sp_path not in roots:
                    roots.append(sp_path)
        except Exception:
            pass

        for root in roots:
            nvidia_dir = root / "nvidia"
            if not nvidia_dir.is_dir():
                continue
            for sub in ("cuda_runtime", "cuda_nvrtc", "cublas", "cudnn"):
                bin_dir = nvidia_dir / sub / "bin"
                if bin_dir.is_dir() and bin_dir not in candidates:
                    candidates.append(bin_dir)

        if candidates:
            existing_path_entries = os.environ.get("PATH", "").split(os.pathsep)
            prepend_entries: list[str] = []
            for bin_dir in candidates:
                dir_str = str(bin_dir)
                registered.append(dir_str)
                if dir_str not in existing_path_entries:
                    prepend_entries.append(dir_str)
                if hasattr(os, "add_dll_directory"):
                    try:
                        handle = os.add_dll_directory(dir_str)
                        _DLL_DIR_HANDLES.append(handle)
                    except OSError as exc:
                        logger.warning("Could not add DLL directory %s: %s", dir_str, exc)

            if prepend_entries:
                os.environ["PATH"] = os.pathsep.join(
                    prepend_entries + [os.environ.get("PATH", "")]
                )

        _DLL_INITIALIZED = True
    return registered


def _sanitize_error_reason(exc: Exception) -> str:
    """Create a concise fallback message without exposing local absolute OS paths."""
    raw = str(exc).strip() or type(exc).__name__
    cleaned = _WIN_PATH_RE.sub("<local-path>", raw)
    if len(cleaned) > 220:
        cleaned = cleaned[:217] + "..."
    return f"{type(exc).__name__}: {cleaned}"


def _is_local_cache_miss(exc: Exception) -> bool:
    """Return True only for missing local model cache errors (never mask CUDA/DLL errors)."""
    exc_name = type(exc).__name__.lower()
    if exc_name in {"localentrynotfounderror", "filenotfounderror"}:
        return True
    msg = str(exc).lower()
    cache_markers = (
        "local_files_only",
        "cannot find the requested files",
        "not found in the local cache",
        "outgoing traffic has been disabled",
        "does not appear to have a file",
        "no such file or directory",
    )
    return any(marker in msg for marker in cache_markers)


def _clear_active_model() -> None:
    global _ACTIVE_MODEL, _ACTIVE_MODEL_KEY
    _ACTIVE_MODEL = None
    _ACTIVE_MODEL_KEY = None
    gc.collect()


def _load_whisper_model(
    model_size: str,
    device: str,
    compute_type: str,
    download_root: Path,
) -> Any:
    """Load a single cached WhisperModel, preferring local_files_only=True first."""
    global _ACTIVE_MODEL, _ACTIVE_MODEL_KEY

    key = (model_size, device, compute_type)
    if _ACTIVE_MODEL is not None and _ACTIVE_MODEL_KEY == key:
        return _ACTIVE_MODEL

    # Release previous model before allocating the next one (protects 4 GB VRAM).
    _clear_active_model()
    download_root.mkdir(parents=True, exist_ok=True)

    _register_windows_cuda_dll_paths()
    from faster_whisper import WhisperModel

    try:
        model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
            download_root=str(download_root),
            local_files_only=True,
        )
    except Exception as exc:
        if not _is_local_cache_miss(exc):
            raise
        logger.info(
            "Whisper model '%s' not cached locally; downloading to models/faster-whisper.",
            model_size,
        )
        model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
            download_root=str(download_root),
            local_files_only=False,
        )

    _ACTIVE_MODEL = model
    _ACTIVE_MODEL_KEY = key
    return model


def _load_audio_for_whisper(wav_path: Path) -> np.ndarray:
    """Read a 16 kHz mono WAV via soundfile to bypass PyAV compatibility issues."""
    try:
        audio, sample_rate = sf.read(str(wav_path), dtype="float32", always_2d=False)
    except Exception as exc:
        raise TranscriptionError(f"Could not read WAV file: {exc}") from exc

    if sample_rate != EXPECTED_SAMPLE_RATE:
        raise TranscriptionError(
            f"Expected {EXPECTED_SAMPLE_RATE} Hz WAV for transcription, got {sample_rate} Hz."
        )
    if audio.ndim != 1:
        raise TranscriptionError("Expected a mono (1-channel) WAV file for transcription.")
    if audio.size == 0:
        raise TranscriptionError("Extracted audio WAV file contains no samples.")

    return np.ascontiguousarray(audio, dtype=np.float32)


def _run_transcribe_attempt(
    *,
    wav_path: Path,
    audio_array: np.ndarray | None = None,
    model_size: str,
    language: str | None,
    device: str,
    compute_type: str,
    download_root: Path,
) -> dict[str, Any]:
    model = _load_whisper_model(model_size, device, compute_type, download_root)
    audio_input = audio_array if audio_array is not None else _load_audio_for_whisper(wav_path)
    # Keep vad_filter=False so Phase 3 Silero VAD stays authoritative and Whisper
    # can still surface quiet speech inside silence/uncertain gaps for review.
    segments_gen, info = model.transcribe(
        audio_input,
        language=language,
        vad_filter=False,
    )
    chunks: list[dict[str, Any]] = []
    for seg in segments_gen:
        chunks.append(
            {
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": (seg.text or "").strip(),
                "avg_logprob": round(float(seg.avg_logprob), 3),
                "no_speech_prob": round(float(seg.no_speech_prob), 3),
            }
        )

    detected_lang = getattr(info, "language", None)
    lang_prob = getattr(info, "language_probability", None)
    return {
        "segments": chunks,
        "detected_language": detected_lang,
        "language_probability": round(float(lang_prob), 3) if lang_prob is not None else None,
        "model_size": model_size,
        "device_used": device,
        "compute_type_used": compute_type,
    }


def transcribe_audio(
    wav_path: Path,
    *,
    model_size: str = "small",
    language: str = "auto",
    device_preference: str = "auto",
    download_root: Path = WHISPER_MODELS_DIR,
) -> dict[str, Any]:
    """Transcribe a 16 kHz mono WAV locally with automatic CUDA -> CPU int8 fallback."""
    if model_size not in ALLOWED_MODELS:
        raise TranscriptionError(
            f"Unsupported model '{model_size}'. Allowed: {', '.join(sorted(ALLOWED_MODELS))}."
        )
    if language not in ALLOWED_LANGUAGES:
        raise TranscriptionError(
            f"Unsupported language '{language}'. Allowed: {', '.join(sorted(ALLOWED_LANGUAGES))}."
        )
    if device_preference not in ALLOWED_DEVICES:
        raise TranscriptionError(
            f"Unsupported device preference '{device_preference}'. "
            f"Allowed: {', '.join(sorted(ALLOWED_DEVICES))}."
        )

    path = Path(wav_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise TranscriptionError("Extracted audio WAV file does not exist or is empty.")

    whisper_language = None if language == "auto" else language
    audio_array = _load_audio_for_whisper(path)

    with _MODEL_LOCK:
        if device_preference in {"auto", "cuda"}:
            try:
                result = _run_transcribe_attempt(
                    wav_path=path,
                    audio_array=audio_array,
                    model_size=model_size,
                    language=whisper_language,
                    device="cuda",
                    compute_type=CUDA_COMPUTE_TYPE,
                    download_root=download_root,
                )
                return {
                    **result,
                    "fallback_used": False,
                    "fallback_reason": None,
                }
            except Exception as exc:
                reason = _sanitize_error_reason(exc)
                logger.warning(
                    "CUDA transcription failed for model '%s' (%s). Falling back to CPU int8.",
                    model_size,
                    reason,
                )
                _clear_active_model()
                result = _run_transcribe_attempt(
                    wav_path=path,
                    audio_array=audio_array,
                    model_size=model_size,
                    language=whisper_language,
                    device="cpu",
                    compute_type=CPU_COMPUTE_TYPE,
                    download_root=download_root,
                )
                return {
                    **result,
                    "fallback_used": True,
                    "fallback_reason": reason,
                }

        result = _run_transcribe_attempt(
            wav_path=path,
            audio_array=audio_array,
            model_size=model_size,
            language=whisper_language,
            device="cpu",
            compute_type=CPU_COMPUTE_TYPE,
            download_root=download_root,
        )
        return {
            **result,
            "fallback_used": False,
            "fallback_reason": None,
        }


def get_cuda_status() -> dict[str, Any]:
    """Return registered Windows CUDA DLL directories and CTranslate2 CUDA device count."""
    dll_dirs = _register_windows_cuda_dll_paths()
    import ctranslate2

    return {
        "dll_dirs_registered": dll_dirs,
        "cuda_device_count": ctranslate2.get_cuda_device_count(),
    }
