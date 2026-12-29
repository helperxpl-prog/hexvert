"""Devices, wake phrase, loudness and undo, without a microphone or speakers."""
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import audio_devices as ad
from core import sound_out, undo, voice_meter, wake_word

LONG = "Realtek HD Audio 2nd output (Realtek(R) Audio)"


class Stream:
    """Opens unless the number is in `broken`; moves sound unless it is in `still`."""
    broken, still = set(), set()

    def __init__(self, device, samplerate, callback=None, **_):
        if device in self.broken:
            raise OSError("MME error 32")
        self.device, self.rate, self.callback = device, samplerate, callback

    def start(self):
        if self.callback and self.device not in self.still:
            self.callback(None, self.rate, None, None)

    def close(self):
        pass

    def write(self, data):
        if self.device not in self.still:
            time.sleep(len(data) / 2 / self.rate)


class PlayingTests(unittest.TestCase):
    """Two threads in PortAudio's open or close at once crash the program."""

    def play(self, **more):
        busy, seen = [], types.SimpleNamespace(overlaps=0, closed=0, aborted=0, written=0)

        def at_the_door():
            seen.overlaps += bool(busy)
            busy.append(1)
            time.sleep(0.002)
            busy.pop()

        class Out:
            def __init__(self, **_):
                at_the_door()

            def start(self):
                pass

            def write(self, piece):
                seen.written += len(piece)

            def stop(self):
                pass

            def abort(self):
                seen.aborted += 1

            def close(self):
                at_the_door()
                seen.closed += 1
        return seen, mock.patch.object(sound_out, "sd", types.SimpleNamespace(OutputStream=Out))

    def test_devices_open_and_close_one_at_a_time(self):
        seen, fake = self.play()
        with fake:
            threads = [threading.Thread(target=sound_out.play, args=(np.zeros(2500), 8000)) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual((seen.overlaps, seen.closed, seen.written), (0, 8, 20000))

    def test_stopping_ends_it_early_and_still_closes(self):
        seen, fake = self.play()
        stopped = threading.Event()
        stopped.set()
        with fake:
            sound_out.play(np.zeros(8000), 8000, stopped=stopped)
        self.assertEqual((seen.written, seen.aborted, seen.closed), (0, 1, 1))


class DeviceTests(unittest.TestCase):
    def setUp(self):
        def d(name, api, i=0, o=0):
            return {"name": name, "hostapi": api, "max_input_channels": i, "max_output_channels": o}
        fake = types.SimpleNamespace(
            query_hostapis=lambda: [{"name": "MME"}, {"name": "Windows DirectSound"}, {"name": "Windows WASAPI"}],
            query_devices=lambda: [d("Microsoft Sound Mapper", 0, 2, 2), d(LONG[:31], 0, o=2), d("Mic", 0, 1), d("Speakers", 1, o=2),
                                   d("Broken", 1, o=2), d(LONG, 2, o=2), d("Mic", 1, 1), d("Primary Sound Driver", 1, o=2)],
            InputStream=Stream, RawOutputStream=Stream)
        Stream.broken, Stream.still = {4}, set()
        for p in (mock.patch.dict(sys.modules, sounddevice=fake), mock.patch.object(ad, "_SYSTEMS", ("directsound", "mme", "wasapi"))):
            p.start()
            self.addCleanup(p.stop)
        ad.configure(16000, 24000)
        self.addCleanup(ad.configure, 16000, 24000)

    def test_only_what_works_is_offered(self):
        self.assertIsNone(ad.get_cached_devices("input"))
        self.assertEqual(ad.list_devices("output"), ["Speakers"])
        self.assertEqual(ad.get_cached_devices("input"), ["Mic"])
        self.assertEqual(ad.resolve("Mic", "input"), 6)

    def test_a_sound_system_that_moves_nothing_is_skipped(self):
        Stream.still = {3}
        self.assertEqual(ad.list_devices("output"), [LONG])         # shown in full, though MME cuts it off
        self.assertEqual(ad.resolve(LONG, "output"), 1)

    def test_a_missing_device_becomes_the_default(self):
        self.assertIsNone(ad.resolve("", "output"))
        self.assertIsNone(ad.resolve(ad.DEFAULT_LABEL, "output"))
        self.assertIsNone(ad.resolve("My headset", "output"))
        self.assertIsNone(ad.resolve("Broken", "output"))
        self.assertEqual(ad.resolve(LONG, "output"), 5)             # chosen under another sound system

    def test_background_search_reports(self):
        got = []
        ad.prefetch(got.append)
        for _ in range(100):
            if got:
                break
            time.sleep(0.05)
        self.assertEqual(got, [{"input": ["Mic"], "output": ["Speakers"]}])

    def test_no_sound_library(self):
        with mock.patch.dict(sys.modules, sounddevice=None):
            self.assertEqual(ad.list_devices("input"), [])
            self.assertIsNone(ad.resolve("Mic", "input"))


class WakeWordTests(unittest.TestCase):
    def test_wakes_once(self):
        woken = []
        det = wake_word.WakeWordDetector(lambda: woken.append(1), logger=lambda _: None)
        det.feed(np.zeros((8, 1), np.int16))                        # before the start: ignored
        with mock.patch.object(wake_word, "_Listener", return_value=lambda block: bool(block[0])):
            self.assertTrue(det.start())
        for value in (0, 1, 0):
            det.feed(np.full((8, 1), value, np.int16))
            time.sleep(0.05)
        self.assertEqual(woken, [1])
        det.stop()
        self.assertFalse(det.ready)
        with mock.patch.object(wake_word, "_Listener", side_effect=OSError("no file")):
            self.assertFalse(det.start())

    def listen(self, *steps):
        """What the listener says to each step; a step is (final?, the words so far) for a tenth of a second."""
        ears = mock.Mock()
        fake = types.SimpleNamespace(SetLogLevel=lambda _: None, Model=lambda _: None, KaldiRecognizer=lambda *_: ears)
        with mock.patch.dict(sys.modules, vosk=fake), mock.patch.object(wake_word, "is_ready", return_value=True):
            said = wake_word._Listener()
        answers = []
        for final, words in steps:
            ears.AcceptWaveform.return_value = final
            ears.Result.return_value, ears.PartialResult.return_value = json.dumps({"text": words}), json.dumps({"partial": words})
            answers.append(said(np.zeros(1600, np.int16)))
        return answers

    def test_a_guess_must_stay_a_moment(self):
        yes, other = (False, "[unk] hey hex vert"), (False, "hey expert")
        self.assertEqual(self.listen(yes, yes, yes, other), [False, False, True, False])
        self.assertEqual(self.listen(yes, yes, other, yes, yes), [False] * 5)
        self.assertEqual(self.listen((True, "he hex vert"), (True, "hex vert"), (True, "hey hex")), [True, False, False])

    def test_only_the_tested_model_is_unpacked(self):
        with tempfile.TemporaryDirectory() as folder:
            place, archive = Path(folder) / "wakeword" / "the-model", Path(folder) / "model.zip"
            with zipfile.ZipFile(archive, "w") as packed:
                packed.writestr("the-model/am/final.mdl", b"x")
            good = hashlib.sha256(archive.read_bytes()).hexdigest()
            with (mock.patch.object(wake_word, "_folder", return_value=place), mock.patch.object(wake_word, "_MODEL", "the-model"),
                  mock.patch.object(wake_word, "is_installed", return_value=True)):
                self.assertRaises(ValueError, wake_word.unpack, archive)
                self.assertFalse(wake_word.is_ready())
                with mock.patch.object(wake_word, "_SHA256", good):
                    wake_word.unpack(archive)
                self.assertTrue(wake_word.is_ready())
                self.assertEqual([p.name for p in place.parent.iterdir()], ["the-model"])


class NoSoundTests(unittest.TestCase):
    def test_a_computer_without_a_sound_system(self):
        """There, PortAudio refuses with an error of its own as soon as it is imported. The app must still start."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sounddevice.py").write_text("class PortAudioError(Exception): pass\nraise PortAudioError('no server')\n")
            code = f"import sys; sys.path[:0] = [{folder!r}, {str(Path(__file__).resolve().parent.parent)!r}]\nfrom core import live_audio, sound_cues, sound_out, tts\nprint(sound_out.sd)"
            done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), "None", done.stderr[-500:])


class VoiceMeterTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(voice_meter.level([]), 0.0)
        self.assertEqual(voice_meter.level(np.zeros((9, 1), np.int16)), 0.0)
        self.assertEqual(voice_meter.level(np.full(9, 9000, np.int16)), 1.0)
        self.assertEqual(len(voice_meter.levels(np.zeros(4800, np.int16), 24000)), 10)

    def test_the_eye_moves_when_the_sound_is_heard(self):
        line, play = voice_meter.Timeline(), voice_meter.Playback(0.04)
        for n in range(3):                      # written at once, heard one after the other
            line.add(play.next(0.2, 0.5, now=100.0), [n + 1.0] * 10)
        self.assertEqual(line.heard(100.0), 0.0)
        self.assertEqual([line.heard(100.0 + t) for t in (0.05, 0.2, 0.25, 0.45, 0.6, 0.7, 0.8)], [1, 1, 2, 3, 3, 3, 0])
        self.assertEqual(play.next(0.2, 0.5, now=200.0), 200.04)    # a new answer starts anew


class UndoTests(unittest.TestCase):
    def test_newest_first_and_never_raises(self):
        undo.clear()
        self.assertIn("nothing to undo", undo.undo_last())
        for n in range(12):
            undo.push_undo(f"step {n}", (lambda n=n: f"back {n}") if n != 10 else (lambda: 1 / 0))
        self.assertEqual(len(undo.history()), undo.MAX_DEPTH)
        self.assertEqual(undo.undo_last(), "Undone: step 11. back 11")
        self.assertIn("Could not undo 'step 10'", undo.undo_last())
        self.assertEqual(undo.peek(), "step 9")
        undo.clear()


if __name__ == "__main__":
    unittest.main()
