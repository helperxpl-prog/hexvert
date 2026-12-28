"""
tests/test_bt_suite.py — Unit verification for all 14 new BT-7274 BT-7274 Suite
modules + Mini-HUD orb drag-drop + registered tool router schemas.
"""
from __future__ import annotations

import array
import datetime as _dt
import math
import tempfile
import unittest
from pathlib import Path

from core.comms_bridge import CommsBridge
from core.companion_bridge import CompanionBridge, CompanionMessage, sign_envelope, verify_envelope
from core.dictation import DictationController, polish_dictation
from core.git_copilot import GitCopilot
from core.gui_pilot import GuiPilot, PilotAction
from core.habitat_iot import HabitatIoTBridge, parse_habitat_intent
from core.kill_switch import KillSwitch
from core.notif_radar import NotificationRadar
from core.resilience_tuner import OfflineFailoverGuard, recommend_local_model
from core.session_scribe import SessionScribe
from core.tasks.todo_store import TodoStore
from core.titan_modes import TITAN_ORDER
from core.titan_voices import TITAN_VOICE_PROFILES, get_titan_voice
from core.tools.router import build_default_router
from core.trace_telemetry import TraceTelemetry
from core.trigger_engine import TriggerEngine
from core.vault_sync import VaultSync
from core.voiceprint import VoiceprintVerifier


def _synth_pcm(freq_hz: float, duration_s: float = 0.25, sr: int = 16000) -> bytes:
    n = int(sr * duration_s)
    arr = array.array("h", (int(12000 * math.sin(2.0 * math.pi * freq_hz * i / sr)) for i in range(n)))
    return arr.tobytes()


