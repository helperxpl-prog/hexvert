"""
core/rundown.py — What matters this morning: weather, calendar, tasks, reminders, dates and news.

Each part is looked up at the same time as the others. One that fails or takes
too long is left out, so the user never waits for it.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime
from typing import Callable

log = logging.getLogger("hexvert.rundown")

SECONDS = 14.0


def home_city() -> str:
    from memory.memory_manager import load_memory
    facts = load_memory()
    for group in ("identity", "notes", "preferences"):
        for key, fact in (facts.get(group) or {}).items():
            if key.lower() in ("city", "home_city", "location", "hometown", "current_city", "lives_in"):
                return str(fact.get("value") if isinstance(fact, dict) else fact).strip()
    return ""


def _weather() -> str:
    from actions.web_search import _search
    city = home_city()
    if not city:
        return "not known, because the user's city is not known. Ask for it once and store it with save_memory (identity, city)."
    return _search(f"Weather in {city} today {datetime.now():%d %B %Y}: highest and lowest temperature, chance of rain. One sentence.")[:500]


def _calendar() -> str:
    from core.tools.router import build_default_router
    result = build_default_router().dispatch("calendar_list", {})
    return (result.stdout if result.ok else "")[:900]


def _tasks() -> str:
    from core.tasks.todo_store import get_todo_store
    store = get_todo_store()
    count, tonight = store.counts(), f"{datetime.now():%Y-%m-%d}T23:59:59"
    due = [t.title for t in store.list_tasks("active") if t.due_at and str(t.due_at) <= tonight]
    return f"{count['today']} for today, {count['overdue']} overdue" + (f": {'; '.join(due[:6])}" if due else "")


def _reminders() -> str:
    from actions.reminder import _waiting
    now = datetime.now()
    today = [r for r in _waiting(now) if r["when"][:10] == f"{now:%Y-%m-%d}"]
    return "; ".join(f"{r['when'][11:16]} {r['text']}" for r in today[:8]) or "none today"


def _dates() -> str:
    from core.everyday import coming_dates
    return "; ".join(coming_dates(7)) or "nothing runs out in the next days"


def _news() -> str:
    from actions.web_search import news_results
    return "; ".join(r["title"] for r in news_results("world news today", 5) if r["title"])[:700]


def _computer() -> str:
    from core.briefing import build_startup_briefing
    return build_startup_briefing()


PARTS: dict[str, Callable[[], str]] = {"Weather": _weather, "Calendar": _calendar, "Tasks": _tasks, "Reminders": _reminders,
                                       "Running out soon": _dates, "Headlines": _news, "Computer": _computer}


def gather(seconds: float = SECONDS) -> str:
    """The facts, one part in each line."""
    pool = ThreadPoolExecutor(len(PARTS), thread_name_prefix="rundown")
    started = time.monotonic()
    jobs = {name: pool.submit(part) for name, part in PARTS.items()}
    wait(jobs.values(), timeout=seconds)
    pool.shutdown(wait=False, cancel_futures=True)
    lines = [f"Now: {datetime.now():%A %d %B, %H:%M}"]
    for name, job in jobs.items():
        if not job.done() or job.exception():
            log.info("No %s for the rundown: %s", name, job.exception() if job.done() else "too slow")
        elif job.result():
            lines.append(f"{name}: {job.result()}")
    log.info("Rundown in %.1f s", time.monotonic() - started)
    return "\n".join(lines)
