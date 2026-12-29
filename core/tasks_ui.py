"""
core/tasks_ui.py — Collapsible Tasks Drawer & Reminder Banner (PySide6).

Uses active unit semantic palette tokens from `core.unit_modes`.
Headless/import-safe when PySide6 is unavailable.
"""
from __future__ import annotations

from typing import Callable, Optional

from core.tasks.todo_store import TaskItem, TodoStore, cycle_priority, get_todo_store
from core.unit_modes import get_unit_manager

try:
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import (
        QCheckBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
        QWidget,
    )

    _QT_OK = True
except Exception:
    _QT_OK = False
    QWidget = object  # type: ignore[assignment,misc]

_PRIO_COLORS = {
    "low": "#64748B",
    "normal": "#38BDF8",
    "high": "#F59E0B",
    "critical": "#EF4444",
}

FILTER_TABS: tuple[tuple[str, str], ...] = (
    ("today", "Today"),
    ("upcoming", "Upcoming"),
    ("overdue", "Overdue"),
    ("all", "All"),
    ("done", "Done"),
)

if _QT_OK:
    class TasksDrawer(QWidget):  # type: ignore[misc]
        """Collapsible local task drawer with quick-add, filters & reminder snooze."""

        task_count_changed = Signal(int, int)  # (pending, overdue)

        def __init__(
            self,
            *,
            store: Optional[TodoStore] = None,
            on_start_focus: Optional[Callable[[TaskItem], None]] = None,
            parent=None,
        ) -> None:
            super().__init__(parent)
            self._store = store or get_todo_store()
            self._on_start_focus = on_start_focus
            self._filter = "today"
            self._draft_prio = "normal"

            self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
            self.setMinimumWidth(340)
            self.setMaximumWidth(400)
            self.setMinimumHeight(420)

            root = QVBoxLayout(self)
            root.setContentsMargins(10, 10, 10, 10)
            root.setSpacing(8)

            # Header
            hdr = QHBoxLayout()
            self._title_lbl = QLabel("TASKS & REMINDERS")
            self._title_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            hdr.addWidget(self._title_lbl)
            hdr.addStretch()
            close_btn = QPushButton("✕")
            close_btn.setFixedSize(22, 22)
            close_btn.clicked.connect(self.hide)
            hdr.addWidget(close_btn)
            root.addLayout(hdr)

            # Quick-add bar
            add_row = QHBoxLayout()
            self._prio_btn = QPushButton("●")
            self._prio_btn.setFixedSize(24, 26)
            self._prio_btn.setToolTip("Cycle priority (low / normal / high / critical)")
            self._prio_btn.clicked.connect(self._cycle_draft_prio)
            add_row.addWidget(self._prio_btn)

            self._input = QLineEdit()
            self._input.setPlaceholderText("Add task… (Enter)")
            self._input.returnPressed.connect(self._add_from_input)
            add_row.addWidget(self._input, 1)

            self._due_in = QLineEdit()
            self._due_in.setPlaceholderText("When? 18:30")
            self._due_in.setToolTip("18:30, tomorrow 9am, fri 7pm, in 20 min")
            self._due_in.setFixedWidth(110)
            add_row.addWidget(self._due_in)
            root.addLayout(add_row)

            # Filter tabs
            tabs_row = QHBoxLayout()
            self._tab_btns: dict[str, QPushButton] = {}
            for key, label in FILTER_TABS:
                b = QPushButton(label)
                b.setCheckable(True)
                b.setChecked(key == self._filter)
                b.clicked.connect(lambda _c, k=key: self.set_filter(k))
                self._tab_btns[key] = b
                tabs_row.addWidget(b)
            root.addLayout(tabs_row)

            # Scroll list
            self._scroll = QScrollArea()
            self._scroll.setWidgetResizable(True)
            self._list_host = QWidget()
            self._list_lay = QVBoxLayout(self._list_host)
            self._list_lay.setContentsMargins(2, 2, 2, 2)
            self._list_lay.setSpacing(4)
            self._scroll.setWidget(self._list_host)
            root.addWidget(self._scroll, 1)

            # Footer
            foot = QHBoxLayout()
            clear_btn = QPushButton("Clear Completed")
            clear_btn.clicked.connect(self._clear_done)
            foot.addWidget(clear_btn)
            foot.addStretch()
            root.addLayout(foot)

            self.apply_theme()
            self.refresh()

        def apply_theme(self) -> None:
            pal = get_unit_manager().active.palette
            self.setStyleSheet(
                f"QWidget {{ background: {pal.bg}; color: {pal.text}; border: 1px solid {pal.border}; }}"
                f"QLineEdit {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border}; padding: 3px 6px; border-radius: 4px; }}"
                f"QPushButton {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border}; border-radius: 4px; padding: 3px 6px; font-size: 11px; }}"
                f"QPushButton:checked {{ border-color: {pal.primary}; color: {pal.primary}; }}"
            )
            self._prio_btn.setStyleSheet(f"color: {_PRIO_COLORS.get(self._draft_prio, pal.primary)}; font-weight: bold;")

        def _cycle_draft_prio(self) -> None:
            self._draft_prio = cycle_priority(self._draft_prio)
            self.apply_theme()

        def _add_from_input(self) -> None:
            title = self._input.text().strip()
            if not title:
                return
            try:
                self._store.add_task(title, due_at=self._due_in.text().strip() or None, priority=self._draft_prio)
            except ValueError as exc:
                self._title_lbl.setText(str(exc))
                self._due_in.setFocus()
                self._due_in.selectAll()
                return
            self._title_lbl.setText("TASKS & REMINDERS")
            self._input.clear()
            self._due_in.clear()
            self.refresh()

        def set_filter(self, key: str) -> None:
            self._filter = key
            for k, btn in self._tab_btns.items():
                btn.setChecked(k == key)
            self.refresh()

        def showEvent(self, event) -> None:     # noqa: N802
            super().showEvent(event)
            self.refresh()      # Hexvert may have changed the list meanwhile

        def _clear_done(self) -> None:
            self._store.clear_completed()
            self.refresh()

        def refresh(self) -> None:
            while self._list_lay.count():
                item = self._list_lay.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            tasks = self._store.list_tasks(self._filter)
            for t in tasks:
                row_w = QWidget()
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(4, 3, 4, 3)
                cb = QCheckBox(t.title)
                cb.setChecked(t.status == "done")
                cb.clicked.connect(lambda _c, tid=t.id: (self._store.complete_task(tid), self.refresh()))
                rl.addWidget(cb, 1)

                snooze = QPushButton("+15m")
                snooze.setFixedWidth(40)
                snooze.clicked.connect(lambda _c, tid=t.id: (self._store.snooze_task(tid, 15), self.refresh()))
                rl.addWidget(snooze)

                if self._on_start_focus is not None and t.status != "done":
                    fb = QPushButton("⏱")
                    fb.setFixedWidth(26)
                    fb.setToolTip("Start 25m focus session on this task")
                    fb.clicked.connect(lambda _c, item=t: self._on_start_focus(item))
                    rl.addWidget(fb)
                self._list_lay.addWidget(row_w)
            self._list_lay.addStretch()
            c = self._store.counts()
            self.task_count_changed.emit(c["pending"], c["overdue"])
else:
    class TasksDrawer:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass


__all__ = ["FILTER_TABS", "TasksDrawer"]
