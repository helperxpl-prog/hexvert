"""The spoken voices and holding a key to talk, without a sound."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import hotkey, tts


class VoiceTests(unittest.TestCase):
    def test_keys_come_from_the_secrets_store(self):
        with mock.patch("memory.config_manager.get_elevenlabs_config", return_value={"api_key": "k", "voice_id": "v"}):
            engine = tts.create_tts_player({"tts_engine": "elevenlabs", "elevenlabs_api_key": ""})._engine
        self.assertEqual((engine.api_key, engine.voice_id), ("k", "v"))
        with mock.patch("requests.post") as post, mock.patch.object(engine, "_play_file") as play:
            post.return_value.status_code, post.return_value.content = 200, b"mp3"
            engine.speak("Hi")
            self.assertIn("/v", post.call_args.kwargs["url"])
            play.assert_called_once_with(b"mp3")
            post.return_value.status_code = 401
            with self.assertRaisesRegex(RuntimeError, "key"):
                engine.speak("Hi")

    def test_a_voice_that_fails_never_raises(self):
        engine, seen = tts.SilentTextOnlyTTSEngine(), []
        engine.speak = mock.Mock(side_effect=OSError("no network"))
        player = tts.TTSPlayer(engine)
        player.speak("Hi", on_start=lambda: seen.append(player.is_playing), on_done=lambda: seen.append(player.is_playing))
        self.assertEqual(seen, [True, False])

    def test_piper(self):
        with tempfile.TemporaryDirectory() as tmp:
            voice = Path(tmp) / "amy.onnx"
            voice.write_bytes(b"x")
            Path(f"{voice}.json").write_text(json.dumps({"audio": {"sample_rate": 16000}}))
            with mock.patch.object(tts, "_piper_program", return_value="/usr/bin/piper"):
                engine = tts.PiperTTSEngine(str(voice))
            self.assertTrue(engine.available)
            with mock.patch.object(engine, "_run", return_value=b"\1\0\2\0\3"), mock.patch.object(engine, "_play") as play:
                engine.speak("Hi")
            self.assertEqual((list(play.call_args[0][0]), play.call_args[0][1]), ([1, 2], 16000))

    @unittest.skipIf(sys.platform == "win32", "uses sleep")
    def test_stop_ends_a_speaking_program(self):
        engine = tts.SilentTextOnlyTTSEngine()
        engine.speak = lambda text: engine._run(["sleep", "5"])
        player = tts.TTSPlayer(engine)
        thread = threading.Thread(target=player.speak, args=("Hi",))
        started = time.monotonic()
        thread.start()
        time.sleep(0.2)
        player.stop()
        thread.join(3)
        self.assertLess(time.monotonic() - started, 2)

    def test_kokoro_makes_ahead_and_stops_between_sentences(self):
        def make(text, voice, speed):
            for n in range(5):
                yield None, None, np.full(240, 0.5 + n, np.float32)
        with mock.patch.object(tts.KokoroTTSEngine, "_load", return_value=make):
            engine = tts.KokoroTTSEngine("bf_emma")
        heard = []
        engine._play = lambda sound, rate: heard.append(float(sound[0]))
        engine.speak("Hi")
        self.assertEqual(heard, [0.5, 1.5, 2.5, 3.5, 4.5])
        engine._make = mock.Mock(side_effect=ValueError("bad voice"))
        with self.assertRaises(ValueError):
            engine.speak("Hi")

    def test_long_pauses_become_short(self):
        loud, quiet = np.full(2400, 0.4, np.float32), np.zeros(48000, np.float32)
        self.assertEqual(len(tts.shorten_pauses(np.concatenate([loud, quiet, loud]), 24000)), 2400 + 12000 + 2400)
        short = np.concatenate([loud, quiet[:6000], loud])
        np.testing.assert_array_equal(tts.shorten_pauses(short, 24000), short)


class PushToTalkTests(unittest.TestCase):
    def test_in_the_window(self):
        seen = []
        keys = hotkey.PushToTalk(seen.append)
        with mock.patch("platform.system", return_value="Linux"):
            self.assertEqual((keys.start(), keys.label), ("window", "Ctrl+Space"))
        keys.set_held(True), keys.set_held(True), keys.stop(), keys.stop()
        self.assertEqual(seen, [True, False])

    def test_everywhere_on_windows(self):
        seen, down = [], [False]
        keys = hotkey.PushToTalk(seen.append)
        with mock.patch("platform.system", return_value="Windows"), mock.patch.object(keys, "_all_down", lambda: down[0]):
            self.assertEqual(keys.start(), "global")
            down[0] = True
            time.sleep(0.03)
            down[0] = False                     # only brushed over
            time.sleep(0.1)
            self.assertEqual(seen, [])
            down[0] = True
            time.sleep(0.25)
            down[0] = False
            time.sleep(0.1)
            keys.stop()
        self.assertEqual(seen, [True, False])


if __name__ == "__main__":
    unittest.main()
