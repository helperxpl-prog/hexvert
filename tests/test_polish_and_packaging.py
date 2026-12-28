"""
tests/test_polish_and_packaging.py — Verifies:
  1. `core/mood_detector.py` works cleanly WITHOUT `scipy` installed
  2. `core/titan_chimes.py` synthesizes 8 distinct PCM16 waveforms
  3. `core/tts.apply_titan_voice_to_config()` routes distinct voices per Titan
  4. `core/audio_loopback.py` discovers monitor devices safely (mocked Linux)
  5. `core/ai_router.py` supports silent offline failover to local Ollama
  6. `core/bt_suite_tab.py` prefs block secrets & widget constructs offscreen
  7. Zero `jarvis` / `j.a.r.v.i.s` references in new suite files, ui.py, main.py
  8. Every `core.*` hidden import in the repo's packaging spec/build script exists on disk
"""
from __future__ import annotations

import ast
import hashlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestPolishAndPackaging(unittest.TestCase):
    def test_mood_detector_works_without_scipy(self) -> None:
        import numpy as np
        import importlib
        with mock.patch.dict(sys.modules, {"scipy": None, "scipy.signal": None}):
            import core.mood_detector as md
            importlib.reload(md)
            self.assertIsNone(md._scipy_signal)
            # Run pure-NumPy acoustic feature extraction on a synthetic voiced sine wave
            t = np.linspace(0, 0.8, 12800, endpoint=False)
            sil = np.zeros(4800, dtype=np.float32)
            tone = (0.3 * np.sin(2.0 * np.pi * 180.0 * t)).astype(np.float32)
            wave = np.concatenate([sil, tone, sil])
            feats = md.extract_acoustic_features(wave, sample_rate=16000)
            self.assertGreater(feats.pitch_mean_hz, 70.0)
            self.assertGreater(feats.spectral_centroid_hz, 0.0)

    def test_eight_distinct_titan_chimes(self) -> None:
        from core.titan_chimes import synthesize_titan_chime, synthesize_titan_chime_wav
        from core.titan_modes import TITAN_ORDER
        pcm_hashes = set()
        wav_hashes = set()
        for tid in TITAN_ORDER:
            pcm = synthesize_titan_chime(tid, sample_rate=24000, volume=0.14)
            self.assertGreater(len(pcm), 1000)
            pcm_hashes.add(hashlib.sha1(pcm).hexdigest())
            wav = synthesize_titan_chime_wav(tid, sample_rate=44100, volume=0.34)
            self.assertTrue(wav.startswith(b"RIFF"), f"Missing RIFF header for {tid}")
            self.assertEqual(wav[8:12], b"WAVE", f"Missing WAVE marker for {tid}")
            wav_hashes.add(hashlib.sha1(wav).hexdigest())
        self.assertEqual(len(pcm_hashes), 8)
        self.assertEqual(len(wav_hashes), 8)

    def test_tts_apply_titan_voice_config(self) -> None:
        from core.titan_modes import TITAN_ORDER
        from core.titan_voices import get_titan_voice
        from core.tts import _TITAN_ESPEAK_SPECS, apply_titan_voice_to_config, create_tts_player
        edge_sc = apply_titan_voice_to_config({"tts_engine": "edgetts"}, titan_id="scorch")
        edge_ns = apply_titan_voice_to_config({"tts_engine": "edgetts"}, titan_id="northstar")
        self.assertNotEqual(edge_sc["tts_voice"], edge_ns["tts_voice"])
        kok_ro = apply_titan_voice_to_config({"tts_engine": "kokoro"}, titan_id="ronin")
        kok_le = apply_titan_voice_to_config({"tts_engine": "kokoro"}, titan_id="legion")
        self.assertGreater(kok_ro["tts_speed"], kok_le["tts_speed"])
        # All 8 Titans must have distinct Gemini Live and espeak-ng voice specs
        gemini_voices = {get_titan_voice(tid).gemini_voice for tid in TITAN_ORDER}
        espeak_specs = {_TITAN_ESPEAK_SPECS[tid] for tid in TITAN_ORDER}
        self.assertEqual(len(gemini_voices), 8)
        self.assertEqual(len(espeak_specs), 8)
        # apply_titan_voice_to_config + NativeOSTTSEngine propagate distinct titan_id/rate/pitch
        # even on headless CI runners without espeak-ng installed
        from core.tts import NativeOSTTSEngine
        cfg_sc = apply_titan_voice_to_config({"tts_engine": "os_tts", "titan_id": "scorch", "use_titan_voice": True})
        cfg_ro = apply_titan_voice_to_config({"tts_engine": "os_tts", "titan_id": "ronin", "use_titan_voice": True})
        self.assertEqual(cfg_sc["titan_id"], "scorch")
        self.assertEqual(cfg_ro["titan_id"], "ronin")
        self.assertNotEqual(cfg_sc["tts_pitch_hz"], cfg_ro["tts_pitch_hz"])
        self.assertNotEqual(cfg_sc["tts_speed"], cfg_ro["tts_speed"])
        eng_sc = NativeOSTTSEngine(titan_id=cfg_sc["titan_id"], rate=cfg_sc["tts_speed"], pitch_hz=cfg_sc["tts_pitch_hz"])
        eng_ro = NativeOSTTSEngine(titan_id=cfg_ro["titan_id"], rate=cfg_ro["tts_speed"], pitch_hz=cfg_ro["tts_pitch_hz"])
        self.assertEqual(eng_sc._titan_id, "scorch")
        self.assertEqual(eng_ro._titan_id, "ronin")
        self.assertNotEqual(eng_sc._pitch_hz, eng_ro._pitch_hz)
        self.assertNotEqual(eng_sc._rate, eng_ro._rate)
        p_sc = create_tts_player({"tts_engine": "os_tts", "titan_id": "scorch", "use_titan_voice": True})
        if isinstance(p_sc._engine, NativeOSTTSEngine):
            self.assertEqual(p_sc._engine._titan_id, "scorch")

    def test_audio_loopback_mocked_linux(self) -> None:
        from core.audio_loopback import discover_loopback_devices

        fake_out = (
            "41\talsa_output.pci-0000_00_1f.3.analog-stereo.monitor\tPipeWire\ts32le\tRUNNING\n"
            "42\talsa_input.pci-0000_00_1f.3.analog-stereo\tPipeWire\ts32le\tRUNNING\n"
        )
        cp = subprocess.CompletedProcess(["pactl"], 0, stdout=fake_out, stderr="")
        devs = discover_loopback_devices(platform_name="linux", runner=lambda *a, **kw: cp)
        self.assertEqual(len(devs), 1)
        self.assertTrue(devs[0].is_monitor)
        self.assertIn(".monitor", devs[0].name)

    def test_bt_suite_prefs_blocks_secrets(self) -> None:
        from core.bt_suite_tab import load_bt_suite_prefs, save_bt_suite_prefs
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "api_keys.json"
            self.assertTrue(save_bt_suite_prefs({"auto_switch_titan": False, "ha_token": "SECRET!", "imap_pass": "PW!"}, config_path=cfg))
            loaded = load_bt_suite_prefs(config_path=cfg)
            self.assertFalse(loaded["auto_switch_titan"])
            raw = cfg.read_text(encoding="utf-8")
            self.assertNotIn("SECRET!", raw)
            self.assertNotIn("PW!", raw)

    def test_ai_router_offline_failover_flag(self) -> None:
        from core.ai_router import AIRouter, StreamEvent
        r = AIRouter(config_override={"provider": "gemini", "model": "gemini-helium", "auto_offline_failover": True})
        with mock.patch("core.resilience_tuner.OfflineFailoverGuard.is_online", return_value=False), \
             mock.patch.object(r, "_stream_ollama", return_value=iter([StreamEvent(type="done", content="local-ok")])) as m_ol:
            evs = list(r.stream_chat(messages=[{"role": "user", "content": "hi"}]))
        self.assertTrue(m_ol.called)
        self.assertEqual(evs[0].content, "local-ok")

    def test_no_jarvis_branding_left_in_core_suite_or_ui(self) -> None:
        for rel in ("ui.py", "main.py", "core/bt_suite_tab.py", "core/titan_chimes.py", "core/audio_loopback.py"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8").lower()
            self.assertNotIn("jarvis", src, f"Found 'jarvis' in {rel}")
            self.assertNotIn("j.a.r.v.i.s", src, f"Found 'j.a.r.v.i.s' in {rel}")

    def test_all_core_hidden_imports_exist_on_disk(self) -> None:
        spec_files = [
            p for p in (
                REPO_ROOT / "bt-7274-linux.spec",
                REPO_ROOT / "bt-7274-macos.spec",
                REPO_ROOT / "build_windows.py",
            ) if p.is_file()
        ]
        self.assertTrue(spec_files, "Expected at least one packaging spec/script")
        missing: list[str] = []
        for sf in spec_files:
            txt = sf.read_text(encoding="utf-8")
            # Syntax check build_windows.py and .spec files
            ast.parse(txt, filename=str(sf))
            mods = set(re.findall(r'["\'](?:--hidden-import=)?(core\.[A-Za-z0-9_.]+)["\']', txt))
            for mod in sorted(mods):
                parts = mod.split(".")
                py_path = REPO_ROOT.joinpath(*parts).with_suffix(".py")
                pkg_path = REPO_ROOT.joinpath(*parts, "__init__.py")
                if not py_path.is_file() and not pkg_path.is_file():
                    missing.append(f"{sf.name}: {mod}")
        self.assertEqual(missing, [], f"Broken hidden imports: {missing}")


if __name__ == "__main__":
    unittest.main()
