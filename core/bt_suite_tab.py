"""
core/bt_suite_tab.py — Lazy-Loaded Settings Tab for All BT-7274 Suite Features.

Provides crisp, reactive, theme-aware controls inside `CustomizeOverlay`:
  - Live active Titan + voice profile banner
  - Clear glowing ON / dim OFF toggles for Auto-Switch, Titan Voices,
    Switch Chimes, and Offline Failover
  - Manual override hold slider + working `♪ Test Chime` and `🔊 Test Voice` buttons
  - Obsidian / Markdown Vault folder picker + Home Assistant URL & masked token
  - Voiceprint status/clear, Calendar event count, Trigger Rules count
  - Local Eval/Trace Telemetry card + inline status feedback line
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Optional

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import (
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QSlider,
        QVBoxLayout,
        QWidget,
    )

    _QT_OK = True
except Exception:
    _QT_OK = False
    QWidget = object  # type: ignore[assignment,misc]


def _default_cfg_path() -> Optional[Path]:
    try:
        from core.paths import get_api_keys_path
        return get_api_keys_path()
    except Exception:
        return None


def load_bt_suite_prefs(config_path: Optional[Path] = None) -> dict:
    path = config_path or _default_cfg_path()
    defaults = {
        "auto_switch_titan": True,
        "titan_override_sec": 120,
        "titan_voice_identity": True,
        "titan_chime_enabled": True,
        "auto_offline_failover": True,
        "vault_dir": "",
        "ha_url": "",
        "imap_host": "",
        "imap_user": "",
    }
    try:
        if path and Path(path).is_file():
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            saved = raw.get("bt_suite")
            if isinstance(saved, dict):
                defaults.update({k: saved[k] for k in defaults if k in saved})
    except Exception:
        pass
    return defaults


def save_bt_suite_prefs(updates: dict, config_path: Optional[Path] = None) -> bool:
    path = config_path or _default_cfg_path()
    if not path:
        return False
    try:
        p = Path(path)
        data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        if not isinstance(data, dict):
            data = {}
        cur = data.get("bt_suite")
        if not isinstance(cur, dict):
            cur = {}
        # Never persist secrets/tokens/passwords inside bt_suite prefs dict
        for k, v in updates.items():
            if any(bad in k.lower() for bad in ("token", "pass", "secret", "key")):
                continue
            cur[k] = v
        data["bt_suite"] = cur
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


if _QT_OK:
    class BtSuiteSettingsWidget(QWidget):  # type: ignore[misc]
        """Clean, reactive Settings widget for all BT-7274 Suite features."""

        def __init__(self, *, input_style: str = "", accent: str = "#00e5ff", parent=None) -> None:
            super().__init__(parent)
            self._input_style = input_style or (
                "QLineEdit { background: #010e1a; color: #e0f7fc; border: 1px solid #144460; "
                "border-radius: 4px; padding: 3px 6px; }"
            )
            self._accent = accent
            self._prefs = load_bt_suite_prefs()
            self._toggle_btns: list[QPushButton] = []
            self.setStyleSheet("background: transparent;")
            self._build_ui()

        def _mk_btn(self, text: str) -> QPushButton:
            b = QPushButton(text)
            b.setFixedHeight(26)
            b.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                f"QPushButton {{ background: #041320; color: {self._accent}; border: 1px solid #1a4b68; "
                f"border-radius: 4px; padding: 0 9px; }} "
                f"QPushButton:hover {{ border-color: {self._accent}; background: rgba(255,255,255,0.06); }}"
            )
            return b

        def _accent_rgba(self, alpha: float) -> str:
            h = self._accent.lstrip("#")
            if len(h) == 6:
                try:
                    return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {alpha:.2f})"
                except Exception:
                    pass
            return f"rgba(0, 229, 255, {alpha:.2f})"

        def _style_toggle(self, b: QPushButton, active: bool) -> None:
            if active:
                b.setStyleSheet(
                    f"QPushButton {{ background: {self._accent_rgba(0.18)}; color: {self._accent}; "
                    f"border: 1.5px solid {self._accent}; border-radius: 4px; padding: 0 8px; }}"
                )
            else:
                b.setStyleSheet(
                    "QPushButton { background: #040c14; color: #647b8c; "
                    "border: 1px solid #183042; border-radius: 4px; padding: 0 8px; } "
                    f"QPushButton:hover {{ border-color: {self._accent}; color: #b8d8e8; }}"
                )

        def _mk_toggle(self, label: str, key: str) -> QPushButton:
            val = bool(self._prefs.get(key, True))
            b = QPushButton(f"● {label}: {'ON' if val else 'OFF'}" if val else f"○ {label}: OFF")
            b.setFixedHeight(28)
            b.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setProperty("pref_key", key)
            b.setProperty("pref_label", label)
            b.setProperty("pref_val", val)
            self._style_toggle(b, val)

            def _flip() -> None:
                nv = not bool(b.property("pref_val"))
                b.setProperty("pref_val", nv)
                b.setText(f"● {label}: ON" if nv else f"○ {label}: OFF")
                self._style_toggle(b, nv)
                self._prefs[key] = nv
                ok = save_bt_suite_prefs({key: nv})
                self._set_feedback(f"{label} -> {'ON' if nv else 'OFF'}" + ("" if ok else " (session only)"))

            b.clicked.connect(_flip)
            self._toggle_btns.append(b)
            return b

        def _set_feedback(self, msg: str) -> None:
            if hasattr(self, "_feedback_lbl"):
                self._feedback_lbl.setText(msg)

        def _build_ui(self) -> None:
            lay = QVBoxLayout(self)
            lay.setContentsMargins(6, 6, 6, 6)
            lay.setSpacing(7)

            hdr = QLabel("BT-7274 SUITE // VOICES, CHIMES, AUTOMATION & TRACE EVALS")
            hdr.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            hdr.setStyleSheet(f"color: {self._accent}; background: transparent;")
            lay.addWidget(hdr)

            # Live active Titan + voice profile readout
            self._titan_voice_lbl = QLabel("")
            self._titan_voice_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            self._titan_voice_lbl.setStyleSheet(
                f"color: #e8f8ff; background: #041320; border: 1px solid #144460; border-radius: 4px; padding: 5px 7px;"
            )
            lay.addWidget(self._titan_voice_lbl)

            # Row 1: Core glowing toggles
            r1 = QHBoxLayout(); r1.setSpacing(6)
            r1.addWidget(self._mk_toggle("Auto-Switch", "auto_switch_titan"))
            r1.addWidget(self._mk_toggle("Titan Voices", "titan_voice_identity"))
            r1.addWidget(self._mk_toggle("Switch Chimes", "titan_chime_enabled"))
            r1.addWidget(self._mk_toggle("Offline Failover", "auto_offline_failover"))
            lay.addLayout(r1)

            # Row 2: Manual override cooldown + Test Chime + Test Voice
            r2 = QHBoxLayout(); r2.setSpacing(6)
            cd_val = int(self._prefs.get("titan_override_sec", 120))
            self._cd_lbl = QLabel(f"Override hold: {cd_val}s")
            self._cd_lbl.setFont(QFont("Segoe UI", 7))
            self._cd_lbl.setStyleSheet("color: #88c0d0; background: transparent;")
            r2.addWidget(self._cd_lbl)
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(30, 600)
            sl.setValue(cd_val)
            sl.valueChanged.connect(
                lambda v: (
                    self._cd_lbl.setText(f"Override hold: {v}s"),
                    save_bt_suite_prefs({"titan_override_sec": int(v)}),
                )
            )
            r2.addWidget(sl, 1)

            chime_btn = self._mk_btn("♪ Test Chime")
            chime_btn.clicked.connect(self._test_chime)
            r2.addWidget(chime_btn)

            voice_btn = self._mk_btn("🔊 Test Voice")
            voice_btn.clicked.connect(self._test_voice)
            r2.addWidget(voice_btn)
            lay.addLayout(r2)

            # Row 3: Obsidian / Markdown Vault picker
            r3 = QHBoxLayout(); r3.setSpacing(6)
            self._vault_edit = QLineEdit(str(self._prefs.get("vault_dir") or os.getenv("BT_VAULT_DIR", "")))
            self._vault_edit.setPlaceholderText("Obsidian / Markdown Vault directory...")
            self._vault_edit.setFixedHeight(26)
            self._vault_edit.setStyleSheet(self._input_style)
            r3.addWidget(self._vault_edit, 1)
            v_btn = self._mk_btn("Browse Vault")
            v_btn.clicked.connect(self._pick_vault)
            r3.addWidget(v_btn)
            lay.addLayout(r3)

            # Row 4: Smart Home (Home Assistant)
            r4 = QHBoxLayout(); r4.setSpacing(6)
            self._ha_url = QLineEdit(str(self._prefs.get("ha_url") or os.getenv("BT_HA_URL", "")))
            self._ha_url.setPlaceholderText("Home Assistant URL (e.g. http://homeassistant.local:8123)")
            self._ha_url.setFixedHeight(26)
            self._ha_url.setStyleSheet(self._input_style)
            self._ha_url.editingFinished.connect(
                lambda: (save_bt_suite_prefs({"ha_url": self._ha_url.text().strip()}), self._set_feedback("Saved Home Assistant URL."))
            )
            r4.addWidget(self._ha_url, 1)
            self._ha_tok = QLineEdit()
            self._ha_tok.setEchoMode(QLineEdit.EchoMode.Password)
            self._ha_tok.setPlaceholderText("HA Token (session env)")
            self._ha_tok.setFixedHeight(26)
            self._ha_tok.setStyleSheet(self._input_style)
            self._ha_tok.editingFinished.connect(
                lambda: (os.environ.__setitem__("BT_HA_TOKEN", self._ha_tok.text().strip()), self._set_feedback("HA token loaded for this session."))
            )
            r4.addWidget(self._ha_tok)
            lay.addLayout(r4)

            # Row 5: Voiceprint + Triggers + Calendar
            r5 = QHBoxLayout(); r5.setSpacing(6)
            self._vp_lbl = QLabel("")
            self._vp_lbl.setFont(QFont("Segoe UI", 7))
            self._vp_lbl.setStyleSheet("color: #88c0d0; background: transparent;")
            r5.addWidget(self._vp_lbl, 1)
            vp_clr = self._mk_btn("Clear Voiceprints")
            vp_clr.clicked.connect(self._clear_vp)
            r5.addWidget(vp_clr)
            lay.addLayout(r5)

            # Row 6: Local Eval & Trace Telemetry card
            self._stats_lbl = QLabel("")
            self._stats_lbl.setWordWrap(True)
            self._stats_lbl.setFont(QFont("Courier New", 7))
            self._stats_lbl.setStyleSheet(
                "color: #d8f4ff; background: #010d18; border: 1px solid #0f3249; border-radius: 4px; padding: 6px;"
            )
            lay.addWidget(self._stats_lbl)

            # Inline status + Refresh row
            ref_row = QHBoxLayout()
            self._feedback_lbl = QLabel("Ready — click Test Chime or Test Voice to preview active Titan.")
            self._feedback_lbl.setFont(QFont("Segoe UI", 7))
            self._feedback_lbl.setStyleSheet(f"color: {self._accent}; background: transparent;")
            ref_row.addWidget(self._feedback_lbl, 1)
            ref_btn = self._mk_btn("↻ Refresh Status")
            ref_btn.clicked.connect(lambda: (self.refresh_status(), self._set_feedback("Status refreshed.")))
            ref_row.addWidget(ref_btn)
            lay.addLayout(ref_row)

            lay.addStretch()
            self.refresh_status()

        def _test_chime(self) -> None:
            try:
                from core.titan_chimes import play_titan_chime
                from core.titan_modes import get_titan_manager
                ch = get_titan_manager().active
                play_titan_chime(ch.titan_id)
                self._set_feedback(f"Played {ch.hud_name} tactical chime.")
            except Exception as exc:
                self._set_feedback(f"Chime error: {exc}")

        def _test_voice(self) -> None:
            try:
                from core.titan_modes import get_titan_manager
                from core.titan_voices import get_titan_voice
                from core.tts import create_tts_player

                ch = get_titan_manager().active
                prof = get_titan_voice(ch.titan_id)
                self._set_feedback(f"Speaking sample as {ch.hud_name} ({prof.gemini_voice} / {prof.rate:.2f}x)...")
                line = ch.switch_line

                def _run() -> None:
                    try:
                        player = create_tts_player({
                            "tts_engine": "os_tts",
                            "titan_id": ch.titan_id,
                            "use_titan_voice": True,
                        })
                        player.speak(line)
                    except Exception:
                        pass

                threading.Thread(target=_run, daemon=True, name="bt-voice-preview").start()
            except Exception as exc:
                self._set_feedback(f"Voice preview error: {exc}")

        def _pick_vault(self) -> None:
            folder = QFileDialog.getExistingDirectory(self, "Select Obsidian / Markdown Vault")
            if folder:
                self._vault_edit.setText(folder)
                os.environ["BT_VAULT_DIR"] = folder
                save_bt_suite_prefs({"vault_dir": folder})
                self._set_feedback(f"Vault set: {folder}")

        def _clear_vp(self) -> None:
            try:
                from core.voiceprint import get_voiceprint_verifier
                get_voiceprint_verifier().clear()
                self.refresh_status()
                self._set_feedback("Cleared enrolled voiceprints.")
            except Exception as exc:
                self._set_feedback(f"Clear failed: {exc}")

        def refresh_status(self) -> None:
            try:
                from core.titan_modes import get_titan_manager
                from core.titan_voices import get_titan_voice
                ch = get_titan_manager().active
                prof = get_titan_voice(ch.titan_id)
                self._accent = ch.palette.primary
                self._titan_voice_lbl.setText(
                    f"ACTIVE: {ch.hud_name} ({ch.class_name})  •  LIVE VOICE: {prof.gemini_voice}  •  "
                    f"RATE: {prof.rate:.2f}x  •  PITCH: {prof.pitch_hz:+d}Hz"
                )
                for tb in self._toggle_btns:
                    self._style_toggle(tb, bool(tb.property("pref_val")))
            except Exception:
                self._titan_voice_lbl.setText("ACTIVE: BT-7274")

            try:
                from core.voiceprint import get_voiceprint_verifier
                users = get_voiceprint_verifier().enrolled_users
                vp_txt = f"Voiceprint: {len(users)} enrolled ({', '.join(users)})" if users else "Voiceprint: UNENROLLED (open)"
            except Exception:
                vp_txt = "Voiceprint: unavailable"
            try:
                from core.trigger_engine import get_trigger_engine
                vp_txt += f"  •  Rules: {len(get_trigger_engine().list_rules())}"
            except Exception:
                pass
            try:
                from core.comms_bridge import get_comms_bridge
                vp_txt += f"  •  Events today: {len(get_comms_bridge().list_events(days=1))}"
            except Exception:
                pass
            self._vp_lbl.setText(vp_txt)

            lines: list[str] = []
            try:
                from core.resilience_tuner import detect_hardware_profile
                hp = detect_hardware_profile()
                lines.append(f"HW TUNER : {hp.gpu_name} ({hp.vram_mb} MB VRAM, {hp.ram_mb} MB RAM) -> {hp.recommended_model} {hp.recommended_quant}")
            except Exception:
                lines.append("HW TUNER : unavailable")
            try:
                from core.trace_telemetry import get_trace_telemetry
                s = get_trace_telemetry().summary()
                lines.append(
                    f"TRACES   : total={s['total']} ok_rate={s['ok_rate']*100:.0f}% "
                    f"avg={s['avg_latency_ms']}ms p95={s.get('p95_latency_ms', 0)}ms failovers={s['failovers']}"
                )
            except Exception:
                lines.append("TRACES   : unavailable")
            try:
                from core.audio_loopback import discover_loopback_devices
                lbs = discover_loopback_devices()
                lines.append(f"LOOPBACK : {len(lbs)} monitor device(s) detected")
            except Exception:
                pass
            self._stats_lbl.setText("\n".join(lines))
else:
    class BtSuiteSettingsWidget:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass

        def refresh_status(self) -> None:
            pass


__all__ = [
    "BtSuiteSettingsWidget",
    "load_bt_suite_prefs",
    "save_bt_suite_prefs",
]
