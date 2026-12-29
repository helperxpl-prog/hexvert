"""actions/background_monitor.py — Topics the user follows; news about them is checked once a day."""
from __future__ import annotations

import logging
import re
from datetime import date
from hashlib import sha256

from memory.memory_manager import changing_memory, load_memory

log = logging.getLogger("hexvert.monitor")

# Money advice is not something this assistant gives, so it does not follow prices either.
_NOT_FOLLOWED = re.compile(
    r"[ck]r[iy]pto|крипто|仮想通貨|暗号資産|bitcoin|ethereum|dogecoin|solana|binance|blockchain"
    r"|\b(?:nfts?|defi|(?:alt|meme)?coins?|tokens?)\b", re.I)


def _key(topic: str) -> str:
    return re.sub(r"\W+", "_", topic.lower()).strip("_")[:40] or sha256(topic.encode()).hexdigest()[:12]


def _followed(memory: dict) -> dict:
    topics = memory.get("monitors")
    if not isinstance(topics, dict):
        topics = memory["monitors"] = {}
    return topics


def add_monitor(topic: str) -> str:
    topic = topic.strip()
    if not topic:
        return "Missing: which topic to follow."
    if _NOT_FOLLOWED.search(topic):
        return "Hexvert does not follow crypto or financial topics."
    with changing_memory() as memory:
        topics = _followed(memory)
        if _key(topic) in topics:
            return f"{topics[_key(topic)]['topic']} is already being followed."
        topics[_key(topic)] = {"topic": topic, "added": date.today().isoformat(), "last_check": "", "last_hash": ""}
    return f"Following {topic} from now on; it is checked once a day."


def remove_monitor(topic: str) -> str:
    wanted = topic.strip().lower()
    with changing_memory() as memory:
        topics = _followed(memory)
        key = _key(wanted) if _key(wanted) in topics else next(
            (k for k, t in topics.items() if wanted and wanted in t.get("topic", "").lower()), None)
        if key is None:
            return f"No such topic is being followed: {topic}. Followed now: {', '.join(list_monitors()) or 'nothing'}."
        return f"No longer following {topics.pop(key)['topic']}."


def list_monitors() -> list[str]:
    return [t.get("topic", key) for key, t in _followed(load_memory()).items()]


def check_all() -> list[str]:
    """Look up every topic that was not checked today; one alert for each new headline."""
    from actions.web_search import news_results

    today, alerts = date.today().isoformat(), []
    for key, known in list(_followed(load_memory()).items()):
        if known.get("last_check") == today:
            continue
        topic = known.get("topic", key)
        try:
            top = next((r for r in news_results(topic, 5) if r["title"].strip()), None)
        except Exception as exc:
            log.warning("Could not check %s: %s", topic, exc)
            continue
        mark = sha256(top["title"].strip().encode()).hexdigest()[:12] if top else known.get("last_hash")
        with changing_memory() as memory:
            entry = _followed(memory).get(key)
            if entry is None:
                continue                # the user stopped following it meanwhile
            entry.update(last_check=today, last_hash=mark)
        if top and mark != known.get("last_hash"):
            source = f" ({top['source']})" if top.get("source") else ""
            alerts.append(f"[MONITOR_ALERT] News about {topic}: {top['title']}{source}\n{top['snippet'][:150]}".strip())
    return alerts
