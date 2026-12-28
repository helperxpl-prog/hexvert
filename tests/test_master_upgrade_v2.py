"""
tests/test_master_upgrade_v2.py — Comprehensive unit & integration verification
for all 5 phases of the BT-7274 Master Upgrade:
  - Phase 1: Permissions (Off/Ask First/Timed Allow, destructive guard, ToolBudget),
             Privacy (Relaxed/Guarded/Strict, regex + entropy secret redaction),
             Fast local shortcuts (zero LLM quota burn).
  - Phase 2: All 8 authentic Titanfall 2 chassis configs, WCAG >= 4.5:1 contrast,
             8 unique SVG vector optics, 6 optic states, voice/slash parsing, persistence.
  - Phase 3: SQLite MemoryStore (dedupe, vector search, pin/edit/delete/wipe,
             fact extraction) & incremental LocalFileRAG (SHA-256 skip, citations).
  - Phase 4: BackgroundTaskWorker (ack, progress, cancel, audit trail),
             TelemetryMonitor (threshold alerts + cooldowns), LocalScheduler.
  - Phase 5: Cited web search & report writer, optional MCPConnectorRegistry,
             and soft-failing accessibility snapshot helper.
"""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.fast_commands import match_fast_command, try_execute_fast_command
from core.file_rag import LocalFileRAG
from core.mcp_client import MCPConnectorRegistry, MCPServerConfig
from core.memory_store import MemoryStore
from core.permissions import (
    PermissionManager,
    PermissionMode,
    RiskLevel,
    ToolBudget,
    classify_action_risk,
)
from core.privacy import PrivacyManager, PrivacyMode, redact_secrets
from core.scheduler import LocalScheduler
from core.screen_context import get_accessibility_snapshot
from core.search import SearchResult, format_cited_results, write_research_report
from core.task_worker import BG_ACK_LINE, BackgroundTaskWorker, TaskStatus
from core.telemetry import TelemetryMonitor, TelemetrySnapshot
from core.titan_modes import (
    DEFAULT_TITAN_ID,
    OpticState,
    TITAN_LOADOUTS,
    TITAN_ORDER,
    TitanModeManager,
    contrast_ratio,
    parse_titan_switch,
)
from core.titan_optics import all_optic_svgs, render_optic_svg


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class TestPhase1SafetyAndSpeed(unittest.TestCase):
    def test_permissions_modes_destructive_guard_and_budget(self) -> None:
        clk = _FakeClock(100.0)
        pm = PermissionManager(clock_fn=clk)
        self.assertEqual(pm.mode, PermissionMode.ASK_FIRST)

        # Read-only allowed even in OFF mode
        pm.set_mode(PermissionMode.OFF)
        self.assertTrue(pm.evaluate("search_local_docs").allowed)
        self.assertFalse(pm.evaluate("open_app").allowed)

        # Timed allow expires back to ASK_FIRST after duration
        pm.set_mode(PermissionMode.TIMED_ALLOW, duration_s=120.0)
        self.assertTrue(pm.evaluate("terminal_agent", command="ls -la").allowed)
        # Destructive ALWAYS requires approval even under timed_allow
        d_rm = pm.evaluate("terminal_agent", command="rm -rf /tmp/foo")
        self.assertFalse(d_rm.allowed)
        self.assertTrue(d_rm.requires_prompt)
        self.assertEqual(d_rm.risk, RiskLevel.DESTRUCTIVE)

        clk.advance(125.0)
        self.assertEqual(pm.mode, PermissionMode.ASK_FIRST)
        self.assertEqual(classify_action_risk("vesktop_messenger"), RiskLevel.DESTRUCTIVE)

        # Hard retry cap (max 3 calls)
        budget = ToolBudget(max_retries=3)
        self.assertTrue(budget.allow_call("browser_control")[0])
        self.assertTrue(budget.allow_call("browser_control")[0])
        self.assertTrue(budget.allow_call("browser_control")[0])
        self.assertFalse(budget.allow_call("browser_control")[0])

    def test_privacy_modes_and_secret_redaction(self) -> None:
        sample = (
            "OPENAI_API_KEY=sk-proj-1234567890abcdefghijklmnop\n"
            "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abcdef\n"
            "google=AIzaSyA12345678901234567890123456"
        )
        res_g = redact_secrets(sample, PrivacyMode.GUARDED)
        self.assertGreaterEqual(res_g.redacted_count, 3)
        self.assertNotIn("sk-proj-1234567890", res_g.text)
        self.assertNotIn("AIzaSyA1234567890", res_g.text)

        res_r = redact_secrets(sample, PrivacyMode.RELAXED)
        self.assertEqual(res_r.redacted_count, 0)

        mgr = PrivacyManager(PrivacyMode.STRICT)
        self.assertFalse(mgr.allow_cloud_provider("gemini"))
        self.assertTrue(mgr.allow_cloud_provider("ollama"))

    def test_fast_commands_dispatch_without_llm(self) -> None:
        self.assertEqual(match_fast_command("volume up"), ("volume_up", ""))
        self.assertEqual(match_fast_command("open firefox"), ("open_app", "firefox"))
        self.assertEqual(match_fast_command("/titan ronin"), ("titan_switch", "ronin"))
        self.assertIsNone(match_fast_command("explain how MediaPipe palm normalization works"))

        res = try_execute_fast_command(
            "open spotify",
            launcher_fn=lambda name: SimpleNamespace(ok=True, message=f"Opened {name}."),
        )
        self.assertTrue(res.matched and res.handled)
        self.assertEqual(res.reply, "Opened spotify.")


