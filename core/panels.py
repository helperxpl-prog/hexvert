"""The panels that float over the window: confirmation, sound devices, memory, add-ons and their settings."""
from __future__ import annotations

import html
import logging
import threading

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QTextEdit,
                               QVBoxLayout, QWidget)

from core.theme import C
from core.widgets import mono

log = logging.getLogger("hexvert.panels")


# ── the pieces ──────────────────────────────────────────────────────────────
def words(text: str, size: int = 8, colour: str | None = None, *, bold: bool = False, wrap: bool = False) -> QLabel:
    label = QLabel(text)
    label.setFont(mono(size, bold))
    label.setWordWrap(wrap)
    label.setStyleSheet(f"color: {colour or C.TEXT}; background: transparent;")
    return label


def line(margin: str = "2px 0") -> QFrame:
    made = QFrame()
    made.setFrameShape(QFrame.Shape.HLine)
    made.setStyleSheet(f"color: {C.BORDER}; margin: {margin};")
    return made


def button_css(text: str, edge: str, *, back: str = "transparent", hover: str = "", more: str = "") -> str:
    return (f"QPushButton {{ background: {back}; color: {text}; border: 1px solid {edge}; border-radius: 3px; {more} }}"
            + (f" QPushButton:hover {{ {hover} }}" if hover else ""))


def quiet_css(text: str | None = None) -> str:
    return button_css(text or C.TEXT_MED, C.BORDER, hover=f"color: {C.TEXT}; border-color: {C.BORDER_B};")


def main_css(back: str = "transparent") -> str:
    return button_css(C.PRI, C.PRI_DIM, back=back, hover=f"background: {C.PRI_GHO}; border-color: {C.PRI};")


def danger_css() -> str:
    return button_css(C.RED, C.RED, back="rgba(255, 23, 68, 0.12)", hover=f"background: rgba(255, 23, 68, 0.28); color: {C.WHITE};")


def on_css() -> str:
    return button_css(C.GREEN, C.GREEN_D, back="#001a08", hover="background: #002010;")


def button(text: str, css: str, pressed=None, *, size: int = 9, bold: bool = False, height: int = 30, width: int | None = None,
           tip: str = "") -> QPushButton:
    made = QPushButton(text)
    made.setFont(mono(size, bold))
    made.setFixedHeight(height)
    if width:
        made.setFixedWidth(width)
    made.setCursor(Qt.CursorShape.PointingHandCursor)
    made.setStyleSheet(css)
    made.setToolTip(tip)
    if pressed:
        made.clicked.connect(lambda _checked=False: pressed())
    return made


def _field_css(kind: str, hover: str = "") -> str:
    return f"{kind} {{ background: #000d12; color: {C.TEXT}; border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }} {hover}"


def choice_css() -> str:
    return _field_css("QComboBox", f"QComboBox:hover {{ border-color: {C.BORDER_B}; }} QComboBox QAbstractItemView {{ background: #000d12; "
                                   f"color: {C.TEXT}; selection-background-color: {C.PRI_GHO}; border: 1px solid {C.BORDER}; }}")


class Panel(QWidget):
    """A framed panel over the window. It is in no layout, so it says itself which part of the window to draw again."""

    WIDE = 460
    BACK = "rgba(0, 6, 10, 245)"
    EDGE = "BORDER_B"

    def __init__(self, title: str = "", parent=None, *, spacing: int = 6, sides: int = 20):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("FloatingPanel")
        self.setStyleSheet(f"QWidget#FloatingPanel {{ background: {self.BACK}; border: 1px solid {getattr(C, self.EDGE)}; border-radius: 6px; }}")
        self.setFixedWidth(self.WIDE)
        self.rows = QVBoxLayout(self)
        self.rows.setContentsMargins(sides, 16, sides, 16)
        self.rows.setSpacing(spacing)
        if title:
            self.rows.addWidget(words(title, 12, C.PRI, bold=True))
            self.rows.addWidget(line())

    def buttons(self, *made: QPushButton) -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        for one in made:
            row.addWidget(one)
        self.rows.addLayout(row)

    def _uncover(self) -> None:
        if self.parentWidget() is not None:
            self.parentWidget().update(self.geometry())

    def hideEvent(self, event) -> None:
        self._uncover()
        super().hideEvent(event)


