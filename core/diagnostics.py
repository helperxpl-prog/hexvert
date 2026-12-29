"""
core/diagnostics.py — One-Click System Self-Check Panel Backend for Hexvert.

Returns clean ``OK`` / ``WARN`` / ``OFF`` badges plus one-line fix hints for:
  Gemini API key & fallback model, Ollama/local LLM, Camera + MediaPipe,
  Owner Lock, Mic & TTS, Wake Word, hexvert_memory.db, hexvert_tasks.db, File RAG,
  and OS Launcher (`platform.system()`).
"""
from __future__ import annotations

import importlib.util
import platform
from dataclasses import dataclass
from typing import Literal

CheckStatus = Literal["OK", "WARN", "OFF"]


@dataclass(frozen=True)
class DiagnosticCheck:
    name: str
    status: CheckStatus
    detail: str
    fix_hint: str = ""


def _has_mod(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except Exception:
        return False


def run_self_check() -> list[DiagnosticCheck]:
    """Execute a fast, fault-isolated self-check across all Hexvert subsystems."""
    checks: list[DiagnosticCheck] = []

    # 1. Gemini API key & fallback model
    try:
        from memory.config_manager import DEFAULT_GEMINI_MODEL, get_gemini_key
        key = get_gemini_key()
        if key:
            checks.append(DiagnosticCheck("Gemini API", "OK", f"Key set · primary {DEFAULT_GEMINI_MODEL}"))
        else:
            checks.append(DiagnosticCheck("Gemini API", "WARN", "No Gemini key configured", "Add your API key in Settings -> AI Backend."))
    except Exception as exc:
        checks.append(DiagnosticCheck("Gemini API", "WARN", str(exc), "Verify config/api_keys.json."))

    # 2. Ollama / local LLM
    try:
        from core.ai_router import scan_local_llm_servers
        found = scan_local_llm_servers(timeout=0.35)
        if found:
            checks.append(DiagnosticCheck("Local LLM", "OK", f"Detected: {', '.join(found)}"))
        else:
            checks.append(DiagnosticCheck("Local LLM", "OFF", "No local Ollama/LM Studio server running", "Optional: start Ollama for Strict privacy mode."))
    except Exception:
        checks.append(DiagnosticCheck("Local LLM", "OFF", "Not detected", "Optional: start Ollama for local inference."))

    # 3. Camera + MediaPipe
    has_cv2 = _has_mod("cv2")
    has_mp = _has_mod("mediapipe")
    if has_cv2 and has_mp:
        checks.append(DiagnosticCheck("Camera & MediaPipe", "OK", "OpenCV and MediaPipe available"))
    else:
        checks.append(DiagnosticCheck("Camera & MediaPipe", "WARN", f"cv2={has_cv2}, mediapipe={has_mp}", "pip install opencv-contrib-python mediapipe"))

    # 4. Owner Lock
    try:
        from core.owner_verifier import OwnerVerifier
        pv = OwnerVerifier()
        checks.append(DiagnosticCheck("Owner Lock", "OK" if pv.available else "WARN", "Ready" if pv.available else str(pv.reason), "" if pv.available else "Ensure YuNet/SFace ONNX models exist."))
    except Exception as exc:
        checks.append(DiagnosticCheck("Owner Lock", "WARN", str(exc), "Check core/owner_verifier.py and ONNX models."))

    # 5. Mic & TTS
    has_sd = _has_mod("sounddevice")
    checks.append(DiagnosticCheck("Mic & Audio", "OK" if has_sd else "WARN", "sounddevice ready" if has_sd else "sounddevice missing", "" if has_sd else "pip install sounddevice"))

    # 6. Wake Word
    try:
        from core.wake_word import is_ready
        checks.append(DiagnosticCheck("Wake Word", "OK" if is_ready() else "OFF", "openWakeWord ready" if is_ready() else "Not installed/downloaded", "Optional: enable in Settings -> Wake Word."))
    except Exception:
        checks.append(DiagnosticCheck("Wake Word", "OFF", "Unavailable", "Optional: pip install openwakeword."))

    # 7. hexvert_memory.db
    try:
        from core.memory_store import MemoryStore
        cnt = len(MemoryStore().list_all(limit=1000))
        checks.append(DiagnosticCheck("Memory DB", "OK", f"{cnt} saved memories"))
    except Exception as exc:
        checks.append(DiagnosticCheck("Memory DB", "WARN", str(exc), "Check user data folder write permissions."))

    # 8. hexvert_tasks.db
    try:
        from core.tasks.todo_store import get_todo_store
        c = get_todo_store().counts()
        checks.append(DiagnosticCheck("Tasks DB", "OK", f"{c['pending']} pending, {c['overdue']} overdue"))
    except Exception as exc:
        checks.append(DiagnosticCheck("Tasks DB", "WARN", str(exc), "Check user data folder write permissions."))

    # 9. File RAG
    try:
        from core.file_rag import get_file_rag
        get_file_rag()
        checks.append(DiagnosticCheck("File RAG", "OK", "SQLite RAG store ready"))
    except Exception as exc:
        checks.append(DiagnosticCheck("File RAG", "WARN", str(exc), "Check pypdf / write permissions."))

    # 10. OS Launcher
    os_name = platform.system()
    checks.append(DiagnosticCheck("OS Launcher", "OK" if _has_mod("core.os_launcher") else "WARN", f"Active platform: {os_name}"))

    return checks


__all__ = ["DiagnosticCheck", "run_self_check"]
