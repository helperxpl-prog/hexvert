"""The voice conversation, with a pretended connection and pretended devices."""
import asyncio
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main
from core import barge_in, confirm, live_audio, live_link
from core.tool_host import DONE, Outcome
from core.unit_modes import UnitModeManager


def words(heard=None, said=None, done=False, interrupted=False):
    return message(content=Obj(input_transcription=Obj(text=heard) if heard else None, output_transcription=Obj(text=said) if said else None,
                               turn_complete=done, interrupted=interrupted))


def message(content=None, data=None, call=None, handle=None):
    return Obj(session_resumption_update=Obj(resumable=True, new_handle=handle) if handle else None, data=data, server_content=content,
               tool_call=Obj(function_calls=[Obj(id="1", name=call, args={})]) if call else None)


class Connection:
    """Gives the messages it was made with; a number is a pause, an exception ends the connection."""

    def __init__(self, *script):
        self.script, self.sent, self.results, self.sound = list(script), [], [], []
        self.used_up = False

    async def receive(self):
        while self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            if isinstance(item, (int, float)):
                await asyncio.sleep(item)
                continue
            yield item
            if item.server_content and item.server_content.turn_complete:
                return
        self.used_up = True             # and all of it has been dealt with
        await asyncio.sleep(60)

    async def send_client_content(self, turns, turn_complete):
        self.sent.append(" ".join(p.get("text", "<picture>") for p in turns["parts"]))

    async def send_tool_response(self, function_responses):
        self.results.append(function_responses)

    async def send_realtime_input(self, audio=None, audio_stream_end=None):
        self.sound.append(audio.data if audio else "end")


class LiveCase(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.object(live_audio, "sd", None), mock.patch.object(barge_in, "_enabled", True),
                      mock.patch.object(main, "get_wake_word_enabled", return_value=False), mock.patch.object(main, "get_tts_engine", return_value="gemini_live")):
            patch.start()
            self.addCleanup(patch.stop)
        self.ui = mock.MagicMock(muted=False, current_file=None)
        self.app = main.HexvertLive(self.ui)
        self.app._speech_stack = None
        self.app._last_user_speech = 0.0
        self.addCleanup(lambda: self.app._proactive_speech and self.app._proactive_speech.stop())

    def log(self):
        return [call.args[0] for call in self.ui.write_log.call_args_list]

    def talk(self, *script, seconds=0.4, during=None):
        """Run one connection for a moment, without its background work."""
        connection = Connection(*script)

        async def enough():
            await asyncio.sleep(seconds)
            for _ in range(750):        # a slow computer needs longer
                if connection.used_up:
                    break
                await asyncio.sleep(0.02)

        async def go():
            self.app._loop, self.app._restart = asyncio.get_running_loop(), asyncio.Event()
            self.app._begin(connection, False)
            jobs = [self.app._receive(), self.app._say_notes(), self.app._speaker.run("", self.ui.write_log), enough()]
            if during:
                jobs.append(asyncio.to_thread(lambda: (during(), time.sleep(seconds))))
            await main._until_one_ends(*jobs)
        asyncio.run(go())
        return connection