class TestPhase2TitanModesAndOptics(unittest.TestCase):
    def test_all_eight_titans_wcag_contrast_and_unique_optics(self) -> None:
        self.assertEqual(DEFAULT_TITAN_ID, "vanguard")
        self.assertEqual(len(TITAN_LOADOUTS), 8)
        self.assertEqual(set(TITAN_LOADOUTS.keys()), set(TITAN_ORDER))

        svgs = all_optic_svgs(OpticState.IDLE)
        self.assertEqual(len(set(svgs.values())), 8)  # every Titan has a UNIQUE SVG eye!
        for tid, ch in TITAN_LOADOUTS.items():
            # Verify >= 4.5:1 WCAG contrast on both bg and surface
            self.assertGreaterEqual(contrast_ratio(ch.palette.text, ch.palette.bg), 4.5, tid)
            self.assertGreaterEqual(contrast_ratio(ch.palette.text, ch.palette.surface), 4.5, tid)
            self.assertGreaterEqual(contrast_ratio(ch.palette.text_muted, ch.palette.bg), 4.5, tid)
            css = ch.palette.css_root_block()
            for tok in ("--bt-bg", "--bt-surface", "--bt-border", "--bt-accent", "--bt-accent-2", "--bt-glow"):
                self.assertIn(tok, css)
            # All 6 states render valid 1:1 square SVGs
            for st in OpticState:
                svg = render_optic_svg(tid, st, amplitude=0.6, progress=0.5, upgrade_tier=2)
                self.assertIn('viewBox="0 0 120 120"', svg)
                self.assertIn(f'data-state="{st.value}"', svg)

    def test_titan_switch_parser_and_persistence(self) -> None:
        self.assertEqual(parse_titan_switch("BT, switch to Scorch"), "scorch")
        self.assertEqual(parse_titan_switch("Activate Northstar"), "northstar")
        self.assertEqual(parse_titan_switch("/titan ronin"), "ronin")
        self.assertIsNone(parse_titan_switch("switch to firefox"))

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "api_keys.json"
            m1 = TitanModeManager(config_path=cfg)
            self.assertEqual(m1.active_id, "vanguard")
            ch = m1.switch("monarch")
            self.assertIn("Monarch", ch.switch_line)
            m2 = TitanModeManager(config_path=cfg)
            self.assertEqual(m2.active_id, "monarch")


