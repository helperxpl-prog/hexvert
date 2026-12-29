"""
memory/config_manager.py — The settings of Hexvert.

Everything the user can choose is one entry in one JSON file in their settings
folder. Secrets are not in it: those are kept by core.secrets_store, and the
file only notes that one was saved. A value that makes no sense, because
someone edited the file by hand, counts as not set.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from core.paths import enforce_private_file_permissions, ensure_user_config_initialized, get_api_keys_path, get_user_config_dir
from core.secrets_store import get_secret, set_secret

log = logging.getLogger("hexvert.settings")

CONFIG_DIR: Path = get_user_config_dir()
CONFIG_FILE: Path = get_api_keys_path()
_writing = threading.RLock()


# ── The file ─────────────────────────────────────────────────────────────────

def load_api_keys() -> dict:
    """All settings as they are in the file; {} when there is none or it cannot be read."""
    try:
        settings = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.error("The settings file cannot be read: %s", exc)
        return {}
    return settings if isinstance(settings, dict) else {}


def change_settings(**changes: Any) -> None:
    """Store some settings and leave all others alone."""
    with _writing:
        ensure_user_config_initialized()
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        settings = load_api_keys()
        if not settings and CONFIG_FILE.exists() and CONFIG_FILE.stat().st_size > 2:
            os.replace(CONFIG_FILE, CONFIG_FILE.with_suffix(".unreadable.json"))    # never overwrite what might be repaired
        settings.update(changes)
        draft = CONFIG_FILE.with_suffix(".new")
        draft.write_text(json.dumps(settings, indent=4), encoding="utf-8")
        enforce_private_file_permissions(draft)
        os.replace(draft, CONFIG_FILE)      # a power cut leaves the old file or the new one, never half of one


def _group(name: str) -> dict:
    value = load_api_keys().get(name)
    return dict(value) if isinstance(value, dict) else {}


def _yes(value: Any, otherwise: bool = False) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    return otherwise if value is None else bool(value)


def _within(value: Any, low: float, high: float, otherwise: float) -> Any:
    """`value` as the same kind of number as `otherwise`, kept between the two limits."""
    try:
        return type(otherwise)(min(high, max(low, float(value))))
    except (TypeError, ValueError, OverflowError):
        return otherwise


def _words(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


# ── Simple settings: one entry, one value ────────────────────────────────────

def _switch(name: str, otherwise: bool) -> tuple[Callable[[], bool], Callable[[bool], None]]:
    return (lambda: _yes(load_api_keys().get(name), otherwise)), (lambda on: change_settings(**{name: bool(on)}))


def _text(name: str, otherwise: str = "", only: Iterable[str] = ()) -> tuple[Callable[[], str], Callable[[str], None]]:
    def valid(value: Any) -> str:
        value = _words(value)
        return value if value and (not only or value in only) else otherwise
    return (lambda: valid(load_api_keys().get(name))), (lambda value: change_settings(**{name: valid(value)}))


AVAILABLE_VOICES = ["Charon", "Puck", "Kore", "Fenrir", "Aoede"]        # the voices of Gemini Live
DEFAULT_VOICE = AVAILABLE_VOICES[0]
SPEECH_ENGINES = ("gemini_live", "local_auto", "piper", "os_tts", "kokoro", "edgetts", "elevenlabs", "fish_audio")
DEFAULT_KILL_HOTKEY = "Ctrl+Shift+X"

get_voice, save_voice = _text("voice_name", DEFAULT_VOICE, AVAILABLE_VOICES)
get_tts_engine, save_tts_engine = _text("tts_engine", SPEECH_ENGINES[0], SPEECH_ENGINES)
get_input_device, save_input_device = _text("input_device")         # "" is the microphone the system uses
get_output_device, save_output_device = _text("output_device")
get_piper_model_path, save_piper_model_path = _text("piper_model_path")
get_assistant_name, _ = _text("assistant_name", "Hexvert")
get_user_name, _ = _text("user_name")
get_media_resolution, _ = _text("media_resolution", "medium", ("default", "low", "medium", "high"))    # detail of pictures shown to the model

get_wake_word_enabled, save_wake_word_enabled = _switch("wake_word_enabled", False)
get_push_to_talk_enabled, save_push_to_talk_enabled = _switch("push_to_talk_enabled", False)
get_barge_in_enabled, save_barge_in_enabled = _switch("barge_in_enabled", False)        # needs headphones
get_voice_output_enabled, save_voice_output_enabled = _switch("voice_output_enabled", False)
get_sound_cues_enabled, save_sound_cues_enabled = _switch("sound_cues_enabled", True)
get_update_check_enabled, save_update_check_enabled = _switch("update_check_enabled", True)
get_brief_enabled, save_brief_enabled = _switch("morning_brief_enabled", True)
get_last_brief, save_last_brief = _text("last_morning_brief")        # the day it was given last, such as 2026-12-29
get_owner_lock_enabled, save_owner_lock_enabled = _switch("owner_lock_enabled", True)   # gestures only from the first face
get_thinking_enabled, _ = _switch("thinking_enabled", False)        # thinking first makes spoken answers late
get_proactive_audio_enabled, _ = _switch("proactive_audio", True)   # the model may ignore talk that is not meant for it


def get_camera_index() -> int:
    return _within(load_api_keys().get("camera_index"), 0, 99, 0)


def save_camera_index(index: int) -> None:
    change_settings(camera_index=int(index))


def get_global_hotkey() -> str:
    from core.hotkey import DEFAULT_GLOBAL_HOTKEY
    return _words(load_api_keys().get("global_hotkey")) or DEFAULT_GLOBAL_HOTKEY


def save_global_hotkey(chord: str) -> None:
    from core.hotkey import DEFAULT_GLOBAL_HOTKEY
    change_settings(global_hotkey=_words(chord) or DEFAULT_GLOBAL_HOTKEY)


def get_workspace_output_dir() -> Path:
    """Where projects and documents are made: the folder the user chose, if it can be used."""
    chosen = _words(load_api_keys().get("workspace_output_dir"))
    if chosen:
        try:
            path = Path(chosen).expanduser()
            path.mkdir(parents=True, exist_ok=True)
            return path
        except OSError as exc:
            log.warning("The chosen workspace folder cannot be used: %s", exc)
    from core.paths import get_default_workspace_dir
    return get_default_workspace_dir()


def save_workspace_output_dir(path_str: str) -> None:
    change_settings(workspace_output_dir=_words(path_str))


# ── Keys ─────────────────────────────────────────────────────────────────────

def clean_key(key: Any) -> str:
    """A pasted key often brings quotes or a line break along."""
    return "".join(str(key or "").split()).strip("\"'")


def _key(name: str, variable: str = "") -> str:
    """From the secrets store; else one that an old version left in the file, which is moved; else from the environment."""
    stored = get_secret(name)
    if stored:
        return stored
    in_file = _words(load_api_keys().get(name))
    if in_file:
        try:
            set_secret(name, in_file)
            change_settings(**{name: "", f"{name}_stored": True})
        except OSError as exc:
            log.warning("A key could not be moved out of the settings file: %s", exc)
        return in_file
    return os.environ.get(variable, "").strip() if variable else ""


def _forget_old_client() -> None:
    from core import gemini
    gemini.invalidate_cache()


def get_gemini_key() -> Optional[str]:
    return _key("gemini_api_key", "GEMINI_API_KEY") or None


def save_api_keys(gemini_api_key: str) -> None:
    key = clean_key(gemini_api_key)
    set_secret("gemini_api_key", key)
    change_settings(gemini_api_key="", gemini_key_stored=bool(key), gemini_api_key_stored=bool(key))
    _forget_old_client()


def get_elevenlabs_config() -> dict:
    settings = load_api_keys()
    return {"api_key": _key("elevenlabs_api_key", "ELEVENLABS_API_KEY"),
            "voice_id": settings.get("elevenlabs_voice_id") or settings.get("tts_voice") or "pNInz6obpgDQGcFmaJgB"}


def save_elevenlabs_config(api_key: str, voice_id: str) -> None:
    set_secret("elevenlabs_api_key", clean_key(api_key))
    change_settings(elevenlabs_api_key="", elevenlabs_voice_id=_words(voice_id))


def get_fish_audio_config() -> dict:
    return {"api_key": _key("fish_audio_api_key", "FISH_AUDIO_API_KEY"), "voice_id": load_api_keys().get("fish_voice_id") or ""}


def save_fish_audio_config(api_key: str, voice_id: str) -> None:
    set_secret("fish_audio_api_key", clean_key(api_key))
    change_settings(fish_audio_api_key="", fish_voice_id=_words(voice_id))


# ── The language model ───────────────────────────────────────────────────────

DEFAULT_GEMINI_MODEL = "gemini-helium"
GEMINI_MODEL_PRESETS = (DEFAULT_GEMINI_MODEL, "gemini-3.5-flash-lite", "gemini-3.8-flash")
_FORMER_DEFAULTS = {            # what earlier versions wrote into the file by themselves
    "gemini": ("gemini-3-flash-preview", "gemini-4-argon", "gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-1.5-flash",
               "gemini-flash-latest"),
    "openrouter": ("google/gemini-2.5-flash",),
}


def _provider(label: str, base_url: str, model: str = "", env_var: str = "", secret_key: str = "") -> dict[str, str]:
    return {"label": label, "base_url": base_url, "model": model, "env_var": env_var, "secret_key": secret_key}


PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "gemini": _provider("Google Gemini", "", DEFAULT_GEMINI_MODEL, "GEMINI_API_KEY", "gemini_api_key"),
    "ollama": _provider("Ollama (Local)", "http://localhost:11434", "llama3.2"),
    "lmstudio": _provider("LM Studio (Local)", "http://localhost:1234"),
    "groq": _provider("Groq Cloud", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile", "GROQ_API_KEY", "groq_api_key"),
    "openrouter": _provider("OpenRouter", "https://openrouter.ai/api/v1", f"google/{DEFAULT_GEMINI_MODEL}", "OPENROUTER_API_KEY",
                            "openrouter_api_key"),
    "openai_compatible": _provider("OpenAI-Compatible", "http://localhost:1234/v1", "", "OPENAI_API_KEY", "openai_api_key"),
}
AI_PROVIDERS = tuple(PROVIDER_DEFAULTS)
_OWN_SERVER = ("ollama", "lmstudio", "openai_compatible")


def migrate_default_gemini_model(cfg: Optional[dict] = None) -> tuple[dict, bool]:
    """(settings, changed). A model that was once our default becomes today's; one the user picked stays."""
    settings = dict(cfg) if isinstance(cfg, dict) else load_api_keys()
    provider = _words(settings.get("ai_provider")).lower()
    provider = "gemini" if provider in ("", "auto") else provider
    if _words(settings.get("ai_model")) not in _FORMER_DEFAULTS.get(provider, ()):
        return settings, False
    settings["ai_model"] = PROVIDER_DEFAULTS[provider]["model"]
    if cfg is None:
        change_settings(ai_model=settings["ai_model"])
    return settings, True


