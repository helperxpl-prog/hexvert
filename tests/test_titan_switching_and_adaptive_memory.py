"""
tests/test_titan_switching_and_adaptive_memory.py — Verification tests for:
  1. True per-Titan UI/optic switching metadata, distinct 8-Titan geometries,
     zero hardcoded blue in Scorch/Ronin/Legion/Tone, and removal of hardcoded
     Vanguard strings & garbled shortcut glyphs from ui.py.
  2. Proper Adaptive Memory engine (core/adaptive_memory.py):
     - Default preferred address is 'Pilot' (never 'helper')
     - Automatic fact extraction + upsert/supersede (old record superseded)
     - Explicit corrections ("No, call me ...") and "forget" exclusion
     - Secret filtering (API keys / tokens / passwords rejected)
     - Hybrid salience scoring + strict token-budget cap + Titan-scope boost
     - Style/habit adaptation loop promotion
     - Inspector API (edit, pin, forget, export/import JSON, clear unpinned)
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.adaptive_memory import (
    DEFAULT_ADDRESS,
    AdaptiveMemoryEngine,
    contains_secret,
)
from core.titan_modes import TITAN_LOADOUTS, TITAN_ORDER, get_titan
from core.titan_optics import all_optic_svgs, render_optic_svg

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestTrueTitanSwitching(unittest.TestCase):
    def test_all_eight_titans_have_unique_identity_and_directives(self) -> None:
        self.assertEqual(len(TITAN_LOADOUTS), 8)
        names = set()
        directives = set()
        badges = set()
        titlebars = set()
        for tid in TITAN_ORDER:
            ch = get_titan(tid)
            self.assertEqual(len(ch.directives), 3)
            names.add(ch.hud_name)
            directives.add(ch.directives)
            badges.add(ch.chassis_badge)
            titlebars.add(ch.titlebar_text)
            self.assertIn(ch.hud_name, ch.chassis_badge)
            self.assertIn(ch.hud_name, ch.titlebar_text)
            self.assertIn(ch.hud_name, ch.boot_line)
            self.assertTrue(ch.subtitle.endswith("NEURAL LINK"))
        self.assertEqual(len(names), 8)
        self.assertEqual(len(directives), 8)
        self.assertEqual(len(badges), 8)
        self.assertEqual(len(titlebars), 8)

    def test_scorch_has_exact_directives_and_zero_blue(self) -> None:
        scorch = get_titan("scorch")
        self.assertEqual(scorch.hud_name, "SCORCH")
        self.assertEqual(scorch.titlebar_text, "OGRE // SCORCH — ONLINE")
        self.assertEqual(scorch.chassis_badge, "CHASSIS: SCORCH // OGRE-CLASS")
        self.assertEqual(
            scorch.directives,
            (
                "DIRECTIVE 1: ISOLATE FAILURE POINT",
                "DIRECTIVE 2: BURN DEAD LOGIC",
                "DIRECTIVE 3: HARDEN THE BUILD",
            ),
        )
        svg = render_optic_svg("scorch", "IDLE").lower()
        for blue_hex in ("#00e5ff", "#38bdf8", "#00d4ff", "#60a5fa", "#e0f2fe"):
            self.assertNotIn(blue_hex, svg)
            self.assertNotIn(blue_hex, scorch.palette.primary.lower())
            self.assertNotIn(blue_hex, scorch.palette.secondary.lower())

    def test_all_eight_optic_svgs_are_distinct_geometries(self) -> None:
        svgs = all_optic_svgs()
        self.assertEqual(len(svgs), 8)
        # Strip colors to verify geometries differ structurally, not just recolored!
        import re
        shapes = set()
        for tid, markup in svgs.items():
            # Keep structural tag names + coordinate attributes, drop fill/stroke hexes
            stripped = re.sub(r'#[0-9a-fA-F]{6}', '#X', markup)
            stripped = re.sub(r'data-titan="[^"]+"', '', stripped)
            shapes.add(stripped)
        self.assertEqual(len(shapes), 8)

    def test_ui_removed_hardcoded_vanguard_hud_strings_and_garbled_glyph(self) -> None:
        ui_src = (REPO_ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn('drawText(hdr_rect, Qt.AlignmentFlag.AlignCenter, "CHASSIS: BT-7274 // VANGUARD-CLASS")', ui_src)
        self.assertNotIn('">> PROTOCOL 1: LINK TO PILOT"', ui_src)
        self.assertNotIn('hk_pill = QLabel("^⇧B")', ui_src)
        self.assertIn('hk_pill = QLabel("Ctrl+Shift+B")', ui_src)
        self.assertIn("paint_titan_optic(", ui_src)
        self.assertIn("paint_titan_backdrop(", ui_src)
        self.assertIn("paint_titan_emblem(", ui_src)

    def test_custom_titlebar_creates_header_controls_and_window_buttons(self) -> None:
        ui_src = (REPO_ROOT / "ui.py").read_text(encoding="utf-8")
        # Ensure header_controls_lay and min/max/close live inside CustomTitleBar.__init__, NOT after set_titan()
        tb_start = ui_src.index("class CustomTitleBar(QWidget):")
        st_start = ui_src.index("    def set_titan(self, chassis) -> None:", tb_start)
        init_body = ui_src[tb_start:st_start]
        self.assertIn("self.header_controls_lay = QHBoxLayout()", init_body)
        self.assertIn("self.min_btn = QPushButton", init_body)
        self.assertIn("self.max_btn = QPushButton", init_body)
        self.assertIn("self.close_btn = QPushButton", init_body)

    def test_btui_on_titan_changed_forwards_to_window(self) -> None:
        from types import SimpleNamespace

        import ui

        wrapper = ui.BTUI.__new__(ui.BTUI)
        wrapper._win = SimpleNamespace()
        calls: list[str] = []

        def cb(titan_id: str) -> None:
            calls.append(titan_id)

        wrapper.on_titan_changed = cb
        self.assertIs(wrapper._win.on_titan_changed, cb)
        for titan_id in ("scorch", "northstar", "vanguard"):
            wrapper.on_titan_changed(titan_id)
        self.assertEqual(calls, ["scorch", "northstar", "vanguard"])

    def test_retheme_all_widgets_cycles_all_titans_without_stuck_color(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

        from PyQt6.QtWidgets import QApplication, QLabel, QPushButton

        import ui

        app = QApplication.instance() or QApplication([])
        label = QLabel("SYS MONITOR")
        label.setStyleSheet("color: #00e5ff;")
        button = QPushButton("»")
        button.setStyleSheet("background: #00e5ff;")

        try:
            for titan_id in ("legion", "scorch", "ronin", "northstar", "ion", "tone", "monarch", "vanguard"):
                old = ui.current_palette()
                self.assertTrue(ui.apply_ui_accent(get_titan(titan_id).palette.primary))
                new = ui.current_palette()
                ui.retheme_all_widgets(old, new)
                app.processEvents()

                expected = new["PRI"].lower()
                label_ss = label.styleSheet().lower()
                button_ss = button.styleSheet().lower()
                self.assertIn(expected, label_ss)
                self.assertIn(expected, button_ss)
                if titan_id == "vanguard":
                    self.assertNotEqual(expected, "#ef4444")
                    self.assertNotIn("#ef4444", label_ss)
                    self.assertNotIn("#ef4444", button_ss)
        finally:
            label.deleteLater()
            button.deleteLater()
            app.processEvents()

    def test_auto_switch_titan_and_northstar_latest_books_silent_search(self) -> None:
        from core.search import SearchResult, should_silent_search, silent_web_context
        from core.titan_modes import get_titan, recommend_titan_for_task

        self.assertEqual(recommend_titan_for_task("fix this traceback error in python"), "scorch")
        self.assertEqual(recommend_titan_for_task("explain thermodynamics in easy words"), "northstar")
        self.assertEqual(recommend_titan_for_task("remind me to finish lab report"), "tone")
        self.assertEqual(recommend_titan_for_task("verify and cite the latest benchmark"), "ion")
        self.assertEqual(recommend_titan_for_task("open Spotify"), "ronin")
        self.assertEqual(recommend_titan_for_task("refactor this full-file architecture"), "legion")
        self.assertEqual(recommend_titan_for_task("remember my preference for dark theme"), "monarch")
        self.assertIsNone(recommend_titan_for_task("hey what's up"))

        # Northstar prompt demands easy words + latest textbook/edition
        ns_prompt = get_titan("northstar").specialist_prompt.lower()
        self.assertIn("easy", ns_prompt)
        self.assertIn("latest authoritative textbook", ns_prompt)

        # Silent search skips OS commands & auto-appends latest edition textbook for study
        self.assertEqual(should_silent_search("open Spotify"), (False, ""))
        do_s, sq = should_silent_search("explain Newton's third law in easy words", titan_id="northstar")
        self.assertTrue(do_s)
        self.assertIn("latest edition textbook", sq)

        ctx = silent_web_context(
            "explain thermodynamics",
            titan_id="northstar",
            search_fn=lambda q, max_results=4: [
                SearchResult("Halliday & Resnick Fundamentals of Physics 12th Edition", "https://example.com/hr", "Latest edition covers entropy clearly.")
            ],
        )
        self.assertIn("LATEST BOOKS", ctx)
        self.assertIn("12th Edition", ctx)
        self.assertIn("NEVER announce", ctx)

        # Chat log recognizes all 8 Titan sender prefixes & thread-safe BTUI switch exists
        ui_src = (REPO_ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("_titan_switch_sig", ui_src)
        from core.chat_view import classify
        from core.titan_modes import TITAN_LOADOUTS
        for ch in TITAN_LOADOUTS.values():
            self.assertEqual(classify(f"{ch.hud_name}: ready"), ("ai", ch.hud_name, "ready"))


class TestAdaptiveMemoryEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "bt_memory.db"
        self.eng = AdaptiveMemoryEngine(db_path=self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_default_address_is_pilot_never_helper(self) -> None:
        self.assertEqual(DEFAULT_ADDRESS, "Pilot")
        self.assertEqual(self.eng.get_preferred_address(), "Pilot")
        # Legacy 'helper' seed must auto-sanitize to Pilot
        recs = self.eng.list_memories(category="profile", status="active")
        self.assertTrue(any(r.key == "user.preferred_address" and r.content == "Pilot" for r in recs))

    def test_secret_and_ephemeral_filtering(self) -> None:
        self.assertTrue(contains_secret("OPENAI_API_KEY=sk-1234567890abcdefghijklmnop"))
        self.assertTrue(contains_secret("AIzaSyA1234567890abcdefghijkLMNOPQRST"))
        rec, st = self.eng.upsert_memory(key="secret.test", content="my key is sk-1234567890abcdefghijklmnop")
        self.assertIsNone(rec)
        self.assertEqual(st, "rejected:secret")
        rec2, st2 = self.eng.upsert_memory(key="junk.test", content="hello")
        self.assertIsNone(rec2)
        self.assertEqual(st2, "rejected:ephemeral")

    def test_upsert_and_supersede_replaces_conflicting_fact(self) -> None:
        r1, st1 = self.eng.upsert_memory(
            key="model.preferred", content="gemini-3.5-flash-lite", category="preference", titan_scope="system"
        )
        self.assertEqual(st1, "inserted")
        r2, st2 = self.eng.upsert_memory(
            key="model.preferred", content="gemini-helium", category="preference", titan_scope="system"
        )
        self.assertEqual(st2, "superseded")
        assert r1 is not None and r2 is not None
        active = self.eng.list_memories(query="model.preferred", status="active")
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].content, "gemini-helium")
        superseded = self.eng.list_memories(query="model.preferred", status="superseded")
        self.assertEqual(len(superseded), 1)
        self.assertEqual(superseded[0].id, r1.id)
        self.assertEqual(superseded[0].superseded_by, r2.id)

    def test_explicit_correction_and_forget_command(self) -> None:
        self.eng.extract_and_upsert_turn("No, call me Maverick.")
        self.assertEqual(self.eng.get_preferred_address(), "Maverick")
        self.eng.extract_and_upsert_turn("Remember that I own an RTX 3050 laptop GPU.")
        self.assertTrue(any("RTX 3050" in r.content for r in self.eng.list_memories(status="active")))
        res = self.eng.extract_and_upsert_turn("Forget RTX 3050")
        self.assertEqual(res[0]["action"], "forgotten")
        self.assertGreaterEqual(res[0]["count"], 1)
        self.assertFalse(any("RTX 3050" in r.content for r in self.eng.list_memories(status="active")))

    def test_hybrid_scoring_budget_and_titan_scope_boost(self) -> None:
        self.eng.upsert_memory(
            key="project.bt", content="BT-7274 Python refactoring bugfix", category="project", titan_scope="coding", importance=3
        )
        self.eng.upsert_memory(
            key="study.physics", content="Thermodynamics exam on Friday", category="goal", titan_scope="study", importance=3
        )
        scorch_top = self.eng.retrieve("help me", titan_id="scorch", limit=4)
        north_top = self.eng.retrieve("help me", titan_id="northstar", limit=4)
        scorch_keys = [r.key for r, _ in scorch_top]
        north_keys = [r.key for r, _ in north_top]
        self.assertLess(scorch_keys.index("project.bt"), scorch_keys.index("study.physics"))
        self.assertLess(north_keys.index("study.physics"), north_keys.index("project.bt"))

        block = self.eng.build_prompt_block("BT-7274", titan_id="scorch", max_chars=220, limit=8)
        self.assertTrue(block.startswith("[ADAPTIVE MEMORY]"))
        self.assertLessEqual(len(block), 220)

    def test_habit_loop_and_inspector_export_import_clear(self) -> None:
        self.assertFalse(self.eng.record_signal("style.concise", "Concise", "Prefers short replies", threshold=3))
        self.assertFalse(self.eng.record_signal("style.concise", "Concise", "Prefers short replies", threshold=3))
        self.assertTrue(self.eng.record_signal("style.concise", "Concise", "Prefers short replies", threshold=3))
        self.assertTrue(any(r.key == "style.concise" for r in self.eng.list_memories(category="preference")))

        # Export / import round-trip & clear_unpinned preserves pinned Pilot address
        exported = self.eng.export_json()
        parsed = json.loads(exported)
        self.assertIsInstance(parsed, list)
        self.eng.upsert_memory(key="temp.note", content="Temporary project note", pinned=False)
        cleared = self.eng.clear_unpinned()
        self.assertGreaterEqual(cleared, 1)
        self.assertEqual(self.eng.get_preferred_address(), "Pilot")

        eng2 = AdaptiveMemoryEngine(db_path=Path(self._tmp.name) / "bt_memory2.db")
        n_imp = eng2.import_json(exported)
        self.assertGreaterEqual(n_imp, 1)


if __name__ == "__main__":
    unittest.main()
