"""
core/titan_voices.py — Distinct Per-Titan Voice Identity & Tactical Radio EQ Profiles.

Maps each of the 8 Titanfall 2 chassis to tailored voice parameters across
Gemini Live, Edge-TTS, Piper/Kokoro hints, rate, pitch offset (Hz/semitones),
and subtle tactical radio EQ settings so switching Titans shifts both visuals
AND vocal character.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class TitanVoiceProfile:
    titan_id: str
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


TITAN_VOICE_PROFILES: dict[str, TitanVoiceProfile] = {
    "vanguard": TitanVoiceProfile(
        titan_id="vanguard",
        gemini_voice="Charon",
        edge_voice="en-US-GuyNeural",
        piper_hint="en_US-lessac-medium",
        kokoro_voice="am_adam",
        rate=1.00,
        pitch_hz=0,
        eq_low_shelf_db=2.0,
        eq_presence_db=1.5,
        radio_highpass_hz=90,
        timbre_note="Balanced warm-tactical flagship co-pilot",
    ),
    "ion": TitanVoiceProfile(
        titan_id="ion",
        gemini_voice="Aoede",
        edge_voice="en-GB-SoniaNeural",
        piper_hint="en_GB-jenny_dioco-medium",
        kokoro_voice="bf_emma",
        rate=0.98,
        pitch_hz=6,
        eq_low_shelf_db=-1.0,
        eq_presence_db=3.0,
        radio_highpass_hz=120,
        timbre_note="Crisp analytical precision optics",
    ),
    "scorch": TitanVoiceProfile(
        titan_id="scorch",
        gemini_voice="Fenrir",
        edge_voice="en-US-DavisNeural",
        piper_hint="en_US-ryan-high",
        kokoro_voice="am_onyx",
        rate=0.93,
        pitch_hz=-18,
        eq_low_shelf_db=5.0,
        eq_presence_db=1.0,
        radio_highpass_hz=70,
        timbre_note="Deep resonant heavy thermite chassis",
    ),
    "northstar": TitanVoiceProfile(
        titan_id="northstar",
        gemini_voice="Kore",
        edge_voice="en-US-AriaNeural",
        piper_hint="en_US-amy-medium",
        kokoro_voice="af_bella",
        rate=0.97,
        pitch_hz=4,
        eq_low_shelf_db=-0.5,
        eq_presence_db=2.5,
        radio_highpass_hz=110,
        timbre_note="Calm wide-angle overwatch clarity",
    ),
    "ronin": TitanVoiceProfile(
        titan_id="ronin",
        gemini_voice="Puck",
        edge_voice="en-US-AndrewNeural",
        piper_hint="en_US-joe-medium",
        kokoro_voice="am_michael",
        rate=1.10,
        pitch_hz=2,
        eq_low_shelf_db=-2.0,
        eq_presence_db=3.5,
        radio_highpass_hz=140,
        timbre_note="Brisk razor-sharp minimal-latency delivery",
    ),
    "tone": TitanVoiceProfile(
        titan_id="tone",
        gemini_voice="Leda",
        edge_voice="en-GB-RyanNeural",
        piper_hint="en_GB-alan-medium",
        kokoro_voice="bm_george",
        rate=1.02,
        pitch_hz=-2,
        eq_low_shelf_db=0.5,
        eq_presence_db=2.2,
        radio_highpass_hz=100,
        timbre_note="Even briefing-room radar cadence",
    ),
    "legion": TitanVoiceProfile(
        titan_id="legion",
        gemini_voice="Orus",
        edge_voice="en-US-ChristopherNeural",
        piper_hint="en_US-danny-low",
        kokoro_voice="am_fenrir",
        rate=0.92,
        pitch_hz=-22,
        eq_low_shelf_db=6.0,
        eq_presence_db=0.5,
        radio_highpass_hz=65,
        timbre_note="Heavy commanding sustained-fire bass",
    ),
    "monarch": TitanVoiceProfile(
        titan_id="monarch",
        gemini_voice="Zephyr",
        edge_voice="en-US-JennyNeural",
        piper_hint="en_US-kristin-medium",
        kokoro_voice="af_heart",
        rate=1.01,
        pitch_hz=3,
        eq_low_shelf_db=1.0,
        eq_presence_db=2.0,
        radio_highpass_hz=95,
        timbre_note="Smoothly adaptive Vanguard-MK2 tone",
    ),
}


def get_titan_voice(titan_id: Optional[str] = None) -> TitanVoiceProfile:
    tid = str(titan_id or "vanguard").strip().lower()
    return TITAN_VOICE_PROFILES.get(tid, TITAN_VOICE_PROFILES["vanguard"])


__all__ = ["TITAN_VOICE_PROFILES", "TitanVoiceProfile", "get_titan_voice"]
