"""tests/test_barge_in.py — Interrupting Hexvert by talking."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

from core import barge_in
from core.barge_in import BargeIn
from core.echo import EchoGuard

SR_MIC, SR_OUT, BLOCK = 16000, 24000, 1024
DT = BLOCK / SR_MIC
Hexvert, USER = (110, (500, 1500, 2500)), (210, (850, 2900, 5200))


def voice(kind, sr, t0, n, amp):
    f0, formants = kind
    t = t0 + np.arange(n) / sr
    x = np.zeros(n)
    for k in range(1, int(7000 / f0)):
        f = k * f0
        x += sum(np.exp(-((f - c) / 180) ** 2) for c in formants) * np.sin(2 * np.pi * f * t)
    x *= 1 + 0.4 * np.sin(2 * np.pi * 4 * t)
    return (x / 3 * amp * 32767).clip(-32768, 32767).astype(np.int16)


def talk(seconds, *, echo, user_from=None, noise=0.0008):
    """Play Hexvert's voice, with `echo` of it in the microphone. When did it fire?"""
    guard = EchoGuard()
    barge, clock, rng = BargeIn(guard), [0.0], np.random.default_rng(1)
    with mock.patch("core.echo.time.monotonic", side_effect=lambda: clock[0]):
        for i in range(int(seconds / DT)):
            clock[0] = i * DT
            out = voice(Hexvert, SR_OUT, clock[0], int(SR_OUT * DT), 0.4)
            guard.note_output(out, SR_OUT, 0.6)
            mic = voice(Hexvert, SR_MIC, clock[0], BLOCK, 0.4).astype(float) * echo
            mic += rng.normal(0, noise * 32767, BLOCK)
            if user_from is not None and clock[0] >= user_from:
                mic += voice(USER, SR_MIC, clock[0], BLOCK, 0.3)
            pcm = mic.clip(-32768, 32767).astype(np.int16)
            level = min(1.0, float(np.sqrt(np.mean(pcm.astype(float) ** 2))) / 3000)
            if barge.feed(pcm.reshape(-1, 1), SR_MIC, level):
                return clock[0], barge
    return None, barge


class BargeInTests(unittest.TestCase):
    def test_hexvert_alone_never_interrupts_itself(self):
        for echo in (0.0, 0.05, 0.3, 0.8):
            self.assertIsNone(talk(12, echo=echo)[0], echo)

    def test_a_person_on_headphones_does(self):
        at, barge = talk(6, echo=0.0, user_from=3.0)
        self.assertIsNotNone(at)
        self.assertLess(at - 3.0, 0.7)
        said = barge.take()
        self.assertGreaterEqual(len(said) * DT, at - 3.0)      # their first word is kept
        self.assertEqual(len(said[0]), BLOCK * 2)
        self.assertEqual(barge.take(), [])

    def test_a_short_noise_does_not(self):
        guard = mock.Mock(required_blocks=5, reliable=True)
        guard.playing.return_value = True
        barge, x = BargeIn(guard), np.zeros(BLOCK, np.int16)
        for speech in ([True] * 4 + [False]) * 5:
            guard.is_user_speech.return_value = speech
            self.assertFalse(barge.feed(x, SR_MIC, 0.5))
        self.assertEqual(barge.take(), [])

    def test_a_poor_room_or_an_unknown_voice_does_nothing(self):
        x = np.zeros(BLOCK, np.int16)
        for reliable, playing in ((False, True), (True, False)):
            guard = mock.Mock(required_blocks=5, reliable=reliable)
            guard.playing.return_value = playing
            guard.is_user_speech.return_value = True
            barge = BargeIn(guard)
            self.assertFalse(any(barge.feed(x, SR_MIC, 0.5) for _ in range(40)))

    def test_it_is_off_until_chosen(self):
        with mock.patch("memory.config_manager.load_api_keys", return_value={}), \
                mock.patch.object(barge_in, "_enabled", None):
            self.assertFalse(barge_in.enabled())


class InterruptedTurnTests(unittest.TestCase):
    """Stopping Hexvert must not swallow the answer after the one that was stopped."""

    def _live(self, over, tool=0):
        import main
        live = main.HexvertLive.__new__(main.HexvertLive)
        live._live_turn_over, live.tools = over, mock.Mock(running=tool)
        live._local_tts_lock = mock.MagicMock()
        live._local_tts_player = live.audio_in_queue = live._turn_done_event = None
        live._out_latency = 0.1
        live._playback = mock.Mock()
        live._sync_speaking_flag = mock.Mock()
        live._stop_active_audio_only()
        return live._interrupted

    def test_flag(self):
        self.assertFalse(self._live(over=True))
        self.assertTrue(self._live(over=False))
        self.assertTrue(self._live(over=True, tool=1))


if __name__ == "__main__":
    unittest.main()