def get_provider_api_key(provider: str) -> str:
    about = PROVIDER_DEFAULTS.get(_words(provider).lower() or "gemini", {})
    return _key(about["secret_key"], about["env_var"]) if about.get("secret_key") else ""


def get_ai_config() -> dict:
    settings, changed = migrate_default_gemini_model(load_api_keys())
    if changed:
        change_settings(ai_model=settings["ai_model"])
    gemini_key = get_gemini_key() or ""
    provider = _words(settings.get("ai_provider")).lower()
    if provider in ("", "auto") and not gemini_key:         # versions before the provider list had only llm_provider
        provider = {"ollama": "ollama", "lmstudio": "lmstudio", "openai": "openai_compatible"}.get(
            _words(settings.get("llm_provider")).lower(), "gemini")
    provider = provider if provider in PROVIDER_DEFAULTS else "gemini"
    usual = PROVIDER_DEFAULTS[provider]
    return {
        "provider": provider,
        "model": str(settings.get("ai_model") or settings.get("llm_model") or usual["model"]).strip(),
        "base_url": str(settings.get("ai_base_url") or settings.get("llm_url") or usual["base_url"]).strip().rstrip("/"),
        "api_key": get_provider_api_key(provider),
        "gemini_api_key": gemini_key,
        "live_voice_enabled": _yes(settings.get("gemini_live_enabled"), provider == "gemini"),
    }