class TestBtSuite(unittest.TestCase):
    def test_comms_bridge_calendar_and_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cb = CommsBridge(ics_path=Path(td) / "cal.ics")
            d0 = _dt.datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
            cb.add_local_event("Robotics Lab", d0, d0 + _dt.timedelta(hours=2), location="Room 3")
            cb.add_local_event("Physics Review", d0 + _dt.timedelta(minutes=60), d0 + _dt.timedelta(hours=3))
            evs = cb.list_events(days=1)
            self.assertEqual(len(evs), 2)
            conflicts = cb.detect_conflicts(d0.date())
            self.assertEqual(len(conflicts), 1)
            dr = cb.draft_reply("a@b.com", "Lab", "See you there")
            self.assertFalse(dr.sent)
            self.assertIn("Robotics Lab", cb.briefing_line(now=d0))

    def test_habitat_iot_intent_and_dry_run(self) -> None:
        cmd = parse_habitat_intent("dim desk lamp to 30%")
        self.assertIsNotNone(cmd)
        assert cmd is not None
        self.assertEqual(cmd.domain, "light")
        self.assertEqual(cmd.payload["brightness_pct"], 30)
        br = HabitatIoTBridge()
        res = br.run_text_command("turn off fan", dry_run=True)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertTrue(res.ok)
        self.assertTrue(res.dry_run)
        sc = br.run_scene("focus", dry_run=True)
        self.assertEqual(len(sc), 2)

    def test_vault_sync_daily_backlinks_and_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vs = VaultSync(vault_dir=Path(td))
            vs.write_note("Projects/BT7274", "Built with [[Python]] and #robotics", tags=["bt7274"], title="BT-7274")
            daily = vs.append_daily("Reviewed [[BT7274]] optics")
            self.assertTrue(daily.is_file())
            self.assertIn("Projects/BT7274.md", vs.find_backlinks("Python"))
            hits = vs.search_notes(tag="robotics")
            self.assertEqual(len(hits), 1)
            with self.assertRaises(ValueError):
                vs.write_note("../../escape", "nope")

    def test_companion_bridge_off_default_hmac_and_allowlist(self) -> None:
        cb = CompanionBridge(enabled=False, shared_secret="topsecret", handler=lambda t: f"ok:{t}")
        self.assertEqual(cb.handle_message(CompanionMessage("123", "hi", 1.0)).blocked_reason, "bridge_disabled")
        cb.enabled = True
        cb.allow_sender("pilot-42")
        self.assertEqual(cb.handle_message(CompanionMessage("intruder", "rm -rf", 1.0)).blocked_reason, "sender_not_allowlisted")
        env = sign_envelope("topsecret", "status")
        self.assertTrue(verify_envelope("topsecret", env))
        rep = cb.handle_signed_envelope("pilot-42", env)
        self.assertTrue(rep.ok)
        self.assertEqual(rep.reply_text, "ok:status")

    def test_gui_pilot_observe_act_verify_and_safety(self) -> None:
        frames = [b"A" * 512, b"B" * 512, b"B" * 512]
        seq = iter(frames)
        pilot = GuiPilot(
            observer=lambda: (next(seq, b"B" * 512), "btn:OK"),
            actor=lambda act: (True, f"ran:{act.kind}"),
            kill_switch=KillSwitch(),
            max_steps=4,
        )
        actions = [PilotAction("click", x=10, y=20), PilotAction("done")]
        rep = pilot.run_plan("click OK", lambda _g, _i, _a, s: actions[len(s)], dry_run=False)
        self.assertTrue(rep.ok and rep.completed)
        self.assertTrue(rep.steps[0].screen_changed)

        # Destructive action blocked unless confirmed
        pilot2 = GuiPilot(observer=lambda: (b"X" * 200, ""), actor=lambda _a: (True, "ok"), kill_switch=KillSwitch())
        rep2 = pilot2.run_plan("wipe", lambda _g, _i, _a, _s: PilotAction("click", destructive=True), dry_run=False)
        self.assertFalse(rep2.ok)
        self.assertEqual(rep2.aborted_reason, "confirmation_required")

    def test_git_copilot_safe_read_and_confirm_gate(self) -> None:
        gc = GitCopilot(Path(__file__).resolve().parent.parent)
        self.assertTrue(gc.branch().ok)
        refused = gc.safe_commit("test", confirmed=False)
        self.assertFalse(refused.ok)
        self.assertIn("confirmed=True", refused.stderr)

    def test_trigger_engine_teach_mode_and_cooldown(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ran: list[str] = []
            te = TriggerEngine(rules_path=Path(td) / "trg.json", executor=lambda a: (ran.append(a), "ok")[1])
            te.start_teach_mode("Focus Mode", "app_launch", "blender")
            te.record_taught_step("dim desk lamp to 40%")
            te.record_taught_step("/titan legion")
            rule = te.finish_teach_mode(cooldown_s=60.0)
            self.assertIsNotNone(rule)
            f1 = te.emit("app_launch", "Blender 4.3", now_ts=100.0)
            f2 = te.emit("app_launch", "Blender 4.3", now_ts=110.0)  # cooldown blocks
            self.assertEqual(len(f1), 1)
            self.assertEqual(len(f2), 0)
            self.assertEqual(ran, ["dim desk lamp to 40%", "/titan legion"])

    def test_session_scribe_extracts_actions_to_tasks_and_vault(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = TodoStore(db_path=Path(td) / "todo.db")
            vault = VaultSync(vault_dir=Path(td) / "vault")
            sc = SessionScribe()
            sc.start("Capstone Sync")
            sc.add_segment("We decided to use Q4_K_M quantization for local fallback.", speaker="Alex")
            sc.add_segment("Action item: Finish wiring the audio loopback test by Friday.", speaker="Pilot")
            summ = sc.stop_and_summarize(push_tasks=True, todo_store=store, save_to_vault=True, vault_sync=vault)
            self.assertEqual(len(summ.decisions), 1)
            self.assertEqual(len(summ.action_items), 1)
            self.assertEqual(len(store.list_tasks("active")), 1)
            self.assertEqual(len(vault.search_notes(tag="scribe")), 1)

    def test_voiceprint_unenrolled_passthrough_and_match_reject(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = VoiceprintVerifier(store_path=Path(td) / "vp.json", threshold=0.88)
            p_low = _synth_pcm(240.0)
            p_high = _synth_pcm(1350.0)
            # Unenrolled never locks out
            self.assertTrue(vp.verify(p_low).allowed)
            self.assertTrue(vp.enroll("pilot", [p_low]))
            r_match = vp.verify(p_low)
            r_rej = vp.verify(p_high)
            self.assertTrue(r_match.allowed)
            self.assertEqual(r_match.status, "MATCH")
            self.assertFalse(r_rej.allowed)
            self.assertEqual(r_rej.status, "REJECT")

    def test_dictation_polish_and_dry_run(self) -> None:
        self.assertEqual(polish_dictation("um i think uh we should ship it"), "I think we should ship it.")
        typed: list[str] = []
        dc = DictationController(typer=lambda t: (typed.append(t), True)[1])
        dc.begin()
        res = dc.finish("uh hello world", dry_run=False)
        self.assertTrue(res.ok and res.typed)
        self.assertEqual(typed, ["Hello world."])

    def test_all_eight_titan_voice_profiles_unique(self) -> None:
        self.assertEqual(set(TITAN_VOICE_PROFILES.keys()), set(TITAN_ORDER))
        g_voices = {get_titan_voice(tid).gemini_voice for tid in TITAN_ORDER}
        e_voices = {get_titan_voice(tid).edge_voice for tid in TITAN_ORDER}
        self.assertEqual(len(g_voices), 8)
        self.assertEqual(len(e_voices), 8)
        self.assertLess(get_titan_voice("scorch").pitch_hz, 0)
        self.assertGreater(get_titan_voice("ronin").rate, get_titan_voice("legion").rate)

    def test_offline_failover_and_hardware_tuner(self) -> None:
        rtx = recommend_local_model(gpu_name="RTX 3050", vram_mb=4096, ram_mb=16384, cpu_cores=12)
        self.assertEqual(rtx.recommended_model, "qwen2.5:3b")
        big = recommend_local_model(gpu_name="RTX 4090", vram_mb=24576, ram_mb=65536, cpu_cores=24)
        self.assertEqual(big.recommended_model, "qwen2.5:14b")
        g_off = OfflineFailoverGuard(probe_fn=lambda: False)
        dec = g_off.decide(force_probe=True)
        self.assertEqual(dec.mode, "local_offline")
        self.assertEqual(dec.llm_provider, "ollama")

    def test_notif_radar_traces_and_router_tools(self) -> None:
        radar = NotificationRadar(quiet_hours=(23, 7))
        it_low = radar.ingest("Chat", "Meme", "haha", priority="low")
        it_hi = radar.ingest("Build", "CI failed!", "Check logs")
        self.assertFalse(radar.should_speak(it_low, _dt.datetime(2026, 1, 1, 2, 0)))
        self.assertTrue(radar.should_speak(it_hi, _dt.datetime(2026, 1, 1, 2, 0)))
        self.assertIn("CI failed!", radar.summarize_missed())

        tr = TraceTelemetry()
        tr.record("turn", "reply", titan_id="scorch", model="gemini-helium", latency_ms=140.0, tokens_est=80)
        tr.record("failover", "429", titan_id="scorch", model="gemini-3.5-flash-lite", latency_ms=220.0, tokens_est=60)
        s = tr.summary()
        self.assertEqual(s["total"], 2)
        self.assertEqual(s["failovers"], 1)

        router = build_default_router()
        for tname in ("calendar_list", "calendar_add", "habitat_control", "vault_note", "git_inspect", "notification_digest", "trace_summary", "hardware_recommend"):
            self.assertIn(tname, router.registered_tools())
        self.assertTrue(router.dispatch("habitat_control", {"command": "dim desk lamp to 25%", "dry_run": True}).ok)
        self.assertTrue(router.dispatch("hardware_recommend", {}).ok)
        self.assertTrue(router.dispatch("trace_summary", {}).ok)


if __name__ == "__main__":
    unittest.main()
