"""
tests/test_qol_and_tasks.py — Unit verification for BT-7274's Follow-Up Upgrade:
  - TodoStore SQLite CRUD, recurring task rollover (daily/weekdays/weekly/monthly/custom),
    snooze, natural lookup, clear completed, and reminder firing.
  - ToolRouter integration for add_task, list_tasks, complete_task, snooze_task, delete_task.
  - Titan cycling (`next_titan_id`) wrapping cleanly through all 8 Titans.
  - Privacy-filtered ClipboardRing (max 15, rejects API keys/Bearer/passwords/.env).
  - FocusTimer (25/5 progress, DND flag, break/done transitions).
  - ScratchpadStore (add/search/Markdown export).
  - Startup briefing, Diagnostics self-check, and safe session chat clear.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.briefing import DailyBriefingGate, build_startup_briefing
from core.chat_history import clear_session_chat_buffer, export_chat_markdown, search_chat_lines
from core.clipboard_ring import ClipboardRing
from core.diagnostics import run_self_check
from core.focus_timer import FocusTimer
from core.notes import ScratchpadStore
from core.tasks.todo_store import TodoStore, compute_next_due, cycle_priority
from core.titan_modes import TITAN_ORDER
from core.titan_switcher_ui import SHORT_ROLES, next_titan_id
from core.tools.router import build_default_router


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class TestTodoStoreAndReminders(unittest.TestCase):
    def test_recurring_rollover_snooze_and_reminder_firing(self) -> None:
        ref = datetime(2026, 12, 28, 18, 0, 0)  # Monday
        self.assertEqual(compute_next_due("2026-12-28T18:00:00", "daily", now=ref), "2026-12-29T18:00:00")
        self.assertEqual(compute_next_due("2026-12-28T18:00:00", "weekly", now=ref), "2027-01-04T18:00:00")
        self.assertEqual(compute_next_due("2026-12-28T18:00:00", "monthly", now=ref), "2027-01-28T18:00:00")
        self.assertEqual(compute_next_due("2026-12-28T18:00:00", "every 3d", now=ref), "2026-12-31T18:00:00")
        # Friday -> weekdays skips weekend to Monday
        fri = datetime(2026, 12, 25, 18, 0, 0)
        self.assertEqual(compute_next_due("2026-12-25T18:00:00", "weekdays", now=fri), "2026-12-28T18:00:00")

        now_holder = {"dt": ref}
        reminded = []
        with tempfile.TemporaryDirectory() as td:
            store = TodoStore(
                db_path=Path(td) / "bt_tasks.db",
                on_remind_fn=lambda it: reminded.append(it),
                now_fn=lambda: now_holder["dt"],
            )
            t1 = store.add_task("Finish physics notes", due_at="2026-12-28T17:00:00", priority="high", recurrence="daily", tags=["school"])
            t2 = store.add_task("Check render", due_at="2026-12-28T18:30:00")
            self.assertEqual(cycle_priority("low"), "normal")
            self.assertEqual(cycle_priority("critical"), "low")

            # Reminder fires once for overdue task
            fired = store.poll_reminders()
            self.assertEqual([t.id for t in fired], [t1.id])
            self.assertEqual(store.poll_reminders(), [])

            # Snooze moves due_at forward and resets reminded_at
            sn = store.snooze_task("physics", minutes=30)
            self.assertEqual(sn.status, "snoozed")
            self.assertIsNone(sn.reminded_at)

            # Completing recurring task rolls due_at forward & stays pending
            rolled = store.complete_task("physics")
            self.assertEqual(rolled.status, "pending")
            self.assertEqual(rolled.due_at, "2026-12-29T18:30:00")

            # Completing one-off task marks done; clear_completed removes only done
            done_t2 = store.complete_task(t2.id)
            self.assertEqual(done_t2.status, "done")
            self.assertEqual(store.clear_completed(), 1)
            self.assertEqual(len(store.list_tasks("active")), 1)

    def test_tool_router_exposes_all_five_task_tools(self) -> None:
        router = build_default_router()
        names = set(router.registered_tools())
        for tool in ("add_task", "list_tasks", "complete_task", "snooze_task", "delete_task"):
            self.assertIn(tool, names)


class TestTitanCyclingAndQoL(unittest.TestCase):
    def test_titan_cycling_and_short_roles(self) -> None:
        cur = TITAN_ORDER[0]
        seen = [cur]
        for _ in range(len(TITAN_ORDER) - 1):
            cur = next_titan_id(cur)
            seen.append(cur)
        self.assertEqual(seen, list(TITAN_ORDER))
        self.assertEqual(next_titan_id(seen[-1]), TITAN_ORDER[0])
        self.assertEqual(set(SHORT_ROLES.keys()), set(TITAN_ORDER))

    def test_clipboard_ring_max_15_and_filters_secrets(self) -> None:
        ring = ClipboardRing(max_items=15)
        self.assertFalse(ring.push("OPENAI_API_KEY=sk-proj-1234567890abcdefghijklmnop"))
        self.assertFalse(ring.push("Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abcdef"))
        self.assertFalse(ring.push("AIzaSyA12345678901234567890123456"))
        for i in range(18):
            self.assertTrue(ring.push(f"safe snippet #{i}"))
        entries = ring.list_entries()
        self.assertEqual(len(entries), 15)
        self.assertEqual(entries[0].text, "safe snippet #17")

    def test_focus_timer_notes_briefing_diagnostics_and_chat_history(self) -> None:
        clk = _FakeClock(0.0)
        ft = FocusTimer(clock_fn=clk)
        ft.start(25.0, break_minutes=5.0, task_id=1, task_title="Math HW")
        self.assertTrue(ft.dnd_active)
        clk.advance(12.5 * 60.0)
        snap = ft.snapshot()
        self.assertAlmostEqual(snap.progress, 0.5, places=2)
        clk.advance(13.0 * 60.0)
        self.assertEqual(ft.snapshot().phase, "break")
        self.assertFalse(ft.dnd_active)
        clk.advance(6.0 * 60.0)
        self.assertEqual(ft.snapshot().phase, "done")

        with tempfile.TemporaryDirectory() as td:
            sp = ScratchpadStore(db_path=Path(td) / "notes.db")
            sp.add_note("Buy jumper wires for ESP32")
            self.assertEqual(len(sp.search_notes("esp32")), 1)
            md = sp.export_markdown(Path(td) / "notes.md")
            self.assertIn("jumper wires", md.read_text(encoding="utf-8"))

            chat = ["You: hi", "BT-7274: Ready, Pilot."]
            self.assertEqual(len(search_chat_lines(chat, "pilot")), 1)
            cmd = export_chat_markdown(chat, Path(td) / "chat.md")
            self.assertIn("Ready, Pilot.", cmd.read_text(encoding="utf-8"))
            self.assertEqual(clear_session_chat_buffer(chat), 2)
            self.assertEqual(chat, [])

            store = TodoStore(db_path=Path(td) / "tasks.db")
            store.add_task("Revise optics")
            b = build_startup_briefing(todo_store=store)
            self.assertIn("task(s) today", b)
            gate = DailyBriefingGate(enabled=True)
            self.assertTrue(gate.should_fire_today())
            self.assertFalse(gate.should_fire_today())

        checks = run_self_check()
        self.assertGreaterEqual(len(checks), 10)
        for c in checks:
            self.assertIn(c.status, ("OK", "WARN", "OFF"))


if __name__ == "__main__":
    unittest.main()