def save_ai_config(provider: str, model: str = "", base_url: str = "", api_key: Optional[str] = None,
                   live_voice_enabled: Optional[bool] = None) -> None:
    """`api_key` None leaves the stored key as it is; "" removes it."""
    provider = _words(provider).lower()
    provider = provider if provider in PROVIDER_DEFAULTS else "gemini"
    usual = PROVIDER_DEFAULTS[provider]
    changes: dict[str, Any] = {"ai_provider": provider, "ai_model": _words(model) or usual["model"],
                               "ai_base_url": (_words(base_url) or usual["base_url"]).rstrip("/")}
    secret = usual["secret_key"]
    if secret and api_key is not None:
        key = clean_key(api_key)
        set_secret(secret, key)
        changes[f"{secret}_stored"] = bool(key)
        if provider == "gemini":
            changes["gemini_key_stored"] = bool(key)
            _forget_old_client()
    if live_voice_enabled is not None:
        changes["gemini_live_enabled"] = bool(live_voice_enabled)
    if provider in _OWN_SERVER:             # still read by parts that only know their own server
        changes.update(llm_provider="ollama" if provider == "ollama" else "openai",
                       llm_url=changes["ai_base_url"], llm_model=changes["ai_model"])
    change_settings(**changes)


def is_configured() -> bool:
    """Whether there is a model to talk to, so that the first-start window is not needed."""
    settings = load_api_keys()
    provider = _words(settings.get("ai_provider")).lower()
    if provider in ("ollama", "lmstudio"):
        return bool(settings.get("ai_model") or settings.get("ai_base_url"))
    address = _words(settings.get("ai_base_url"))
    if provider == "openai_compatible" and address and not address.startswith("https://api.openai.com"):
        return True                         # an own server usually needs no key
    return bool(get_provider_api_key(provider if provider in PROVIDER_DEFAULTS else "gemini"))