class ConversationTests(LiveCase):
    def test_a_turn_is_written_down(self):
        self.talk(words(heard="What is"), words(heard=" the time?"), words(said="It is"), words(said=" ten."), words(done=True), message(handle="h1"))
        self.assertIn("You: What is the time?", self.log())
        self.assertIn("HEXVERT: It is ten.", self.log())
        self.assertEqual(self.app._resume_handle, "h1")

    def test_an_answer_that_is_sent_twice_is_shown_once(self):
        self.talk(words(heard="Open Kate"), words(said="Kate is open and ready."), words(said="Kate is open and ready."), words(done=True),
                  words(said="Kate is open and ready."), words(done=True))
        self.assertEqual([line for line in self.log() if "ready" in line and "Kate" in line], ["HEXVERT: Kate is open and ready."])

    def test_a_tool_and_its_picture(self):
        with mock.patch.object(self.app.tools, "run", return_value=Outcome(DONE, "ok")) as run:
            def take(name, args):
                self.app._last_picture = (b"jpg", "image/jpeg", "What is this?", "camera")
                return Outcome(DONE, "follows")
            run.side_effect = take
            sent = self.talk(words(heard="Look at this"), message(call="screen_process"), words(said="A cup."), words(done=True))
        self.assertEqual(self.app.tools.request, "Look at this")
        self.assertEqual(len(sent.results), 1)
        self.assertIn("[IMAGE SOURCE: WEBCAM]", sent.sent[0])
        self.assertFalse(self.app._vision_busy)

    def test_an_alert_waits_for_the_answer(self):
        def ask_and_alert():
            self.app._post("How big is the moon?")
            time.sleep(0.02)
            self.app._note("[SYSTEM_ALERT] hot")
        sent = self.talk(0.7, words(said="3474 km."), words(done=True), seconds=1.2, during=ask_and_alert)
        self.assertEqual(sent.sent, ["How big is the moon?", "[SYSTEM_ALERT] hot"])
        self.assertIn("HEXVERT: 3474 km.", self.log())

    def test_a_reminder_is_said_while_asleep_and_an_alert_is_not(self):
        self.app._begin = lambda *a, f=self.app._begin: (f(*a), setattr(self.app, "_awake", False))
        sent = self.talk(during=lambda: (self.app._note("alert"), self.app.speak("Reminder: tea.")), seconds=0.6)
        self.assertEqual(sent.sent, [main.SAY_EXACTLY + "Reminder: tea."])

    def test_a_silent_model_does_not_block_notes_forever(self):
        self.app._live_turn_over, self.app._last_message = False, time.monotonic() - 30
        self.assertTrue(self.app._between_turns())
        self.app._vad_active, self.app._last_user_speech = True, time.monotonic() - 10
        self.assertTrue(self.app._between_turns())


class SpokenYesTests(LiveCase):
    """A message that is typed and waits: only what the user says after the question can send it."""

    def setUp(self):
        super().setUp()
        self.sent = []
        confirm.bind(show=lambda *a: None, hide=lambda: None)
        self.addCleanup(confirm.bind, None, None)
        self.addCleanup(confirm.withdraw)
        confirm.request("send_message", "Send this to Ana", "late", lambda: self.sent.append("yes") or "sent",
                        refuse=lambda: self.sent.append("no") or "taken out", spoken=True)

    def test_a_yes_after_the_question_sends_it(self):
        call = message(call="confirm_message")
        call.tool_call.function_calls[0].args = {"answer": "yes"}
        talk = self.talk(words(said="Send it to Ana?"), words(done=True), words(heard="Yes"), words(heard=" please."), call)
        self.assertEqual(self.sent, ["yes"])
        self.assertEqual(talk.results[0][0].response["status"], DONE)

    def test_the_end_of_the_request_is_no_answer(self):
        call = message(call="confirm_message")
        call.tool_call.function_calls[0].args = {"answer": "yes"}
        self.talk(words(heard="tell Ana yes I am late"), words(said="Done"), call)
        self.assertEqual(self.sent, [])

    def test_a_typed_yes_or_no_needs_no_model(self):
        for text, does in (("hmm", []), ("no", ["no"])):
            with mock.patch.object(self.app, "_post"), mock.patch.object(self.app, "_handle_router_request"):
                self.app._typed_answer(text)
            time.sleep(0.05)
            self.assertEqual(self.sent, does)


class TypedRequestTests(LiveCase):
    def ask(self, text):
        self.app.session, self.app._loop = object(), object()
        with mock.patch.object(self.app, "_post") as post, mock.patch.object(self.app, "speak"), \
                mock.patch("actions.local_commands.get_platform_adapter"), \
                mock.patch("core.memory_engine.MemoryEngine.upsert_memory", return_value=(None, "rejected:test")) as saved:
            self.app._on_rich_command({"text": text})
        return post.called, saved.called

    def test_a_whole_command_needs_no_model(self):
        for text in ("mute", "Set the volume to 40%.", "please turn it up"):
            self.assertEqual(self.ask(text), (False, False), text)

    def test_more_than_one_step_goes_to_the_model(self):
        for text in ("open spotify and set the volume to 30", "what's on my screen, then save it to a file", "stop the timer and open firefox",
                     "stop the music", "forget it", "remember that my exam is on Friday and set a reminder", "introduce yourself then open kate"):
            self.assertEqual(self.ask(text), (True, False), text)
        self.assertEqual(self.ask("stop calling me sir"), (True, True))


