# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for Hexvert Linux x86_64 standalone release bundle.
Built via: ./build_linux.sh
"""
import subprocess
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve()

datas = []
binaries = []
hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
    "PySide6.QtDBus",
    "sounddevice",
    "cv2",
    "numpy",
    "psutil",
    "PIL",
    "PIL.Image",
    "cryptography",
    "edge_tts",
    "ddgs",
    "requests",
    "httpx",
    "aiohttp",
    "miniaudio",
    "mss",
    "pyperclip",
    "yaml",
    "core.skills",
    "core.skills.models",
    "core.skills.loader",
    "core.skills.registry",
    "core.skills.router",
    "core.skills.runtime",
    "core.skills.creator",
    "core.platform",
    "core.platform.base",
    "core.platform.linux",
    "core.platform_adapter",
    "core.os_launcher",
    "core.permissions",
    "core.privacy",
    "core.fast_commands",
    "core.organizer",
    "core.steps",
    "core.spoken_answer",
    "core.everyday",
    "core.class_notes",
    "core.plain_requests",
    "core.rundown",
    "core.unit_modes",
    "core.unit_optics",
    "core.memory_store",
    "core.adaptive_memory",
    "core.comms_bridge",
    "core.habitat_iot",
    "core.vault_sync",
    "core.companion_bridge",
    "core.gui_pilot",
    "core.git_copilot",
    "core.trigger_engine",
    "core.session_scribe",
    "core.voiceprint",
    "core.dictation",
    "core.unit_voices",
    "core.resilience_tuner",
    "core.notif_radar",
    "core.trace_telemetry",
    "core.unit_chimes",
    "core.audio_loopback",
    "core.suite_tab",
    "core.file_rag",
    "core.task_worker",
    "core.telemetry",
    "core.scheduler",
    "core.search",
    "core.mcp_client",
    "core.tasks.todo_store",
    "core.tasks_ui",
    "core.unit_switcher_ui",
    "core.qol_ui",
    "core.focus_timer",
    "core.notes",
    "core.clipboard_ring",
    "core.briefing",
    "core.diagnostics",
    "core.chat_history",
    "core.screen_context",
    "core.persona_beats",
    "core.self_knowledge",
    "core.presentation_script",
    "core.speech_stack",
    "core.proactive",
    "core.undo",
    "core.undo.ledger",
    "core.context",
    "core.context.persona_router",
    "core.audio",
    "core.audio.ducking_guard",
    "core.tasks",
    "core.tasks.mission_control",
    "core.tools",
    "core.tools.schemas",
    "core.tools.router",
    "core.tools.arduino_tool",
    "core.tools.arduino_sanity",
    "core.tools.retry_loop",
    "core.vision",
    "core.vision.screen_capture",
    "core.vision.point_to_ask",
    "core.vision.selection_overlay",
    "core.qol",
    "core.qol.clipboard_copilot",
    "core.qol.cpu_boost",
    "core.qol.gaming_mode",
    "core.ai_router",
    "core.secrets_store",
    "core.protocols",
    "core.sound_cues",
    "core.subsystem_health",
    "core.context_router",
    "core.env_fingerprint",
    "core.kill_switch",
    "core.terminal_controller",
    "core.live_typer",
    "core.terminal_agent",
    "core.workspace_safety",
    "core.workspace_engine",
    "core.cross_app_bridge",
    "core.camera_manager",
    "core.owner_verifier",
    "core.media_controller",
    "core.presence_monitor",
    "core.memory_engine",
    "core.intent_router",
    "sqlite3",
    "actions.terminal_agent",
    "actions.workspace_tools",
    "docx",
    "pptx",
    "openpyxl",
    "pypdf",
    "pdfplumber",
]

# Bundle non-secret static assets (strictly exclude api_keys.json, certs/, long_term.json)
asset_files = [
    ("config/api_keys.example.json", "config"),
    ("config/hexvert.png", "config"),
    ("config/hexvert.ico", "config"),
    ("config/tux_icon.png", "config"),
    ("config/hand_landmarker.task", "config"),
    ("config/face_detection_yunet_2023mar.onnx", "config"),
    ("config/face_recognition_sface_2021dec.onnx", "config"),
    ("core/prompt.txt", "core"),
    ("face.png", "."),
    ("memory/long_term.base.json", "memory"),
]
for src_rel, dst_rel in asset_files:
    src_path = ROOT / src_rel
    if src_path.exists():
        datas.append((str(src_path), dst_rel))

# Licence (legal/settings.ini says which), privacy notice, software by others
legal_dir = ROOT / "build" / "legal"
subprocess.run([sys.executable, str(ROOT / "scripts" / "legal_files.py"), str(legal_dir)], check=True)
datas.append((str(legal_dir), "legal"))

sounds_dir = ROOT / "config" / "sounds"
if sounds_dir.exists():
    datas.append((str(sounds_dir), "config/sounds"))

for page in sorted((ROOT / "core" / "handbook").glob("*.md")):
    datas.append((str(page), "core/handbook"))

builtin_skills_dir = ROOT / "core" / "skills" / "builtin_skills"
if builtin_skills_dir.exists():
    datas.append((str(builtin_skills_dir), "core/skills/builtin_skills"))

# Collect OpenCV (cv2) binaries, config*.py loaders, and Haar cascade data completely
try:
    cv_datas, cv_bins, cv_hidden = collect_all("cv2")
    datas += cv_datas
    binaries += cv_bins
    hiddenimports += cv_hidden
except Exception:
    pass
try:
    import cv2 as _cv2_hc
    _hc_xml = Path(_cv2_hc.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if _hc_xml.exists():
        datas.append((str(_hc_xml), "cv2/data"))
except Exception:
    pass

# Collect MediaPipe data & submodules
try:
    mp_datas, mp_bins, mp_hidden = collect_all("mediapipe")
    datas += mp_datas
    binaries += mp_bins
    hiddenimports += mp_hidden
except Exception:
    try:
        datas += collect_data_files("mediapipe")
    except Exception:
        pass

# Collect optional pure-Python MPRIS2 D-Bus binding (jeepney) if installed
try:
    hiddenimports += collect_submodules("jeepney")
except Exception:
    pass

# The listener for the wake phrase and its library
_vosk = collect_all("vosk")
datas += _vosk[0]
binaries += _vosk[1]
hiddenimports += _vosk[2]

# Collect internal packages & key runtime packages
for pkg in ("actions", "core", "plugins", "memory", "google.genai", "httpx"):
    try:
        p_datas, p_bins, p_hidden = collect_all(pkg)
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    except Exception:
        hiddenimports += collect_submodules(pkg)

# GPL packages must not end up in the download.
_EXCLUDED_PKGS = ["PyQt6", "PyQt5", "tests", "readline", "pyautogui", "mouseinfo", "pymsgbox"]
try:
    import aiohttp as _aio_chk
    if hasattr(_aio_chk, "ClientConnectorError"):
        p_datas, p_bins, p_hidden = collect_all("aiohttp")
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    else:
        _EXCLUDED_PKGS.append("aiohttp")
except Exception:
    _EXCLUDED_PKGS.append("aiohttp")

for sub_pkg in ("pydantic",):
    try:
        hiddenimports += collect_submodules(sub_pkg)
    except Exception:
        pass

for meta_pkg in ("google-genai", "tqdm", "regex", "requests", "packaging"):
    try:
        datas += copy_metadata(meta_pkg)
    except Exception:
        pass

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=list(dict.fromkeys(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=_EXCLUDED_PKGS,
    noarchive=False,
    optimize=0,
)

# Filter out any accidentally collected secrets or user memory files
_EXCLUDED_DATA = ("api_keys.json", "long_term.json", "config/certs/")
a.datas = [
    entry for entry in a.datas
    if not any(ex in entry[0].replace("\\", "/") for ex in _EXCLUDED_DATA)
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="hexvert",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="x86_64",
    icon=str(ROOT / "config" / "hexvert.png") if (ROOT / "config" / "hexvert.png").exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="hexvert-linux-x86_64",
)