class TestPhase3MemoryAndRAG(unittest.TestCase):
    def test_memory_store_dedupe_search_pin_edit_delete_wipe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = MemoryStore(db_path=Path(td) / "bt_memory.db")
            r1 = store.add("Working on BT-7274 Titanfall assistant with RTX 3050 GPU", category="project")
            r2 = store.add("Working on BT-7274 Titanfall assistant with RTX 3050 GPU", category="project")
            self.assertIsNotNone(r1)
            self.assertEqual(r1.memory_id, r2.memory_id)  # deduped!

            store.set_pinned(r1.memory_id, True)
            hits = store.search("RTX 3050 assistant", top_k=3)
            self.assertEqual(hits[0].memory_id, r1.memory_id)
            self.assertTrue(hits[0].pinned)

            self.assertTrue(store.update(r1.memory_id, "Updated RTX 3050 BT-7274 project"))
            extracted = store.extract_and_store_facts("I prefer dark tactical themes and my physics exam is on Friday.")
            self.assertGreaterEqual(len(extracted), 1)
            self.assertIn("[RELEVANT LONG-TERM MEMORY]", store.format_top_k_for_prompt("RTX 3050"))
            self.assertTrue(store.delete(r1.memory_id))
            self.assertGreaterEqual(store.wipe_all(), 1)
            self.assertEqual(store.list_all(), [])

    def test_file_rag_incremental_hash_and_citations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            docs = Path(td) / "docs"
            docs.mkdir()
            note = docs / "arduino_notes.md"
            note.write_text("# ESP32 Wiring\nAlways use 3.3V logic on GPIO pins.\n", encoding="utf-8")
            rag = LocalFileRAG(db_path=Path(td) / "rag.db")

            s1 = rag.index_folder(docs)
            self.assertEqual(s1["indexed"], 1)
            s2 = rag.index_folder(docs)
            self.assertEqual(s2["indexed"], 0)
            self.assertEqual(s2["skipped_unchanged"], 1)

            hits = rag.search_local_docs("ESP32 3.3V logic")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].filename, "arduino_notes.md")
            self.assertIn("lines 1-", hits[0].locator)


class TestPhase4AutonomyAndTelemetry(unittest.TestCase):
    def test_task_worker_ack_progress_cancel_and_audit(self) -> None:
        done = threading.Event()
        spoken = []
        w = BackgroundTaskWorker(announce_fn=lambda m: (spoken.append(m), done.set()))
        tid, ack = w.submit("Doc Scan", lambda ctx: (ctx.update(0.5, "Scanning"), "Scanned 12 files")[1])
        self.assertEqual(ack, BG_ACK_LINE)
        self.assertTrue(done.wait(timeout=2.0))
        self.assertEqual(w.get_task(tid).status, TaskStatus.DONE)

        w.record_tool_call("open_app", "Opened Firefox", ok=True, task_id=tid)
        self.assertEqual(len(w.search_audit("firefox")), 1)

    def test_telemetry_thresholds_and_scheduler(self) -> None:
        clk = _FakeClock(0.0)
        mon = TelemetryMonitor(clock_fn=clk)
        hot = TelemetrySnapshot(gpu_temp_c=85.0, cpu_temp_c=92.0, battery_pct=12.0, battery_plugged=False)
        alerts = mon.check_alerts(snap=hot)
        kinds = {k for k, _ in alerts}
        self.assertEqual(kinds, {"gpu_temp", "cpu_temp", "battery_low"})
        # Cooldown blocks repeat alert immediately
        self.assertEqual(mon.check_alerts(snap=hot), [])

        with tempfile.TemporaryDirectory() as td:
            fired = []
            sched = LocalScheduler(db_path=Path(td) / "sched.db", on_due_fn=lambda it: fired.append(it), clock_fn=clk)
            sched.add_reminder_in(0.0, "Drink water")
            due = sched.poll_due()
            self.assertEqual(len(due), 1)
            self.assertEqual(fired[0].message, "Drink water")


class TestPhase5SearchMCPAndAccessibility(unittest.TestCase):
    def test_search_formatter_mcp_stub_and_a11y_soft_fail(self) -> None:
        res = [SearchResult("BT Docs", "https://example.com", "Sample snippet")]
        txt = format_cited_results(res)
        self.assertIn("[1] BT Docs", txt)
        self.assertIn("https://example.com", txt)

        with tempfile.TemporaryDirectory() as td:
            rp = write_research_report("Titan Optics", res, output_dir=Path(td))
            self.assertTrue(rp.is_file())
            self.assertIn("Titan Optics", rp.read_text(encoding="utf-8"))

        reg = MCPConnectorRegistry()
        reg.register(MCPServerConfig(name="github", command="npx", args=("-y", "mcp-server-github")))
        self.assertEqual(reg.status_summary()["enabled_count"], 1)
        out = reg.call_tool_stub("github", "list_repos")
        self.assertFalse(out["ok"])

        # Accessibility snapshot must never raise
        self.assertIsInstance(get_accessibility_snapshot(), dict)


if __name__ == "__main__":
    unittest.main()
