"""actions/everyday.py — Where things are, what was spent, and what runs out when."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta

from core import everyday
from core.everyday import best, opened, read_day, said_day
from core.tool_host import ToolError
from core.undo import push_undo


def _action(p: dict, usual: str, *known: str) -> str:
    action = str(p.get("action") or usual).strip().lower()
    if action not in known:
        raise ToolError(f"There is no action '{action}'. Choose one of: {', '.join(known)}.")
    return action


def _clean(p: dict, name: str, most: int = 200) -> str:
    return " ".join(str(p.get(name) or "").split())[:most]


def _delete(table: str, row_id: int) -> None:
    with opened() as base:
        base.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))


def _bring_back(table: str, rows: list) -> None:
    with opened() as base:
        for row in rows:
            base.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(row.keys())}) VALUES ({', '.join('?' * len(row.keys()))})", tuple(row))


# ── Where did I put it? ──────────────────────────────────────────────────────

def where_is(p: dict, player=None) -> str:
    action, thing, place = _action(p, "find", "put", "find", "list", "forget"), _clean(p, "thing"), _clean(p, "place")
    with opened() as base:
        rows = base.execute("SELECT * FROM things ORDER BY id DESC").fetchall()
    if action == "list":
        return "Places I know: " + "; ".join(f"{r['thing']}: {r['place']}" for r in rows[:60]) + "." if rows else "No places are noted yet."
    if not thing:
        raise ToolError("Say which thing.")
    same = [r for r in rows if everyday.words(r["thing"]) == everyday.words(thing)]
    if action == "put":
        if not place:
            raise ToolError("Say where it is.")
        with opened() as base:
            base.executemany("DELETE FROM things WHERE id = ?", [(r["id"],) for r in same])
            new = base.execute("INSERT INTO things (thing, place, day) VALUES (?, ?, ?)", (thing, place, f"{date.today()}")).lastrowid

        def undo() -> None:
            _delete("things", new)
            _bring_back("things", same)
        push_undo(f"noted where {thing} is", undo)
        return f"Noted: {thing} is {place}." + (f" Before, it was {same[0]['place']}." if same and same[0]["place"] != place else "")
    found = same or best(thing, rows, "thing", 0.6)
    if action == "forget":
        if len(found) != 1:
            raise ToolError("Which one? " + "; ".join(r["thing"] for r in found) if found else f"Nothing is noted about {thing}.")
        _delete("things", found[0]["id"])
        push_undo(f"forgot where {found[0]['thing']} is", lambda: _bring_back("things", found))
        return f"Forgotten where {found[0]['thing']} is."
    if not found:                       # "what is in the blue drawer?"
        found = [r for r in rows if everyday.closeness(thing, r["place"]) >= 0.99]
    if not found:
        return f"Nothing is noted about {thing}. " + (f"Noted are: {', '.join(r['thing'] for r in rows[:30])}." if rows else "No places are noted yet.")
    return "; ".join(f"{r['thing']}: {r['place']} (told {said_day(r['day'])})" for r in found[:10])


# ── Spending ─────────────────────────────────────────────────────────────────

CATEGORIES = ["food", "groceries", "transport", "shopping", "bills", "study", "health", "fun", "gifts", "other"]


def _period(name: str, since: str) -> tuple[date, str]:
    today = date.today()
    if since:
        first = read_day(since)
        return first, f"since {said_day(first)}"
    starts = {"today": today, "week": today - timedelta(days=today.weekday()), "month": today.replace(day=1),
              "year": today.replace(month=1, day=1), "all": date.min}
    if name not in starts:
        raise ToolError("The period is today, week, month, year or all.")
    return starts[name], {"today": "today", "all": "in all"}.get(name, f"this {name}")


def _money(amount: float, currency: str) -> str:
    number = f"{amount:,.2f}".removesuffix(".00")
    return f"{currency}{number}" if len(currency) == 1 else f"{number} {currency}".strip()


def spending(p: dict, player=None) -> str:
    action = _action(p, "total", "add", "total", "list", "remove")
    with opened() as base:
        rows = base.execute("SELECT * FROM spent ORDER BY day DESC, id DESC").fetchall()
    last_currency = max(rows, key=lambda r: r["id"])["currency"] if rows else ""
    if action == "add":
        try:
            amount = float(re.sub(r"[^\d.\-]", "", str(p.get("amount") or "")))
        except ValueError as exc:
            raise ToolError("Say how much it was.") from exc
        if not 0 < amount < 1e12:
            raise ToolError("The amount must be more than nothing.")
        what, day = _clean(p, "what") or "something", read_day(p.get("date"), date.today())
        category = str(p.get("category") or "other").strip().lower()
        currency = _clean(p, "currency", 8) or last_currency
        with opened() as base:
            new = base.execute("INSERT INTO spent (day, amount, what, category, currency) VALUES (?, ?, ?, ?, ?)",
                               (f"{day}", amount, what, category if category in CATEGORIES else "other", currency)).lastrowid
        push_undo(f"noted {_money(amount, currency)} for {what}", lambda: _delete("spent", new))
        first = date.today() - timedelta(days=date.today().weekday())
        week = sum(r["amount"] for r in rows if r["day"] >= f"{first}" and r["currency"] == currency) + (amount if day >= first else 0)
        return f"Noted: {_money(amount, currency)} for {what}, {said_day(day)}. This week so far: {_money(week, currency)}."
    if action == "remove":
        what = _clean(p, "what")
        found = best(what, rows, "what") if what else rows[:1]
        if not found:
            raise ToolError(f"Nothing was spent on '{what}'." if what else "No spending is noted.")
        gone = found[0]                 # the newest one that fits
        _delete("spent", gone["id"])
        push_undo(f"removed {gone['what']}", lambda: _bring_back("spent", [gone]))
        return f"Removed: {_money(gone['amount'], gone['currency'])} for {gone['what']}, {said_day(gone['day'])}."
    first, said = _period(str(p.get("period") or "week").strip().lower(), str(p.get("since") or ""))
    wish, about = str(p.get("category") or "").strip().lower(), _clean(p, "what")
    fit = [r for r in rows if r["day"] >= f"{first}" and (not wish or r["category"] == wish) and (not about or everyday.closeness(about, r["what"]) >= 0.5)]
    topic = f" on {about or wish}" if about or wish else ""
    if not fit:
        return f"No spending{topic} is noted {said}."
    sums: dict[str, dict[str, float]] = {}
    for r in fit:
        group = sums.setdefault(r["currency"], {})
        group[r["category"]] = group.get(r["category"], 0) + r["amount"]
    total = " and ".join(_money(sum(g.values()), currency) for currency, g in sums.items())
    if action == "list":
        lines = [f"{said_day(r['day'])}: {_money(r['amount'], r['currency'])} {r['what']} ({r['category']})" for r in fit[:60]]
        return f"Spent{topic} {said}: {total} in {len(fit)} entries.\n" + "\n".join(lines)
    parts = [f"{name} {_money(amount, currency)}" for currency, g in sums.items() for name, amount in sorted(g.items(), key=lambda x: -x[1])]
    return f"Spent{topic} {said}: {total}. " + (f"By kind: {', '.join(parts)}." if len(parts) > 1 else f"{len(fit)} entries.")


# ── Bills, warranties and other dates ────────────────────────────────────────

WARN_BEFORE = {"bill": 2, "warranty": 14, "document": 30, "food": 2, "subscription": 3, "other": 3}


def expiry_dates(p: dict, player=None) -> str:
    from actions.reminder import drop_reminder, set_reminder
    action = _action(p, "list", "add", "list", "remove")
    with opened() as base:
        rows = base.execute("SELECT * FROM dates ORDER BY day").fetchall()
    if action == "list":
        coming = [r for r in rows if r["day"] >= f"{date.today()}"]
        over = [r for r in rows if r["day"] < f"{date.today()}"][-5:]
        text = "Coming: " + "; ".join(f"{r['what']}, {said_day(r['day'])}" for r in coming[:40]) + "." if coming else "No dates are coming."
        return text + (" Already over: " + "; ".join(f"{r['what']}, {said_day(r['day'])}" for r in over) + "." if over else "")
    what = _clean(p, "what")
    if not what:
        raise ToolError("Say what it is about, such as electricity bill or laptop warranty.")
    if action == "remove":
        found = best(what, rows, "what")
        if len(found) != 1:
            raise ToolError("Which one? " + "; ".join(r["what"] for r in found) if found else f"No date is noted for {what}.")
        for job in json.loads(found[0]["jobs"]):
            drop_reminder(job)
        _delete("dates", found[0]["id"])
        return f"Removed {found[0]['what']} and its reminders."
    day, kind = read_day(p.get("date")), str(p.get("kind") or "other").strip().lower()
    if day < date.today():
        raise ToolError(f"{day:%d %B %Y} is over already. Check the date with the user; nothing was saved.")
    try:
        before = int(p.get("days_before") if p.get("days_before") not in (None, "") else WARN_BEFORE.get(kind, 3))
    except (TypeError, ValueError) as exc:
        raise ToolError("days_before must be a number of days.") from exc
    word = {"bill": "is due", "subscription": "renews"}.get(kind, "runs out")
    jobs, told = [], []
    try:
        for ahead in sorted({max(0, min(365, before)), 0}, reverse=True):
            when = datetime.combine(day - timedelta(days=ahead), time(9, 0))
            if when <= datetime.now():
                continue
            jobs.append(set_reminder(f"{what} {word} " + ("today" if not ahead else f"on {day:%d %B}"), when)[0])
            told.append(f"{when:%d %B}")
        with opened() as base:
            for old in [r for r in rows if everyday.words(r["what"]) == everyday.words(what) and r["day"] == f"{day}"]:
                base.execute("DELETE FROM dates WHERE id = ?", (old["id"],))        # the same bill shown twice
            new = base.execute("INSERT INTO dates (what, day, kind, jobs) VALUES (?, ?, ?, ?)", (what, f"{day}", kind, json.dumps(jobs))).lastrowid
    except Exception:
        for job in jobs:
            drop_reminder(job)
        raise
    for old in [r for r in rows if everyday.words(r["what"]) == everyday.words(what) and r["day"] == f"{day}"]:
        for job in json.loads(old["jobs"]):
            drop_reminder(job)

    def undo() -> None:
        for job in jobs:
            drop_reminder(job)
        _delete("dates", new)
    push_undo(f"noted the date of {what}", undo)
    reminders = f"Reminders come on {' and '.join(told)} at 09:00, even when Hexvert is closed." if told else "It is today, so there is no reminder."
    return f"Noted: {what} {word} on {day:%A %d %B %Y}. {reminders}"


_TEXT = {"type": "STRING"}
TOOLS = [
    {
        "name": "where_is",
        "description": "Where the user keeps or has put a thing, remembered for years. Call it with put when they tell you (\"my passport is in the blue "
                       "drawer\", \"I lent the drill to Ravi\"), and with find when they ask (\"where is my passport?\").",
        "parameters": {"type": "OBJECT", "required": ["action"], "properties": {
            "action": {"type": "STRING", "enum": ["put", "find", "list", "forget"]},
            "thing": {"type": "STRING", "description": "Such as passport; for find it may also be a place"},
            "place": {"type": "STRING", "description": "For put, such as in the blue drawer in the bedroom"}}},
        "handler": where_is,
    },
    {
        "name": "spending",
        "description": "What the user spends: notes an amount, adds up a week or a month, lists or removes entries.",
        "parameters": {"type": "OBJECT", "required": ["action"], "properties": {
            "action": {"type": "STRING", "enum": ["add", "total", "list", "remove"]},
            "amount": {"type": "NUMBER"}, "what": {"type": "STRING", "description": "Such as lunch"},
            "category": {"type": "STRING", "enum": CATEGORIES},
            "currency": {"type": "STRING", "description": "A sign or code, only if the user said it or you know it"},
            "date": {"type": "STRING", "description": "2027-01-31; today if left out"},
            "period": {"type": "STRING", "enum": ["today", "week", "month", "year", "all"], "description": "For total and list; week if left out"},
            "since": {"type": "STRING", "description": "Instead of a period: a date"}}},
        "handler": spending,
    },
    {
        "name": "expiry_dates",
        "description": "When bills are due and warranties, documents, food or subscriptions run out. It reminds the user some days before and on the day.",
        "parameters": {"type": "OBJECT", "required": ["action"], "properties": {
            "action": {"type": "STRING", "enum": ["add", "list", "remove"]},
            "what": {"type": "STRING", "description": "Such as electricity bill, 1,240 rupees"},
            "date": {"type": "STRING", "description": "2027-01-31, read from the paper or worked out, such as the day of purchase plus the warranty"},
            "kind": {"type": "STRING", "enum": list(WARN_BEFORE)},
            "days_before": {"type": "INTEGER", "description": "Only if the user wants another time for the first reminder"}}},
        "handler": expiry_dates,
    },
]
