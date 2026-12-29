"""
core/unit_voices.py — How each unit sounds: its voice in Gemini Live, Edge, Piper
and Kokoro, plus speed, pitch and a little equaliser.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class UnitVoiceProfile:
    unit_id: str
    gemini_voice: str
    edge_voice: str
    piper_hint: str
    kokoro_voice: str
    rate: float
    pitch_hz: int
    eq_low_shelf_db: float
    eq_presence_db: float
    radio_highpass_hz: int
    timbre_note: str


UNIT_VOICE_PROFILES: dict[str, UnitVoiceProfile] = {
    "hexvert": UnitVoiceProfile(
        unit_id="hexvert",
        gemini_voice="Charon",
        edge_voice="en-US-GuyNeural",
        piper_hint="en_US-lessac-medium",
        kokoro_voice="am_adam",
        rate=1.00,
        pitch_hz=0,
        eq_low_shelf_db=2.0,
        eq_presence_db=1.5,
        radio_highpass_hz=90,
        timbre_note="Balanced and warm",
    ),
    "prism": UnitVoiceProfile(
        unit_id="prism",
        gemini_voice="Aoede",
        edge_voice="en-GB-SoniaNeural",
        piper_hint="en_GB-jenny_dioco-medium",
        kokoro_voice="bf_emma",
        rate=0.98,
        pitch_hz=6,
        eq_low_shelf_db=-1.0,
        eq_presence_db=3.0,
        radio_highpass_hz=120,
        timbre_note="Crisp and analytical",
    ),
    "kiln": UnitVoiceProfile(
        unit_id="kiln",
        gemini_voice="Fenrir",
        edge_voice="en-US-DavisNeural",
        piper_hint="en_US-ryan-high",
        kokoro_voice="am_onyx",
        rate=0.93,
        pitch_hz=-18,
        eq_low_shelf_db=5.0,
        eq_presence_db=1.0,
        radio_highpass_hz=70,
        timbre_note="Deep and resonant",
    ),
    "quill": UnitVoiceProfile(
        unit_id="quill",
        gemini_voice="Kore",
        edge_voice="en-US-AriaNeural",
        piper_hint="en_US-amy-medium",
        kokoro_voice="af_bella",
        rate=0.97,
        pitch_hz=4,
        eq_low_shelf_db=-0.5,
        eq_presence_db=2.5,
        radio_highpass_hz=110,
        timbre_note="Calm and clear",
    ),
    "dart": UnitVoiceProfile(
        unit_id="dart",
        gemini_voice="Puck",
        edge_voice="en-US-AndrewNeural",
        piper_hint="en_US-joe-medium",
        kokoro_voice="am_michael",
        rate=1.10,
        pitch_hz=2,
        eq_low_shelf_db=-2.0,
        eq_presence_db=3.5,
        radio_highpass_hz=140,
        timbre_note="Brisk and sharp",
    ),
    "tempo": UnitVoiceProfile(
        unit_id="tempo",
        gemini_voice="Leda",
        edge_voice="en-GB-RyanNeural",
        piper_hint="en_GB-alan-medium",
        kokoro_voice="bm_george",
        rate=1.02,
        pitch_hz=-2,
        eq_low_shelf_db=0.5,
        eq_presence_db=2.2,
        radio_highpass_hz=100,
        timbre_note="Even and well paced",
    ),
    "anvil": UnitVoiceProfile(
        unit_id="anvil",
        gemini_voice="Orus",
        edge_voice="en-US-ChristopherNeural",
        piper_hint="en_US-danny-low",
        kokoro_voice="am_fenrir",
        rate=0.92,
        pitch_hz=-22,
        eq_low_shelf_db=6.0,
        eq_presence_db=0.5,
        radio_highpass_hz=65,
        timbre_note="Heavy, commanding bass",
    ),
    "loom": UnitVoiceProfile(
        unit_id="loom",
        gemini_voice="Zephyr",
        edge_voice="en-US-JennyNeural",
        piper_hint="en_US-kristin-medium",
        kokoro_voice="af_heart",
        rate=1.01,
        pitch_hz=3,
        eq_low_shelf_db=1.0,
        eq_presence_db=2.0,
        radio_highpass_hz=95,
        timbre_note="Smooth and attentive",
    ),
}


def get_unit_voice(unit_id: Optional[str] = None) -> UnitVoiceProfile:
    tid = str(unit_id or "hexvert").strip().lower()
    return UNIT_VOICE_PROFILES.get(tid, UNIT_VOICE_PROFILES["hexvert"])


__all__ = ["UNIT_VOICE_PROFILES", "UnitVoiceProfile", "get_unit_voice"]