class InterruptionTests(LiveCase):
    def _stop(self, over, tool=0):
        self.app._live_turn_over, self.app.tools.running = over, tool
        self.app._stop_active_audio_only()
        return self.app._interrupted

    def test_only_an_unfinished_answer_is_swallowed(self):
        self.assertFalse(self._stop(over=True))
        self.assertTrue(self._stop(over=False))
        self.assertTrue(self._stop(over=True, tool=1))

    def test_the_microphone_ignores_our_own_last_words(self):
        self.app._stop_active_audio_only()
        self.assertGreater(self.app._tail_until, time.monotonic() + 0.2)

    def test_the_rest_of_a_stopped_answer_is_dropped_and_the_next_is_not(self):
        self.app._begin = lambda *a, f=self.app._begin: (f(*a), setattr(self.app, "_interrupted", True))
        self.talk(message(data=b"\1\0"), words(said="old"), words(done=True), words(said="new"), words(done=True))
        self.assertEqual([line for line in self.log() if line.startswith("HEXVERT:")], ["HEXVERT: new"])


class MicrophoneTests(LiveCase):
    block = (np.sin(np.arange(1024) / 5) * 8000).astype(np.int16)[:, None]

    def heard(self):
        return list(self.app._hear(self.block))

    def test_when_sound_leaves_the_computer(self):
        self.assertEqual(self.heard(), [self.block.tobytes()])
        self.ui.muted = True
        self.assertEqual(self.heard(), [])
        self.ui.muted = False
        self.app._sleep_mode = True
        self.assertEqual(self.heard(), [])
        self.app._sleep_mode = False
        self.app._ptt_enabled = True
        self.assertEqual(self.heard(), [])
        self.app._on_ptt(True)
        self.assertEqual(self.heard(), [self.block.tobytes()])
        self.app._on_ptt(False)
        self.assertEqual(self.heard(), [])

    def test_asleep_only_the_detector_hears(self):
        self.app._wake_enabled, self.app._awake, self.app._wake_detector = True, False, mock.Mock()
        self.assertEqual(self.heard(), [])
        self.app._wake_detector.feed.assert_called_once()

    def test_talking_over_the_answer(self):
        self.app._is_speaking = True
        self.assertEqual(self.heard(), [])
        with mock.patch.object(self.app._barge, "feed", return_value=True), mock.patch.object(self.app, "interrupt") as stop:
            self.heard()
            time.sleep(0.05)
        stop.assert_called_once()
        self.app._is_speaking, self.app._tail_until = False, time.monotonic() + 5
        with mock.patch.object(self.app._barge, "take", return_value=[b"beginning"]):
            self.assertEqual(self.heard(), [b"beginning", self.block.tobytes()])


    def test_the_first_word_right_after_an_answer_is_whole(self):
        self.app._tail_until = time.monotonic() + 5
        quiet = np.zeros((1024, 1), np.int16)
        with mock.patch.object(self.app._echo, "is_user_speech", side_effect=[False, False, True]):
            self.assertEqual(self.heard() + list(self.app._hear(quiet)), [])
            self.assertEqual(self.heard(), [self.block.tobytes(), quiet.tobytes(), self.block.tobytes()])
        self.assertEqual(self.heard(), [self.block.tobytes()])

    def test_silence_after_an_answer_is_not_sent_later(self):
        self.app._tail_until = time.monotonic() + 0.05
        quiet = np.zeros((1024, 1), np.int16)
        self.assertEqual(list(self.app._hear(quiet)), [])
        time.sleep(0.06)
        self.assertEqual(self.heard(), [self.block.tobytes()])

    def listen(self, connection, seconds, ear):
        async def go():
            self.app.session, self.app._ear = connection, ear
            await main._until_one_ends(self.app._listen(), asyncio.sleep(seconds))
        return go()

    def test_words_said_while_connecting_anew_are_kept(self):
        # Without timers: the clock of Windows is so coarse that a short sleep may take no time at all.
        async def until(true):
            for _ in range(1000):
                if true():
                    return
                await asyncio.sleep(0.01)
            self.fail("It took too long")

        async def go():
            spoken = asyncio.Queue()

            async def device(_chosen, _hear, _tell):
                while True:
                    yield await spoken.get()

            def say(*numbers):
                for n in numbers:
                    spoken.put_nowait(n)

            async def connected(*numbers):
                connection = Connection()
                self.app.session = connection
                listening = asyncio.create_task(self.app._listen())
                await until(lambda: ear.connected)
                say(*numbers)
                await until(lambda: numbers[-1] in connection.sound)
                listening.cancel()
                await asyncio.wait([listening])
                return connection.sound

            ear = self.app._ear = live_audio.Ear(lambda n: [n], print)
            ear._last_block = float("inf")              # this device delivers
            with mock.patch.object(live_audio, "microphone", device):
                self.assertEqual(await connected(*range(1, 10)), list(range(1, 10)))
                say(*range(10, 20))                     # nobody is connected
                await until(lambda: len(ear._sound) == 10)
                self.assertEqual(await connected(*range(20, 30)), list(range(10, 30)))
                say(*range(1, 1000))                     # and nobody is for long: the last seconds count
                await until(lambda: spoken.empty())
                self.assertEqual(list(ear._sound), list(range(1000 - ear.KEPT, 1000)))
                await ear.close()
        with mock.patch.object(main.types, "Blob", lambda data, mime_type: Obj(data=data)):
            asyncio.run(go())

    def test_a_muted_microphone_does_not_end_the_connection(self):
        self.ui.muted = True
        connection = Connection()

        async def go():
            ear = live_audio.Ear(self.app._hear, print)
            ear._sound.append(b"last word")
            with mock.patch.object(ear, "open", mock.AsyncMock()), mock.patch.object(main, "_KEEP_ALIVE", 1.5):
                await self.listen(connection, 2.3, ear)
        asyncio.run(go())
        self.assertEqual(connection.sound, [b"last word", "end", bytes(2048)])


