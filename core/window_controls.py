"""What the main window's switches do: floating panels, wake word, push-to-talk, start at login, desktop icon."""
from __future__ import annotations

import logging
import sys
import threading

from PySide6.QtCore import QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget

from core import panels
from core.paths import resource_path

log = logging.getLogger("hexvert.window")


class WindowControls:
    """Mixed into the main window, which gives `_log`, `_log_sig`, `_wake_dl_sig`, `_customize_overlay` and the callbacks."""

    _floating: dict[str, QWidget]
    _ptt_shortcut: QShortcut | None = None

    def _say(self, text: str, good: bool = True) -> None:
        self._log.append_log(f"{'SYS' if good else 'ERR'}: {text}")

    # ── floating panels ──
    def _float(self, name: str, panel: QWidget, height: int | None = None) -> None:
        """Show a panel in the middle of the window, in place of an earlier one of the same kind."""
        self._unfloat(name)
        window = self.centralWidget()
        panel.adjustSize()
        if height:
            panel.resize(panel.width(), height)
        panel.move(max(0, (window.width() - panel.width()) // 2), max(0, (window.height() - panel.height()) // 2))
        panel.show()
        panel.raise_()
        self.__dict__.setdefault("_floating", {})[name] = panel

    def _unfloat(self, name: str) -> None:
        old = self.__dict__.setdefault("_floating", {}).pop(name, None)
        if old is not None:
            old.hide()
            old.deleteLater()

    def _open_audio_devices(self) -> None:
        panel = panels.AudioDeviceOverlay(self.centralWidget())
        panel.picked.connect(self._audio_devices_changed)
        self._float("audio", panel)

    def _audio_devices_changed(self) -> None:
        self._say("Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    def _open_memory_panel(self) -> None:
        self._float("memory", panels.MemoryOverlay(self.centralWidget()))

    def _open_plugin_manager(self) -> None:
        self._float("plugins", panels.PluginManagerOverlay(self.get_plugins() if self.get_plugins else [], self.centralWidget()))

    def _open_plugin_settings(self) -> None:
        forms = self.get_plugin_settings() if self.get_plugin_settings else []
        window = self.centralWidget()
        self._float("plugin settings", panels.PluginSettingsOverlay(forms, window), min(560, window.height() - 16))

    # ── are you sure? ──
    def _show_confirm_banner(self, title: str, detail: str) -> None:
        banner = panels.ConfirmBanner(title, detail, self.centralWidget())
        banner.answered.connect(self._on_confirm_answered)
        self._float("confirm", banner)

    def _hide_confirm_banner(self) -> None:
        self._unfloat("confirm")

    def _on_confirm_answered(self, accepted: bool) -> None:
        from core import confirm
        self._hide_confirm_banner()         # first, because a yes may turn the computer off
        try:
            confirm.resolve(accepted)
        except Exception as error:
            log.exception("The confirmed action failed")
            self._say(f"Confirmation failed — {error}", good=False)

    # ── wake word ──
    def _wake_state(self) -> dict:
        """{"ready": it is installed, "enabled": it is switched on, "awake": listening now}"""
        if self.wake_get_state:
            return dict(self.wake_get_state())
        from core.wake_word import is_ready
        from memory.config_manager import get_wake_word_enabled
        return {"ready": is_ready(), "enabled": get_wake_word_enabled(), "awake": True}

    def _toggle_wake_word(self) -> None:
        now = self._wake_state()
        if now["ready"]:
            self._set_wake_word(not now["enabled"])
        elif not self.__dict__.get("_wake_installing"):
            self._wake_installing = True
            threading.Thread(target=self._install_wake_word, daemon=True, name="hexvert-wake-install").start()

    def _set_wake_word(self, on: bool) -> None:
        if self.on_wake_toggle:
            self.on_wake_toggle(on)

    def _install_wake_word(self) -> None:
        """Runs beside the window; the first time it fetches the package and the phrase."""
        from core.wake_word import install_and_download
        try:
            good, message = install_and_download(logger=lambda text: self._log_sig.emit(f"SYS: {text}"))
        except Exception as error:
            good, message = False, str(error)
        self._wake_dl_sig.emit(good, message)

    def _on_wake_install_done(self, good: bool, message: str) -> None:
        self._wake_installing = False
        self._say("Wake word ready." if good else f"Wake word setup failed: {message}")
        if good:
            self._set_wake_word(True)
        if self._customize_overlay is not None:
            self._customize_overlay.show_wake_word(good)

    # ── push-to-talk ──
    def _toggle_ptt(self) -> None:
        from memory import config_manager as config
        on, reach = not config.get_push_to_talk_enabled(), None
        if self.on_push_to_talk:
            try:
                reach = self.on_push_to_talk(on)
            except Exception as error:
                self._say(f"Push-to-talk failed — {error}", good=False)
                on = False
        config.save_push_to_talk_enabled(on)
        self._apply_ptt_shortcut(on and reach != "global")

    def _apply_ptt_shortcut(self, needed: bool) -> None:
        """Where the key cannot be watched everywhere, it works while this window is in front.

        Qt tells of a shortcut being pressed but not of it being let go. A held key is reported again and again,
        so the microphone closes shortly after the last report.
        """
        if self._ptt_shortcut is not None:
            self._ptt_shortcut.setEnabled(needed)
        elif needed:
            from core.hotkey import qt_sequence
            closing = QTimer(self, singleShot=True, interval=420)
            closing.timeout.connect(lambda: self._ptt_hold(False))
            self._ptt_shortcut = QShortcut(QKeySequence(qt_sequence()), self, autoRepeat=True)
            self._ptt_shortcut.activated.connect(lambda: (self._ptt_hold(True), closing.start()))
        if not needed:
            self._ptt_hold(False)

    def _ptt_hold(self, held: bool) -> None:
        if callable(self.ptt_hold):
            self.ptt_hold(held)

    # ── the computer around it ──
    def _check_autostart(self) -> bool:
        from core.platform import get_platform_adapter
        try:
            return get_platform_adapter().is_autostart_enabled()
        except Exception as error:
            log.debug("Start at login could not be read: %s", error)
            return False

    def _toggle_autostart(self) -> None:
        from core.platform import get_platform_adapter
        self._report(lambda: get_platform_adapter().set_autostart(not self._check_autostart(), resource_path("main.py"),
                                                                  assistant_name=self._assistant_name), "Auto-start")

    def _create_desktop_shortcut(self) -> None:
        from core.platform import get_platform_adapter
        icon = resource_path("config/hexvert.ico" if sys.platform == "win32" else "config/hexvert.png")
        self._report(lambda: get_platform_adapter().create_desktop_shortcut(resource_path("main.py"), icon if icon.exists() else None), "Shortcut")

    def _report(self, work, what: str) -> None:
        try:
            result = work()
        except Exception as error:
            self._say(f"{what} failed — {error}", good=False)
        else:
            self._say(result.message, good=result.ok)