# ── are you sure? ───────────────────────────────────────────────────────────
class ConfirmBanner(Panel):
    """Asks the person before something that cannot be taken back.

    Only a click answers. The model is not told how to press this button, so it cannot say yes to itself, and
    the conversation goes on while the question stands.
    """

    answered = Signal(bool)
    BACK = "rgba(14, 3, 0, 250)"
    EDGE = "ACC"
    WIDE = 430

    def __init__(self, title: str, detail: str, parent=None):
        super().__init__(parent=parent, spacing=8)
        detail = detail or ""
        preview = "\n" in detail or len(detail) > 160
        if preview:
            self.setFixedWidth(510)
        self.rows.addWidget(words("⚠  DRY-RUN PREVIEW — CONFIRM" if preview else "⚠  CONFIRM", 11, C.ACC, bold=True))
        self.rows.addWidget(words(title, 10, bold=True, wrap=True))
        if preview:
            self.rows.addWidget(self._changes(detail))
        elif detail:
            self.rows.addWidget(words(detail, colour=C.TEXT_MED, wrap=True))
        yes = button("▸  CONFIRM", button_css(C.ACC, C.ACC, hover="background: rgba(255,107,0,40);"), lambda: self.answered.emit(True),
                     bold=True, height=32)
        no = button("CANCEL", quiet_css(), lambda: self.answered.emit(False), height=32)
        self.buttons(yes, no)
        no.setDefault(True)             # Enter without reading means no
        no.setFocus()

    @staticmethod
    def _changes(detail: str) -> QTextEdit:
        box = QTextEdit()
        box.setReadOnly(True)
        box.setFont(mono())
        box.setPlainText(detail)
        box.setFixedHeight(max(90, min(200, 20 + 16 * detail.count("\n"))))
        box.setStyleSheet(f"QTextEdit {{ background: #01070e; color: {C.TEXT}; border: 1px solid {C.BORDER}; border-radius: 4px; padding: 6px; }}")
        return box


# ── microphone and speakers ─────────────────────────────────────────────────
class AudioDeviceOverlay(Panel):
    """Which microphone Hexvert listens to and which speakers it talks through."""

    picked = Signal()                   # only when something was changed
    _found = Signal(object)

    def __init__(self, parent=None):
        super().__init__("🎧  AUDIO DEVICES", parent)
        from core import audio_devices
        from memory import config_manager as config
        self._chosen = {"input": config.get_input_device() or "", "output": config.get_output_device() or ""}
        self._in_box = self._choice("MICROPHONE — what Hexvert hears you with")
        self.rows.addSpacing(4)
        self._out_box = self._choice("SPEAKERS — what Hexvert talks through")
        known = {kind: audio_devices.get_cached_devices(kind) for kind in self._chosen}
        self._fill(known)
        if None in known.values():      # the first search can take seconds, so the panel opens without it
            self._found.connect(self._fill)
            audio_devices.prefetch(on_done=self._found.emit)
        self.rows.addSpacing(6)
        self.rows.addWidget(words("Applying reconnects the session. Your conversation is kept.", colour=C.TEXT_DIM, wrap=True))
        self.buttons(button("▸  APPLY", main_css(), self._apply, bold=True, height=32), button("CLOSE", quiet_css(), self.hide, height=32))

    def _choice(self, title: str) -> QComboBox:
        self.rows.addWidget(words(title, colour=C.TEXT_DIM))
        box = QComboBox()
        box.setFont(mono(9))
        box.setFixedHeight(30)
        box.setStyleSheet(choice_css())
        self.rows.addWidget(box)
        return box

    def _fill(self, found: dict) -> None:
        from core.audio_devices import DEFAULT_LABEL
        for kind, box in (("input", self._in_box), ("output", self._out_box)):
            names = (found or {}).get(kind)
            wanted = box.currentData() if box.count() else self._chosen[kind]
            box.clear()
            box.addItem(DEFAULT_LABEL, "")
            for name in names or ():
                box.addItem(name, name)
            if box.findData(wanted) < 0:
                box.addItem(wanted if names is None else f"{wanted}  (not connected)", wanted)
            box.setCurrentIndex(box.findData(wanted))

    def _apply(self) -> None:
        from memory import config_manager as config
        now = {"input": self._in_box.currentData() or "", "output": self._out_box.currentData() or ""}
        config.save_input_device(now["input"])
        config.save_output_device(now["output"])
        self.hide()
        if now != self._chosen:         # reconnecting for nothing would only interrupt
            self.picked.emit()