# ── Groups of settings ───────────────────────────────────────────────────────

def get_turn_tuning() -> dict:
    """When the server takes the user's turn as finished. Off unless switched on in the file: a pause that is
    too short cuts sentences in two, and the answer then comes one sentence late."""
    chosen = _group("turn_tuning")
    return {"enabled": _yes(chosen.get("enabled")),
            "silence_ms": _within(chosen.get("silence_ms"), 200, 3000, 950),
            "prefix_ms": _within(chosen.get("prefix_ms"), 0, 1000, 180),
            "end_sensitivity": str(chosen.get("end_sensitivity") or "default").lower(),
            "start_sensitivity": str(chosen.get("start_sensitivity") or "default").lower()}


def get_plugin_enabled(plugin_name: str) -> bool:
    return _yes(_group("plugins_enabled").get(plugin_name), True)


def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    with _writing:
        change_settings(plugins_enabled={**_group("plugins_enabled"), plugin_name: bool(enabled)})


def get_plugin_config(namespace: str) -> dict:
    values = _group("plugin_config").get(namespace)
    return dict(values) if isinstance(values, dict) else {}


def save_plugin_config(namespace: str, values: dict) -> None:
    """Changes the given values of one plugin; its others stay."""
    with _writing:
        change_settings(plugin_config={**_group("plugin_config"), namespace: {**get_plugin_config(namespace), **values}})


def get_protocol_mode() -> int:
    return 2 if _within(load_api_keys().get("protocol_mode"), 1, 2, 1) == 2 else 1


def save_protocol_mode(mode: int) -> None:
    change_settings(protocol_mode=2 if int(mode) == 2 else 1)


def _protocol(chosen: dict) -> dict:
    apps = chosen.get("protocol2_apps")
    return {
        "protocol2_apps": [str(app).strip() for app in apps if str(app).strip()] if isinstance(apps, list) else [],
        "pomodoro_work_min": _within(chosen.get("pomodoro_work_min"), 1, 180, 25),
        "pomodoro_break_min": _within(chosen.get("pomodoro_break_min"), 1, 60, 5),
        "protocol2_enable_dnd": _yes(chosen.get("protocol2_enable_dnd"), True),
        "protocol3_cpu_temp_c": _within(chosen.get("protocol3_cpu_temp_c"), 0, 150, 85.0),
        "protocol3_ram_pct": _within(chosen.get("protocol3_ram_pct"), 0, 100, 88.0),
        "protocol3_runaway_cpu_pct": _within(chosen.get("protocol3_runaway_cpu_pct"), 0, 100, 85.0),
        "protocol3_battery_low_pct": _within(chosen.get("protocol3_battery_low_pct"), 0, 100, 15.0),
        "protocol3_break_min": _within(chosen.get("protocol3_break_min"), 10, 240, 60),
    }


def get_protocol_config() -> dict:
    return _protocol(_group("protocol_config"))


def save_protocol_config(values: dict) -> None:
    change_settings(protocol_config=_protocol({**get_protocol_config(), **(values or {})}))


def _terminal(chosen: dict) -> dict:
    fastest = _within(chosen.get("char_delay_min_ms"), 5, 200, 15)
    enter = _words(chosen.get("tier2_enter_mode")).lower()
    return {
        "preferred_terminal": _words(chosen.get("preferred_terminal")),
        "char_delay_min_ms": fastest,
        "char_delay_max_ms": max(fastest, _within(chosen.get("char_delay_max_ms"), 5, 250, 25)),
        "tier2_enter_mode": enter if enter in ("hold", "countdown") else "hold",
        "countdown_seconds": _within(chosen.get("countdown_seconds"), 1, 10, 2.0),
        "kill_hotkey": _words(chosen.get("kill_hotkey")) or DEFAULT_KILL_HOTKEY,
        "capture_settle_ms": _within(chosen.get("capture_settle_ms"), 80, 1000, 220),
        "code_safe_indent": _yes(chosen.get("code_safe_indent")),
        "max_retries": _within(chosen.get("max_retries"), 1, 5, 3),
    }


def get_terminal_config() -> dict:
    return _terminal(_group("terminal_config"))


def save_terminal_config(values: dict) -> None:
    change_settings(terminal_config=_terminal({**get_terminal_config(), **(values if isinstance(values, dict) else {})}))