class UnitByItselfTests(LiveCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.manager = UnitModeManager(config_path=Path(folder.name) / "settings.json")
        for patch in (mock.patch("core.unit_modes.get_unit_manager", return_value=self.manager),
                      mock.patch("core.suite_tab.load_suite_prefs", return_value={"unit_chime_enabled": False})):
            patch.start()
            self.addCleanup(patch.stop)
        self.run_tool = mock.patch.object(self.app.tools, "run", return_value=Outcome(DONE, "ok")).start()
        self.addCleanup(mock.patch.stopall)

    def test_the_job_brings_its_unit_and_the_model_hears_of_it(self):
        sent = self.talk(words(heard="Open Arduino and do coding."), message(call="open_app"), words(said="Done."), words(done=True))
        self.assertEqual(self.manager.active_id, "kiln")
        self.assertIn("KILN", sent.results[0][0].response["unit"])
        self.run_tool.assert_called_once()
        self.assertTrue(self.app._unit_due)             # the voice follows when it is quiet
        self.ui.apply_unit_theme.assert_called_with("kiln", notify=False)

    def test_a_units_name_is_no_program(self):
        sent = self.talk(words(heard="Switch to Prism."), message(call="window_control"), words(said="Prism here."), words(done=True))
        self.assertEqual(self.manager.active_id, "prism")
        self.run_tool.assert_not_called()
        self.assertIn("Prism here", sent.results[0][0].response["unit"])

    def test_without_any_tool(self):
        self.talk(words(heard="Explain photosynthesis"), words(said="Plants eat light."), words(done=True))
        self.assertEqual(self.manager.active_id, "quill")

    def test_the_one_chosen_by_hand_stays_unless_the_words_are_clear(self):
        self.app._on_unit_changed(self.manager.switch("loom").unit_id)
        self.app.tools.new_request("Tell me about owls")
        self.assertIn("Stay", self.app._switch_by_model({"unit": "quill"}).text)
        self.talk(words(heard="Mujhe yaad dilana"), message(call="reminder"), words(said="Theek."), words(done=True))
        self.assertEqual(self.manager.active_id, "loom")
        self.talk(words(heard="Now write a Python script"), message(call="code_helper"), words(said="Done."), words(done=True))
        self.assertEqual(self.manager.active_id, "kiln")
        with mock.patch("core.suite_tab.load_suite_prefs", return_value={"auto_switch_unit": False, "unit_chime_enabled": False}):
            self.talk(words(heard="Explain photosynthesis"), words(said="Light."), words(done=True))
        self.assertEqual(self.manager.active_id, "kiln")

    def test_the_words_of_a_message_change_nothing(self):
        self.talk(words(heard="On WhatsApp let Sam know the exam is tomorrow"), message(call="send_message"), words(said="Send it?"), words(done=True))
        self.assertEqual(self.manager.active_id, "hexvert")

    def test_the_model_changes_it(self):
        self.app.tools.new_request("I want to learn about owls")
        told = self.app._switch_by_model({"unit": "Quill"})
        self.assertIn("Do not mention the change", told.text)
        self.assertEqual(self.manager.active_id, "quill")

    def test_the_voice_waits_for_a_quiet_moment(self):
        self.app._become("kiln", manual=False)
        self.app._unit_due = True
        restarts = []

        async def go():
            with mock.patch.object(self.app, "request_reconnect", side_effect=lambda **k: restarts.append(k) or setattr(self.app, "_unit_due", False)):
                self.app._last_user_speech = time.monotonic()
                await main._until_one_ends(self.app._settle_unit(), asyncio.sleep(0.7))
                self.assertEqual(restarts, [])
                self.app._last_user_speech, self.app._voice_at, self.app._quiet_at = 0.0, time.monotonic(), time.monotonic()      # talking, not yet transcribed
                await main._until_one_ends(self.app._settle_unit(), asyncio.sleep(0.7))
                self.assertEqual(restarts, [])
                self.app._voice_at = 0.0
                await main._until_one_ends(self.app._settle_unit(), asyncio.sleep(0.7))
        asyncio.run(go())
        self.assertEqual(len(restarts), 1)


class SwitchTests(LiveCase):
    """Another unit or voice needs a new connection, but the talk goes on."""

    def setUp(self):
        super().setUp()
        self.app._resume_handle = "h"
        self.app._lately.extend(["User: my cat is called Milo", "You: A lovely name."])

    def instructions(self):
        return str(self.app._build_config().system_instruction)

    def test_another_unit_knows_what_was_said(self):
        self.app._connected_live_voice_name = "another"
        with mock.patch("core.suite_tab.load_suite_prefs", return_value={"unit_chime_enabled": False}):
            self.app._restart = asyncio.Event()
            self.app._on_unit_changed("kiln")
        self.app._resume_handle = "came late"
        self.app._apply_restart()
        self.assertIsNone(self.app._resume_handle)          # it would bring the old voice back
        self.assertIn("Milo", self.instructions())
        self.assertNotIn("fresh", " ".join(self.log()))

    def test_another_voice_too(self):
        self.app._on_voice_change()
        self.app._apply_restart()
        self.assertIn("Milo", self.instructions())

    def test_a_change_of_the_microphone_uses_googles_own_copy(self):
        self.app._on_audio_device_change()
        self.app._apply_restart()
        self.assertEqual(self.app._resume_handle, "h")
        self.assertNotIn("Milo", self.instructions())

    def test_a_turn_that_is_cut_off_is_not_lost(self):
        self.talk(words(heard="Tell me about owls"), words(said="Owls hunt"), seconds=0.2)
        self.app._loop = None
        self.app._on_voice_change()
        self.app._apply_restart()
        self.assertIn("You: Tell me about owls", self.log())
        self.assertIn("Owls hunt", self.instructions())
        self.assertIn("say your last request again", self.log()[-1])

    def test_a_new_conversation_on_purpose(self):
        self.app._router_history.append({"role": "user", "content": "x"})
        self.app._on_text_command("New conversation.")
        self.app._on_voice_change()                         # both are still to come, and starting over wins
        self.app._lately.append("User: late")
        self.app._apply_restart()
        self.assertEqual((self.app._resume_handle, list(self.app._lately), self.app._router_history), (None, [], []))
        self.assertNotIn("Milo", self.instructions())
        self.ui.clear_activity_log.assert_called_once()

    def test_a_long_talk_is_cut(self):
        self.app._lately.extend(f"User: number {n} " + "x" * 2000 for n in range(60))
        earlier = self.app._earlier()
        self.assertLessEqual(len(earlier), 6000)
        self.assertTrue(earlier.splitlines()[-1].startswith("User: number 59 "))
        self.assertNotIn("number 40 ", earlier)


class FailureTests(LiveCase):
    def after(self, error, continued=None, lasted=0.0):
        self.app._resume_handle = continued
        return asyncio.run(self.app._after_failure(RuntimeError(error), continued, lasted))

    def test_a_connection_that_worked_is_simply_made_again(self):
        with mock.patch("core.ai_router.test_provider_connection") as check:
            self.assertEqual(self.after("1008 policy violation: idle", "h", lasted=600), 1.0)
        check.assert_not_called()
        self.assertEqual(self.app._resume_handle, "h")
        self.assertFalse(self.app._live_fallback_active)

    def test_a_dead_handle_is_dropped_once(self):
        self.assertEqual(self.after("1008 session not found", "h"), 0.0)
        self.assertIsNone(self.app._resume_handle)

    def test_extras_are_given_up_one_by_one(self):
        for _ in range(4):
            self.assertEqual(self.after("INVALID_ARGUMENT"), 0.0)
        extras = self.app._extras
        self.assertEqual((extras.tuning, extras.transcript, extras.proactive), (False, 0, False))
        self.assertEqual(self.after("INVALID_ARGUMENT"), 3.0)
        extras = live_link.Extras()
        self.assertEqual(extras.give_up_one("proactivity is not supported"), "proactive")

    def test_a_used_up_limit_changes_the_model_and_keeps_the_talk(self):
        self.app._lately.append("User: my cat is called Milo")
        self.app._live_turn_over = False
        self.assertEqual(self.after("1011 None. You exceeded your current quota", "h", lasted=90), 0.0)
        self.assertEqual(self.app._live_model.current, live_link.MODELS[1])
        self.assertIsNone(self.app._resume_handle)
        self.assertIn("say your last request again", self.log()[-1])
        self.assertIn("Milo", str(self.app._build_config().system_instruction))
        for _ in live_link.MODELS[1:]:
            wait = self.after("1011 None. You exceeded your current quota")
        self.assertGreater(wait, 30)

    def test_the_key(self):
        self.app._extras.transcript = 0
        with mock.patch("core.ai_router.test_provider_connection", return_value=Obj(ok=True)):
            self.assertEqual(self.after("1007 API key not valid"), 0.0)
        self.assertTrue(self.app._live_fallback_active)
        self.ui._win._ready = True
        with mock.patch("core.ai_router.test_provider_connection", return_value=Obj(ok=False, diagnostic="bad key", message="")):
            self.after("1007 API key not valid")
        self.ui.prompt_reconfig.assert_called_once()

    def test_no_network_waits_longer_each_time(self):
        self.assertEqual([self.after("getaddrinfo failed") for _ in range(6)], [6, 12, 24, 48, 60, 60])


class RunTests(LiveCase):
    def test_the_briefing_is_given_once_a_day_and_only_when_switched_on(self):
        for on, last, given in ((True, "", 1), (True, f"{main.datetime.now():%Y-%m-%d}", 0), (False, "", 0)):
            self.app._notes.clear()
            self.app.session = object()
            with mock.patch.object(main, "get_brief_enabled", return_value=on), mock.patch.object(main, "get_last_brief", return_value=last), \
                    mock.patch.object(main, "save_last_brief") as saved, mock.patch.object(main, "build_startup_briefing", return_value="2 task(s) today."):
                asyncio.run(self.app._morning_briefing())
            self.assertEqual((len(self.app._notes), saved.call_count), (given, given))
            if given:
                self.assertIn("2 task(s) today.", self.app._notes[0].text)

    def test_it_connects_again_after_a_change(self):
        connections, app = [], self.app

        class Client:
            def __init__(self, **_):
                self.aio = self.live = self

            def connect(self, model, config):
                connections.append(config.session_resumption.handle)
                link = mock.MagicMock()
                link.__aenter__ = mock.AsyncMock(return_value=Connection(message(handle=f"h{len(connections)}")))
                link.__aexit__ = mock.AsyncMock(return_value=False)
                return link

        async def go():
            run = asyncio.create_task(app.run())
            for change in (lambda: app._on_audio_device_change(), lambda: app._on_voice_change(), lambda: None):
                await asyncio.sleep(0.5)
                await asyncio.to_thread(change)
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
        with mock.patch.object(main, "genai", Obj(Client=Client)), mock.patch.object(app, "_can_talk_live", return_value=True), \
                mock.patch.object(app, "_build_system_instruction", return_value=("hi", [])), mock.patch.object(main.audio_devices, "prefetch"), \
                mock.patch.object(app, "_morning_briefing", mock.AsyncMock()), mock.patch.object(app, "_start_reminders"), mock.patch.object(app, "_start_protocols", return_value=("online", "")):
            asyncio.run(go())
        self.assertEqual(connections, [None, "h1", None])


class SpeakerTests(unittest.TestCase):
    def test_playing_ending_and_dropping(self):
        written, talking, sizes = [], [], []

        class Stream:
            latency, closed = 0.05, False

            def __init__(self, **_): pass
            def start(self): pass
            def close(self): self.closed = True

            def write(self, piece):
                written.append(len(piece))
                time.sleep(0.02)

        async def go():
            speaker = live_audio.Speaker(talking.append, lambda samples: sizes.append(samples.size))
            job = asyncio.create_task(speaker.run("", print))
            speaker.add(b"\1\0" * 6000)
            await asyncio.sleep(0.15)
            self.assertEqual(talking[-1], True)     # the answer may go on
            speaker.complete()
            await asyncio.sleep(0.05)
            self.assertEqual(talking[-1], False)
            speaker.add(b"\1\0" * 60000)
            await asyncio.sleep(0.03)
            threading.Thread(target=speaker.drop).start()
            await asyncio.sleep(0.1)
            self.assertTrue(speaker.empty)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            return speaker.latency
        with mock.patch.object(live_audio, "sd", Obj(RawOutputStream=Stream)):
            self.assertEqual(asyncio.run(go()), 0.05)
        self.assertEqual(written[:2], [9600, 2400])
        self.assertLess(sum(written), 60000)

    def test_a_refused_device_gives_the_default(self):
        told = []

        def make(device):
            if device == 7:
                raise OSError("busy")
            return "default"
        with mock.patch.object(live_audio.audio_devices, "resolve", return_value=7):
            self.assertEqual(live_audio._open("Speaker", "Headset", make, told.append), "default")
        self.assertIn("Headset", told[0])


class TranscriptTests(unittest.TestCase):
    def test_pieces(self):
        for pieces, whole in ((["Hel", "lo there", "."], "Hello there."), (["Hello.", "How are you?"], "Hello. How are you?"),
                              (["No", " no", " no."], "No no no."), (["<ctrl46>", " \n"], ""), (["Done.", "Done."], "Done."),
                              (["Kate is open now.", " open now.", "is open now."], "Kate is open now. open now.")):
            heard = live_link.Transcript()
            for piece in pieces:
                heard.add(piece)
            self.assertEqual(heard.take(), whole)
            self.assertEqual(heard.text, "")


if __name__ == "__main__":
    unittest.main()