# ── what is remembered ──────────────────────────────────────────────────────
class MemoryOverlay(Panel):
    """Every fact that is stored about the person, with a cross to forget it."""

    WIDE = 520
    BACK = "rgba(0, 6, 10, 246)"

    def __init__(self, parent=None):
        super().__init__(parent=parent, spacing=0)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self._page: QWidget | None = None
        self._rebuild()

    def _rebuild(self) -> None:
        """Put a whole new page in place of the old one."""
        from memory.memory_manager import all_entries_for_ui
        facts = all_entries_for_ui()
        before, old = self.geometry(), self._page
        self._page = page = QWidget(objectName="MemoryPage")
        page.setStyleSheet("QWidget#MemoryPage { background: transparent; }")
        rows = QVBoxLayout(page)
        rows.setContentsMargins(20, 16, 20, 16)
        rows.setSpacing(5)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(words("🧠  WHAT Hexvert REMEMBERS", 12, C.PRI, bold=True), 1)
        tip = "Clear all stored personal info & memory facts"
        if facts:
            top.addWidget(button("🗑  WIPE", danger_css(), self._wipe_all, size=8, bold=True, height=22, width=72, tip=tip))
        rows.addLayout(top)
        rows.addWidget(line())
        rows.addWidget(words(f"{len(facts)} stored facts — newest first. Nothing here is sent anywhere; it lives in memory/long_term.json "
                             "on this machine.", colour=C.TEXT_DIM, wrap=True))
        rows.addWidget(self._list(facts) if facts else words("Nothing stored yet.", 9, C.TEXT_MED))
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        if facts:
            bottom.addWidget(button("🗑  WIPE ALL MEMORY", danger_css(), self._wipe_all, size=8, bold=True, tip=tip))
        bottom.addWidget(button("CLOSE", quiet_css(), self.hide))
        rows.addLayout(bottom)
        if old is not None:
            self.rows.removeWidget(old)
            old.hide()
            old.deleteLater()
        self.rows.addWidget(page)
        self._fit(before)
        QTimer.singleShot(0, self, lambda: self._fit(before))        # the height is only certain once the page was shown

    def _list(self, facts: list[dict]) -> QScrollArea:
        inner = QWidget()
        rows = QVBoxLayout(inner)
        rows.setContentsMargins(6, 6, 6, 6)
        rows.setSpacing(3)
        for fact in facts:
            rows.addWidget(self._fact(fact))
        rows.addStretch()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFixedHeight(min(420, 34 * len(facts) + 10))
        area.setStyleSheet(f"QScrollArea {{ border: 1px solid {C.BORDER}; border-radius: 3px; background: transparent; }}")
        area.setWidget(inner)
        return area

    def _fact(self, fact: dict) -> QWidget:
        made = QWidget()
        row = QHBoxLayout(made)
        row.setSpacing(6)
        name, value = html.escape(fact["key"].replace("_", " ")), html.escape(str(fact["value"]))
        row.addWidget(words(f"<b>{name}</b> <span style='color:{C.TEXT_MED}'>— {value}</span>", wrap=True), 1)
        row.addWidget(words(f"{fact['category'][:4]} · {fact['updated'] or '—'}", colour=C.TEXT_DIM))
        cross = button_css(C.TEXT_DIM, C.BORDER, hover=f"color: {C.RED}; border-color: {C.RED};")
        row.addWidget(button("✕", cross, lambda: self._forget(fact["category"], fact["key"]), size=8, bold=True, height=20, width=20,
                             tip="Forget this"))
        return made

    def _fit(self, before: QRect) -> None:
        """As tall as the page, and in the middle of the window."""
        self.rows.activate()
        self.adjustSize()
        window = self.parentWidget()
        if window is not None:
            self.move(max(0, (window.width() - self.width()) // 2), max(0, (window.height() - self.height()) // 2))
            window.update(before.united(self.geometry()))

    # The page holds the very button that was pressed, so it is replaced after the press is over.
    def _forget(self, category: str, key: str) -> None:
        from memory.memory_manager import forget
        forget(key, category)
        QTimer.singleShot(0, self, self._rebuild)

    def _wipe_all(self) -> None:
        from memory import memory_manager
        memory_manager.save_memory(memory_manager._empty_memory())
        QTimer.singleShot(0, self, self._rebuild)


# ── add-ons ─────────────────────────────────────────────────────────────────
class PluginManagerOverlay(Panel):
    """The add-ons that were found, each with a switch."""

    WIDE = 420

    def __init__(self, plugins: list[dict], parent=None):
        super().__init__("🧩  PLUGIN MANAGER", parent)
        if not plugins:
            self.rows.addWidget(words("No plugins found in /plugins.", colour=C.TEXT_DIM))
        for plugin in plugins:
            self.rows.addLayout(self._row(plugin))
        self.rows.addSpacing(4)
        self.rows.addWidget(button("CLOSE", quiet_css(), self.hide))
        self.adjustSize()

    def _row(self, plugin: dict) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        name, works = plugin["name"], plugin["valid"]
        label = words(name if works else f"{name}  (⚠ {plugin['file']})", colour=C.TEXT if works else C.TEXT_DIM)
        label.setToolTip(plugin["description"] if works else plugin["error"])
        row.addWidget(label, 1)
        if works:
            switch = button("", "", size=8, bold=True, height=24, width=72)
            switch.clicked.connect(lambda: self._switch(name, switch))
            self._show(switch, plugin["enabled"])
        else:
            switch = button("BROKEN", button_css(C.TEXT_DIM, C.BORDER), size=8, bold=True, height=24, width=72)
            switch.setEnabled(False)
        row.addWidget(switch)
        return row

    @staticmethod
    def _show(switch: QPushButton, on: bool) -> None:
        switch.setText("ON" if on else "OFF")
        switch.setStyleSheet(on_css() if on else quiet_css(C.TEXT_DIM))

    def _switch(self, name: str, switch: QPushButton) -> None:
        from memory import config_manager as config
        on = not config.get_plugin_enabled(name)
        config.save_plugin_enabled(name, on)
        self._show(switch, on)


class _Entry:
    """One setting of an add-on: the widget for it, and how to read it."""

    def __init__(self, field: dict, stored):
        self.key = field["key"]
        self.label = str(field.get("label") or self.key)
        kind = str(field.get("type") or "text").lower()
        value = field.get("default") if stored is None else stored
        make = {"choice": self._choice, "toggle": self._toggle}.get(kind, self._text)
        self.widget, self.read = make(field, value, kind)

    @staticmethod
    def _choice(field, value, _kind):
        box = QComboBox()
        box.addItems([str(option) for option in field.get("options", ())])
        box.setFont(mono(9))
        box.setFixedHeight(30)
        box.setStyleSheet(choice_css().replace("padding: 4px 8px", "padding: 2px 8px"))
        if value is not None:
            box.setCurrentText(str(value))
        return box, box.currentText

    @staticmethod
    def _toggle(_field, value, _kind):
        switch = button("", "", size=8, bold=True, height=28)
        switch.setCheckable(True)

        def show(on: bool) -> None:
            switch.setText("ON" if on else "OFF")
            switch.setStyleSheet(button_css(C.PRI, C.PRI, back=C.PRI_GHO) if on else button_css(C.TEXT_MED, C.BORDER))
        switch.toggled.connect(show)
        switch.setChecked(bool(value))
        show(bool(value))
        return switch, switch.isChecked

    @staticmethod
    def _text(field, value, kind):
        box = QLineEdit("" if value is None else str(value))
        box.setFont(mono(10))
        box.setFixedHeight(30)
        box.setStyleSheet(_field_css("QLineEdit", f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}"))
        box.setPlaceholderText(str(field.get("placeholder") or ""))
        if kind == "password":
            box.setEchoMode(QLineEdit.EchoMode.Password)
        return box, lambda: box.text().strip()


class PluginSettingsOverlay(Panel):
    """A form for every add-on that says it has settings (its PLUGIN_SETTINGS). Nothing here knows any add-on by name."""

    _tried = Signal(str, bool, str)     # which add-on, did it work, what it said
    _OW = Panel.WIDE

    def __init__(self, sections: list[dict], parent=None):
        super().__init__("⚙  PLUGIN SETTINGS", parent, spacing=8, sides=22)
        self._entries: dict[str, list[_Entry]] = {}
        self._status: dict[str, QLabel] = {}
        self._tried.connect(self._say)
        close = button("CLOSE", quiet_css(), self.hide, height=34)
        if not sections:                # this panel is always tall, so its few words stay at the top
            self.rows.addWidget(words("No configurable plugins are installed.\nDrop a plugin that needs settings (like the 3D-printer suite) "
                                      "into the plugins folder and it will show up here.", 9, C.TEXT_DIM, wrap=True))
            for label in self.findChildren(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly):
                label.setWordWrap(True)
                label.setAlignment(Qt.AlignmentFlag.AlignLeft)
            self.buttons(close)
            return
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        form = QVBoxLayout(inner)
        form.setContentsMargins(0, 0, 6, 0)
        form.setSpacing(6)
        for section in sections:
            self._add(form, section)
        form.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setStyleSheet("QScrollArea { background: transparent; }")
        area.setWidget(inner)
        self.rows.addWidget(area, 1)
        self.buttons(button("▸  SAVE", main_css(), self._save_all, bold=True, height=34), close)

    def _add(self, form: QVBoxLayout, section: dict) -> None:
        owner = section.get("namespace") or section.get("plugin") or "plugin"
        stored = section.get("values") or {}
        form.addSpacing(4)
        form.addWidget(words(section.get("title") or owner, 10, C.PRI, bold=True, wrap=True))
        entries = [_Entry(field, stored.get(field["key"])) for field in section.get("fields") or ()
                   if isinstance(field, dict) and field.get("key")]
        self._entries[owner] = entries
        for entry in entries:
            form.addWidget(words(entry.label.upper(), colour=C.TEXT_DIM, wrap=True))
            form.addWidget(entry.widget)
        action = section.get("action")
        if isinstance(action, dict) and callable(action.get("run")):
            form.addSpacing(2)
            form.addWidget(button(str(action.get("label") or "TEST"), main_css("#00091a"), lambda: self._try(owner, action["run"]), size=8, bold=True))
        self._status[owner] = words("", colour=C.TEXT_DIM, wrap=True)
        form.addWidget(self._status[owner])
        form.addWidget(line("4px 0"))

    def _say(self, owner: str, good: bool | None, text: str) -> None:
        colour = C.TEXT_DIM if good is None else C.PRI if good else "#ff6b6b"
        self._status[owner].setText(text)
        self._status[owner].setStyleSheet(f"color: {colour}; background: transparent;")

    def _save(self, owner: str) -> dict:
        from memory.config_manager import save_plugin_config
        values = {entry.key: entry.read() for entry in self._entries[owner]}
        save_plugin_config(owner, values)
        return values

    def _save_all(self) -> None:
        for owner in self._entries:
            self._save(owner)
            self._say(owner, True, "Saved ✓")

    def _try(self, owner: str, run) -> None:
        """Save what was typed, then let the add-on test it without stopping the window."""
        values = self._save(owner)
        self._say(owner, None, "Testing…")

        def work() -> None:
            try:
                result = run(values)
                good, said = result if isinstance(result, tuple) and len(result) == 2 else (result, result)
            except Exception as error:
                good, said = False, error
            try:
                self._tried.emit(owner, bool(good), str(said))
            except RuntimeError:        # the panel was closed for good meanwhile
                log.debug("The test of %s ended after its panel was gone.", owner)
        threading.Thread(target=work, daemon=True, name="hexvert-plugin-test").start()
