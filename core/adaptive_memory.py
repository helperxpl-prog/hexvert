"""
core/adaptive_memory.py — Structured, Self-Updating, On-Device Adaptive Memory
Engine backed by SQLite + FTS5 (pure-Python cosine fallback, zero native deps).

Features:
  1. Typed schema: category, canonical `key` slug, content, embedding vector,
     confidence (0..1), importance (1..5), access_count, last_accessed_at,
     created_at, updated_at, source_session, pinned, status (active/superseded/
     forgotten), superseded_by, titan_scope.
  2. Automatic post-turn extraction & upsert/superseding (background thread).
     Secret filtering rejects API keys, tokens, passwords, and .env secrets.
  3. Explicit corrections ("No, call me Pilot", "I switched to X", "Stop doing
     Y", "Forget Z") immediately supersede or mark forgotten.
     Default address seeded as "Pilot" (never "helper").
  4. Hybrid salience retrieval within strict token/char budget:
     score = semantic_similarity + fts5_keyword_match + recency_decay
             + importance_boost + pinned_bonus + titan_scope_boost
  5. Style & habit adaptation loop tracking repeated behavioral signals.
  6. Memory Inspector API (search/filter, add, edit, pin, forget, delete,
     export/import JSON, clear unpinned).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

log = logging.getLogger("bt7274.adaptive_memory")

VALID_CATEGORIES = (
    "profile",
    "preference",
    "project",
    "fact",
    "goal",
    "habit",
    "workflow",
    "correction",
)
VALID_STATUSES = ("active", "superseded", "forgotten")
VALID_SCOPES = ("global", "coding", "study", "system", "research")

DEFAULT_ADDRESS = "Pilot"
_BANNED_DEFAULT_NAMES = {"helper", "user", "unknown", "none", "null"}

_EMBED_DIM = 48

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b", re.I),
    re.compile(r"(?:api[_\s-]?key|secret|password|passwd|auth[_\s-]?token|access[_\s-]?token)\s*[:=]\s*\S{6,}", re.I),
    re.compile(r"^[A-Z0-9_]{3,}\s*=\s*\S{12,}$", re.M),
)

_EPHEMERAL_RE = re.compile(
    r"^\s*(?:hi|hello|hey|yo|ok|okay|thanks|thank\s+you|bye|goodbye|yes|no|cool|nice|got\s+it)[.!?\s]*$",
    re.I,
)

# ---------------------------------------------------------------------------
# Helpers: secret check, slugging, lightweight local embedding
# ---------------------------------------------------------------------------

def contains_secret(text: str) -> bool:
    raw = str(text or "")
    if not raw:
        return False
    for pat in _SECRET_PATTERNS:
        if pat.search(raw):
            return True
    try:
        from core.privacy import redact_secrets
        res = redact_secrets(raw)
        if hasattr(res, "text"):
            if res.text != raw:
                return True
        elif isinstance(res, str) and res != raw:
            return True
    except Exception:
        pass
    return False


def is_ephemeral_junk(text: str) -> bool:
    s = str(text or "").strip()
    if len(s) < 3:
        return True
    return bool(_EPHEMERAL_RE.match(s))


def _slugify(text: str, default: str = "note") -> str:
    s = re.sub(r"[^a-z0-9.]+", "_", str(text or "").strip().lower()).strip("._")
    return s[:64] or default


def compute_local_embedding(text: str, dim: int = _EMBED_DIM) -> list[float]:
    """Deterministic, offline token-hash embedding (normalized L2)."""
    vec = [0.0] * dim
    tokens = re.findall(r"[a-z0-9_]+", str(text or "").lower())
    if not tokens:
        return vec
    for tok in tokens:
        h = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign
        # light char-trigram boost for partial matches
        if len(tok) >= 4:
            tri = tok[:3]
            h2 = hashlib.blake2b(tri.encode("utf-8"), digest_size=4).digest()
            vec[int.from_bytes(h2, "little") % dim] += 0.35
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, dot / (na * nb))


def _default_db_path() -> Path:
    try:
        from core.paths import get_data_dir
        return Path(get_data_dir()) / "bt_memory.db"
    except Exception:
        return Path("data") / "bt_memory.db"


@dataclass
class AdaptiveMemoryRecord:
    id: int
    category: str
    key: str
    content: str
    confidence: float
    importance: int
    access_count: int
    last_accessed_at: float
    created_at: float
    updated_at: float
    source_session: str
    pinned: bool
    status: str
    superseded_by: Optional[int]
    titan_scope: str
    embedding: Optional[list[float]] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "key": self.key,
            "content": self.content,
            "confidence": self.confidence,
            "importance": self.importance,
            "access_count": self.access_count,
            "last_accessed_at": self.last_accessed_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "source_session": self.source_session,
            "pinned": self.pinned,
            "status": self.status,
            "superseded_by": self.superseded_by,
            "titan_scope": self.titan_scope,
        }


# ---------------------------------------------------------------------------
# Lightweight offline extraction patterns (explicit facts & corrections)
# ---------------------------------------------------------------------------

_CALL_ME_RE = re.compile(
    r"(?:no[,\s]+|actually[,\s]+)?(?:call\s+me|address\s+me\s+as|my\s+name\s+is)\s+([A-Za-z][A-Za-z0-9 _'-]{1,28}?)(?:[.!,]|$)",
    re.I,
)
_SWITCHED_TO_RE = re.compile(
    r"(?:i\s+switched\s+to|actually\s+i\s+use|i\s+now\s+use|i\s+use)\s+([^.!?\n]{2,80})",
    re.I,
)
_STOP_DOING_RE = re.compile(
    r"(?:stop\s+doing|don'?t\s+do|stop\s+saying|never\s+say|stop\s+using|don'?t\s+call\s+me)\s+([^.!?\n]{2,80})",
    re.I,
)
_FORGET_RE = re.compile(
    r"^\s*(?:please\s+)?(?:forget|delete\s+memory(?:\s+about)?|remove\s+from\s+memory)\s+([^.!?\n]{2,80})",
    re.I,
)
_WORKING_ON_RE = re.compile(
    r"(?:i'?m\s+working\s+on|my\s+project\s+is|building)\s+([^.!?\n]{3,90})",
    re.I,
)
_EXAM_GOAL_RE = re.compile(
    r"(?:my\s+exam\s+(?:is|date\s+is)|my\s+goal\s+is|i\s+need\s+to\s+study\s+for)\s+([^.!?\n]{3,90})",
    re.I,
)
_PREFER_RE = re.compile(
    r"(?:i\s+prefer|always\s+respond\s+with|keep\s+replies)\s+([^.!?\n]{3,90})",
    re.I,
)
_REMEMBER_RE = re.compile(
    r"^\s*(?:please\s+)?remember\s+(?:that\s+)?([^.!?\n]{3,160})",
    re.I,
)


def extract_facts_heuristic(user_text: str) -> list[dict[str, Any]]:
    """Deterministic zero-latency fact/correction extractor for local offline turns."""
    text = str(user_text or "").strip()
    if not text or is_ephemeral_junk(text) or contains_secret(text):
        return []
    out: list[dict[str, Any]] = []

    m_name = _CALL_ME_RE.search(text)
    if m_name:
        nm = m_name.group(1).strip(" .,'\"")
        if nm and nm.lower() not in _BANNED_DEFAULT_NAMES:
            is_corr = bool(re.search(r"\b(?:no|actually)\b", text, re.I))
            out.append({
                "category": "correction" if is_corr else "profile",
                "key": "user.preferred_address",
                "content": nm,
                "confidence": 0.96,
                "importance": 5,
                "pinned": True,
                "titan_scope": "global",
            })

    m_stop = _STOP_DOING_RE.search(text)
    if m_stop:
        clause = m_stop.group(1).strip()
        if clause:
            out.append({
                "category": "correction",
                "key": f"rule.avoid.{_slugify(clause[:24])}",
                "content": f"Avoid / stop: {clause}",
                "confidence": 0.92,
                "importance": 4,
                "titan_scope": "global",
            })

    m_sw = _SWITCHED_TO_RE.search(text)
    if m_sw:
        target = m_sw.group(1).strip()
        low = target.lower()
        key = "tool.preferred"
        scope = "coding"
        if any(w in low for w in ("gemini", "claude", "ollama", "llama", "gpt", "model")):
            key = "model.preferred"
            scope = "system"
        elif any(w in low for w in ("linux", "windows", "arch", "endeavouros", "macos", "kde", "gnome")):
            key = "setup.os"
            scope = "system"
        elif any(w in low for w in ("vscode", "neovim", "nvim", "cursor", "pycharm", "zed")):
            key = "setup.editor"
            scope = "coding"
        elif any(w in low for w in ("firefox", "chrome", "brave", "arc", "zen")):
            key = "setup.browser"
            scope = "system"
        out.append({
            "category": "preference",
            "key": key,
            "content": target,
            "confidence": 0.88,
            "importance": 4,
            "titan_scope": scope,
        })

    m_proj = _WORKING_ON_RE.search(text)
    if m_proj:
        val = m_proj.group(1).strip()
        out.append({
            "category": "project",
            "key": "project.active",
            "content": val,
            "confidence": 0.82,
            "importance": 4,
            "titan_scope": "coding",
        })

    m_goal = _EXAM_GOAL_RE.search(text)
    if m_goal:
        val = m_goal.group(1).strip()
        key = "exam.date" if "exam" in m_goal.group(0).lower() else "goal.active"
        out.append({
            "category": "goal",
            "key": key,
            "content": val,
            "confidence": 0.85,
            "importance": 4,
            "titan_scope": "study",
        })

    m_pref = _PREFER_RE.search(text)
    if m_pref:
        val = m_pref.group(1).strip()
        out.append({
            "category": "preference",
            "key": f"pref.{_slugify(val[:24])}",
            "content": val,
            "confidence": 0.80,
            "importance": 3,
            "titan_scope": "global",
        })

    m_rem = _REMEMBER_RE.search(text)
    if m_rem:
        val = m_rem.group(1).strip()
        out.append({
            "category": "fact",
            "key": f"fact.{_slugify(val[:24])}",
            "content": val,
            "confidence": 0.90,
            "importance": 4,
            "titan_scope": "global",
        })

    return out


# ---------------------------------------------------------------------------
# Titan scope affinities for hybrid salience retrieval
# ---------------------------------------------------------------------------

_TITAN_SCOPE_BOOSTS: dict[str, dict[str, float]] = {
    "vanguard": {"global": 0.08, "profile": 0.08, "project": 0.06, "preference": 0.06},
    "ion": {"research": 0.25, "fact": 0.20, "study": 0.14},
    "scorch": {"coding": 0.28, "project": 0.24, "system": 0.14, "correction": 0.14},
    "northstar": {"study": 0.28, "goal": 0.25, "research": 0.18},
    "ronin": {"system": 0.22, "workflow": 0.22, "preference": 0.14, "habit": 0.12},
    "tone": {"habit": 0.26, "workflow": 0.26, "goal": 0.18},
    "legion": {"coding": 0.26, "project": 0.26, "workflow": 0.16, "system": 0.14},
    "monarch": {"habit": 0.22, "workflow": 0.24, "preference": 0.20, "correction": 0.20, "project": 0.14, "study": 0.14},
}


class AdaptiveMemoryEngine:
    """Thread-safe SQLite + FTS5 adaptive memory engine."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = Path(db_path) if db_path is not None else _default_db_path()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._fts_ok = False
        self._init_schema()
        self._seed_defaults()

    def _connect(self):
        conn = sqlite3.connect(str(self._db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return contextlib.closing(conn)

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS adaptive_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding_json TEXT,
                    confidence REAL NOT NULL DEFAULT 0.8,
                    importance INTEGER NOT NULL DEFAULT 3,
                    access_count INTEGER NOT NULL DEFAULT 0,
                    last_accessed_at REAL NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    source_session TEXT NOT NULL DEFAULT 'default',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'active',
                    superseded_by INTEGER,
                    titan_scope TEXT NOT NULL DEFAULT 'global'
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_am_key_status ON adaptive_memories(key, status)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_am_cat_status ON adaptive_memories(category, status)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS behavior_signals (
                    signal_key TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    value TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    promoted INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS adaptive_memories_fts
                    USING fts5(content, key, category, content='adaptive_memories', content_rowid='id')
                    """
                )
                self._fts_ok = True
            except Exception:
                self._fts_ok = False
            conn.commit()

    def _fts_upsert(self, conn: sqlite3.Connection, row_id: int, content: str, key: str, category: str) -> None:
        if not self._fts_ok:
            return
        try:
            conn.execute("DELETE FROM adaptive_memories_fts WHERE rowid = ?", (row_id,))
            conn.execute(
                "INSERT INTO adaptive_memories_fts(rowid, content, key, category) VALUES (?, ?, ?, ?)",
                (row_id, content, key, category),
            )
        except Exception:
            pass

    def _fts_delete(self, conn: sqlite3.Connection, row_id: int) -> None:
        if not self._fts_ok:
            return
        try:
            conn.execute("DELETE FROM adaptive_memories_fts WHERE rowid = ?", (row_id,))
        except Exception:
            pass

    def _seed_defaults(self) -> None:
        """Seed default address rule 'Pilot' if no preferred_address record exists yet."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id, content FROM adaptive_memories WHERE key = 'user.preferred_address' AND status = 'active' LIMIT 1"
            ).fetchone()
            if row is not None:
                # Sanitize accidental legacy 'helper' seed if present
                if str(row["content"]).strip().lower() in _BANNED_DEFAULT_NAMES:
                    now = time.time()
                    conn.execute(
                        "UPDATE adaptive_memories SET content = ?, updated_at = ? WHERE id = ?",
                        (DEFAULT_ADDRESS, now, row["id"]),
                    )
                    self._fts_upsert(conn, row["id"], DEFAULT_ADDRESS, "user.preferred_address", "profile")
                    conn.commit()
                return
        self.upsert_memory(
            key="user.preferred_address",
            content=DEFAULT_ADDRESS,
            category="profile",
            confidence=1.0,
            importance=5,
            pinned=True,
            source_session="system_seed",
            titan_scope="global",
        )

    def _row_to_record(self, row: sqlite3.Row) -> AdaptiveMemoryRecord:
        emb: Optional[list[float]] = None
        ej = row["embedding_json"]
        if ej:
            try:
                emb = json.loads(ej)
            except Exception:
                emb = None
        return AdaptiveMemoryRecord(
            id=int(row["id"]),
            category=str(row["category"]),
            key=str(row["key"]),
            content=str(row["content"]),
            confidence=float(row["confidence"]),
            importance=int(row["importance"]),
            access_count=int(row["access_count"]),
            last_accessed_at=float(row["last_accessed_at"]),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
            source_session=str(row["source_session"]),
            pinned=bool(row["pinned"]),
            status=str(row["status"]),
            superseded_by=int(row["superseded_by"]) if row["superseded_by"] is not None else None,
            titan_scope=str(row["titan_scope"]),
            embedding=emb,
        )

    def get_preferred_address(self) -> str:
        """Return saved preferred user address, defaulting strictly to 'Pilot' (never 'helper')."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT content FROM adaptive_memories WHERE key = 'user.preferred_address' AND status = 'active' "
                "ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            if row:
                val = str(row["content"]).strip()
                if val and val.lower() not in _BANNED_DEFAULT_NAMES:
                    return val
        return DEFAULT_ADDRESS

    # ------------------------------------------------------------------
    # Write / Upsert / Supersede / Forget
    # ------------------------------------------------------------------

    def upsert_memory(
        self,
        *,
        key: str,
        content: str,
        category: str = "fact",
        confidence: float = 0.85,
        importance: int = 3,
        source_session: str = "default",
        pinned: bool = False,
        titan_scope: str = "global",
        embedding: Optional[list[float]] = None,
    ) -> tuple[Optional[AdaptiveMemoryRecord], str]:
        """Insert or supersede an active memory by canonical `key`. Rejects secrets & junk."""
        clean_content = str(content or "").strip()
        if not clean_content or is_ephemeral_junk(clean_content):
            return None, "rejected:ephemeral"
        if contains_secret(clean_content):
            return None, "rejected:secret"

        cat = str(category or "fact").strip().lower()
        if cat not in VALID_CATEGORIES:
            cat = "fact"
        scope = str(titan_scope or "global").strip().lower()
        if scope not in VALID_SCOPES:
            scope = "global"
        canon_key = _slugify(key or clean_content[:32], default="fact")
        conf = max(0.0, min(1.0, float(confidence)))
        imp = max(1, min(5, int(importance)))
        emb_vec = embedding if embedding is not None else compute_local_embedding(f"{canon_key} {clean_content}")
        now = time.time()

        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM adaptive_memories WHERE key = ? AND status = 'active' ORDER BY updated_at DESC LIMIT 1",
                (canon_key,),
            ).fetchone()
            if existing is not None and str(existing["content"]).strip().lower() == clean_content.lower():
                new_pin = 1 if (pinned or bool(existing["pinned"])) else 0
                new_conf = max(conf, float(existing["confidence"]))
                new_imp = max(imp, int(existing["importance"]))
                conn.execute(
                    "UPDATE adaptive_memories SET confidence=?, importance=?, pinned=?, updated_at=?, access_count=access_count+1 "
                    "WHERE id=?",
                    (new_conf, new_imp, new_pin, now, existing["id"]),
                )
                conn.commit()
                updated = conn.execute("SELECT * FROM adaptive_memories WHERE id = ?", (existing["id"],)).fetchone()
                return self._row_to_record(updated), "refreshed"

            cur = conn.execute(
                """
                INSERT INTO adaptive_memories
                (category, key, content, embedding_json, confidence, importance, access_count,
                 last_accessed_at, created_at, updated_at, source_session, pinned, status, superseded_by, titan_scope)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, 'active', NULL, ?)
                """,
                (
                    cat,
                    canon_key,
                    clean_content,
                    json.dumps(emb_vec),
                    conf,
                    imp,
                    now,
                    now,
                    now,
                    str(source_session or "default"),
                    1 if pinned else 0,
                    scope,
                ),
            )
            new_id = int(cur.lastrowid)
            self._fts_upsert(conn, new_id, clean_content, canon_key, cat)

            status_label = "inserted"
            if existing is not None:
                # Preserve pin if old record was pinned (e.g., preferred_address)
                if bool(existing["pinned"]) and not pinned:
                    conn.execute("UPDATE adaptive_memories SET pinned = 1 WHERE id = ?", (new_id,))
                conn.execute(
                    "UPDATE adaptive_memories SET status = 'superseded', superseded_by = ?, updated_at = ? WHERE id = ?",
                    (new_id, now, existing["id"]),
                )
                self._fts_delete(conn, int(existing["id"]))
                status_label = "superseded"

            conn.commit()
            row = conn.execute("SELECT * FROM adaptive_memories WHERE id = ?", (new_id,)).fetchone()
            return self._row_to_record(row), status_label

    def forget_matching(self, query: str) -> int:
        """Mark active memories matching `query` as 'forgotten'."""
        q = str(query or "").strip().lower()
        if not q:
            return 0
        now = time.time()
        count = 0
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, key, content FROM adaptive_memories WHERE status = 'active'"
            ).fetchall()
            for r in rows:
                hay = f"{r['key']} {r['content']}".lower()
                if q in hay:
                    conn.execute(
                        "UPDATE adaptive_memories SET status = 'forgotten', updated_at = ?, pinned = 0 WHERE id = ?",
                        (now, r["id"]),
                    )
                    self._fts_delete(conn, int(r["id"]))
                    count += 1
            conn.commit()
        return count

    def extract_and_upsert_turn(
        self,
        user_text: str,
        assistant_text: str = "",
        *,
        session_id: str = "default",
        titan_id: str = "vanguard",
        structured_facts: Optional[Iterable[dict[str, Any]]] = None,
    ) -> list[dict[str, Any]]:
        """Extract durable facts/corrections/forgets from a turn and upsert/supersede."""
        actions: list[dict[str, Any]] = []
        ut = str(user_text or "").strip()
        if not ut:
            return actions

        # Explicit forget command
        m_fg = _FORGET_RE.match(ut)
        if m_fg:
            topic = m_fg.group(1).strip(" .,'\"")
            n = self.forget_matching(topic)
            actions.append({"action": "forgotten", "topic": topic, "count": n})
            return actions

        facts = list(structured_facts) if structured_facts is not None else extract_facts_heuristic(ut)
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            content = str(fact.get("content") or "").strip()
            key = str(fact.get("key") or content[:32]).strip()
            rec, st = self.upsert_memory(
                key=key,
                content=content,
                category=str(fact.get("category") or "fact"),
                confidence=float(fact.get("confidence", 0.85)),
                importance=int(fact.get("importance", 3)),
                source_session=session_id,
                pinned=bool(fact.get("pinned", False)),
                titan_scope=str(fact.get("titan_scope") or "global"),
            )
            actions.append({"action": st, "key": key, "id": rec.id if rec else None})

        # Track subtle style/habit signals
        low = ut.lower()
        if any(p in low for p in ("be brief", "shorter", "too long", "keep it short")):
            self.record_signal("style.concise", "Prefers shorter, direct replies", "Prefers short direct replies without filler intros")
        if any(p in low for p in ("code block", "just the code", "give me code")):
            self.record_signal("style.code_first", "Prefers code blocks first", "Prefers direct copyable code blocks")
        if titan_id and titan_id != "vanguard" and any(p in low for p in ("bug", "error", "traceback", "fix")):
            self.record_signal(f"habit.titan_{titan_id}", f"Uses {titan_id} for debugging", f"Often prefers {titan_id.upper()} loadout for debugging")

        return actions

    def extract_and_upsert_turn_async(
        self,
        user_text: str,
        assistant_text: str = "",
        *,
        session_id: str = "default",
        titan_id: str = "vanguard",
    ) -> None:
        t = threading.Thread(
            target=self._safe_extract,
            args=(user_text, assistant_text, session_id, titan_id),
            daemon=True,
            name="bt-adaptive-mem",
        )
        t.start()

    def _safe_extract(self, user_text: str, assistant_text: str, session_id: str, titan_id: str) -> None:
        try:
            self.extract_and_upsert_turn(user_text, assistant_text, session_id=session_id, titan_id=titan_id)
        except Exception as exc:
            log.debug("Adaptive memory background extraction skipped: %s", exc)

    # ------------------------------------------------------------------
    # Style & Habit Adaptation Loop
    # ------------------------------------------------------------------

    def record_signal(
        self,
        signal_key: str,
        label: str,
        value: str,
        *,
        threshold: int = 3,
    ) -> bool:
        """Increment behavioral signal count; promote to soft preference once threshold met."""
        now = time.time()
        promote = False
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT count, promoted FROM behavior_signals WHERE signal_key = ?",
                (signal_key,),
            ).fetchone()
            if row is None:
                count = 1
                promoted = 0
                conn.execute(
                    "INSERT INTO behavior_signals(signal_key, label, value, count, promoted, updated_at) "
                    "VALUES (?, ?, ?, ?, 0, ?)",
                    (signal_key, label, value, count, now),
                )
            else:
                count = int(row["count"]) + 1
                promoted = int(row["promoted"])
                conn.execute(
                    "UPDATE behavior_signals SET count = ?, updated_at = ? WHERE signal_key = ?",
                    (count, now, signal_key),
                )
            if not promoted and count >= threshold:
                promote = True
                conn.execute(
                    "UPDATE behavior_signals SET promoted = 1 WHERE signal_key = ?",
                    (signal_key,),
                )
            conn.commit()
        if promote:
            self.upsert_memory(
                key=signal_key,
                content=value,
                category="preference",
                confidence=0.78,
                importance=3,
                source_session="habit_loop",
                titan_scope="global",
            )
        return promote

    # ------------------------------------------------------------------
    # Hybrid Salience Retrieval (Strict Token Budget)
    # ------------------------------------------------------------------

    def retrieve(
        self,
        query: str,
        *,
        titan_id: str = "vanguard",
        limit: int = 8,
        touch: bool = True,
    ) -> list[tuple[AdaptiveMemoryRecord, float]]:
        """
        Return top-K active memories scored by:
          semantic_similarity + fts5_keyword_match + recency_decay
          + importance_boost + pinned_bonus + titan_scope_boost
        """
        q = str(query or "").strip()
        q_emb = compute_local_embedding(q) if q else None
        q_tokens = set(re.findall(r"[a-z0-9_]{2,}", q.lower()))
        now = time.time()
        boosts = _TITAN_SCOPE_BOOSTS.get(str(titan_id or "vanguard").lower(), _TITAN_SCOPE_BOOSTS["vanguard"])

        with self._lock, self._connect() as conn:
            fts_ids: set[int] = set()
            if self._fts_ok and q_tokens:
                try:
                    fts_q = " OR ".join(f'"{tok}"' for tok in list(q_tokens)[:8])
                    frows = conn.execute(
                        "SELECT rowid FROM adaptive_memories_fts WHERE adaptive_memories_fts MATCH ? LIMIT 40",
                        (fts_q,),
                    ).fetchall()
                    fts_ids = {int(fr["rowid"]) for fr in frows}
                except Exception:
                    fts_ids = set()

            rows = conn.execute(
                "SELECT * FROM adaptive_memories WHERE status = 'active' ORDER BY updated_at DESC LIMIT 200"
            ).fetchall()

            scored: list[tuple[AdaptiveMemoryRecord, float]] = []
            for r in rows:
                rec = self._row_to_record(r)
                sem = cosine_similarity(q_emb, rec.embedding) if (q_emb and rec.embedding) else 0.0
                fts_hit = 0.0
                if rec.id in fts_ids:
                    fts_hit = 0.35
                elif q_tokens:
                    hay = f"{rec.key} {rec.content}".lower()
                    overlap = sum(1 for tok in q_tokens if tok in hay)
                    if overlap:
                        fts_hit = min(0.32, 0.12 * overlap)
                age_days = max(0.0, (now - rec.updated_at) / 86400.0)
                recency = 0.22 * math.exp(-age_days / 30.0)
                importance = 0.07 * rec.importance
                pinned = 0.28 if rec.pinned else 0.0
                scope_boost = boosts.get(rec.titan_scope, 0.0) + boosts.get(rec.category, 0.0)
                score = sem * 0.45 + fts_hit + recency + importance + pinned + scope_boost
                scored.append((rec, round(score, 4)))

            scored.sort(key=lambda pair: pair[1], reverse=True)
            top = scored[: max(1, int(limit))]

            if touch and top:
                for rec, _sc in top:
                    conn.execute(
                        "UPDATE adaptive_memories SET access_count = access_count + 1, last_accessed_at = ? WHERE id = ?",
                        (now, rec.id),
                    )
                conn.commit()
            return top

    def build_prompt_block(
        self,
        query: str,
        *,
        titan_id: str = "vanguard",
        max_chars: int = 1000,
        limit: int = 8,
    ) -> str:
        """Render a compact, token-budgeted [ADAPTIVE MEMORY] block."""
        items = self.retrieve(query, titan_id=titan_id, limit=limit, touch=True)
        if not items:
            return ""
        lines = ["[ADAPTIVE MEMORY]"]
        used = len(lines[0])
        for rec, _sc in items:
            line = f"- ({rec.category}) {rec.key}: {rec.content}"
            if used + len(line) + 1 > max_chars:
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines) if len(lines) > 1 else ""

    # ------------------------------------------------------------------
    # Memory Inspector API
    # ------------------------------------------------------------------

    def list_memories(
        self,
        *,
        query: str = "",
        category: str = "",
        status: str = "active",
        limit: int = 100,
    ) -> list[AdaptiveMemoryRecord]:
        sql = "SELECT * FROM adaptive_memories WHERE 1=1"
        params: list[Any] = []
        if status and status in VALID_STATUSES:
            sql += " AND status = ?"
            params.append(status)
        if category and category in VALID_CATEGORIES:
            sql += " AND category = ?"
            params.append(category)
        if query.strip():
            like = f"%{query.strip()}%"
            sql += " AND (content LIKE ? OR key LIKE ?)"
            params.extend([like, like])
        sql += " ORDER BY pinned DESC, importance DESC, updated_at DESC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_record(r) for r in rows]

    def add_manual(
        self,
        content: str,
        *,
        category: str = "fact",
        key: str = "",
        importance: int = 3,
        pinned: bool = False,
        titan_scope: str = "global",
    ) -> tuple[Optional[AdaptiveMemoryRecord], str]:
        return self.upsert_memory(
            key=key or f"{category}.{_slugify(content[:28])}",
            content=content,
            category=category,
            confidence=1.0,
            importance=importance,
            source_session="manual",
            pinned=pinned,
            titan_scope=titan_scope,
        )

    def edit_memory(
        self,
        mem_id: int,
        *,
        content: Optional[str] = None,
        category: Optional[str] = None,
        importance: Optional[int] = None,
        pinned: Optional[bool] = None,
        titan_scope: Optional[str] = None,
    ) -> bool:
        if content is not None and contains_secret(content):
            return False
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM adaptive_memories WHERE id = ?", (int(mem_id),)).fetchone()
            if row is None:
                return False
            new_content = row["content"] if content is None else str(content).strip()
            new_cat = row["category"] if (category is None or category not in VALID_CATEGORIES) else category
            new_imp = row["importance"] if importance is None else max(1, min(5, int(importance)))
            new_pin = row["pinned"] if pinned is None else (1 if pinned else 0)
            new_scope = row["titan_scope"] if (titan_scope is None or titan_scope not in VALID_SCOPES) else titan_scope
            new_emb = json.dumps(compute_local_embedding(f"{row['key']} {new_content}"))
            conn.execute(
                """
                UPDATE adaptive_memories
                SET content=?, category=?, importance=?, pinned=?, titan_scope=?, embedding_json=?, updated_at=?
                WHERE id=?
                """,
                (new_content, new_cat, new_imp, new_pin, new_scope, new_emb, now, int(mem_id)),
            )
            if row["status"] == "active":
                self._fts_upsert(conn, int(mem_id), new_content, str(row["key"]), str(new_cat))
            conn.commit()
            return True

    def set_pinned(self, mem_id: int, pinned: bool) -> bool:
        return self.edit_memory(mem_id, pinned=bool(pinned))

    def forget_memory(self, mem_id: int) -> bool:
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE adaptive_memories SET status = 'forgotten', pinned = 0, updated_at = ? WHERE id = ?",
                (now, int(mem_id)),
            )
            self._fts_delete(conn, int(mem_id))
            conn.commit()
            return cur.rowcount > 0

    def delete_memory(self, mem_id: int) -> bool:
        with self._lock, self._connect() as conn:
            self._fts_delete(conn, int(mem_id))
            cur = conn.execute("DELETE FROM adaptive_memories WHERE id = ?", (int(mem_id),))
            conn.commit()
            return cur.rowcount > 0

    def clear_unpinned(self) -> int:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM adaptive_memories WHERE status = 'active' AND pinned = 0"
            ).fetchall()
            for r in rows:
                self._fts_delete(conn, int(r["id"]))
            cur = conn.execute(
                "DELETE FROM adaptive_memories WHERE status = 'active' AND pinned = 0"
            )
            conn.commit()
            return int(cur.rowcount)

    def export_json(self) -> str:
        records = self.list_memories(status="", limit=1000)
        return json.dumps([r.to_dict() for r in records], indent=2)

    def import_json(self, payload: str) -> int:
        data = json.loads(payload)
        if not isinstance(data, list):
            raise ValueError("Expected JSON array of memory records")
        imported = 0
        for item in data:
            if not isinstance(item, dict):
                continue
            if item.get("status") in ("superseded", "forgotten"):
                continue
            rec, st = self.upsert_memory(
                key=str(item.get("key") or ""),
                content=str(item.get("content") or ""),
                category=str(item.get("category") or "fact"),
                confidence=float(item.get("confidence", 0.85)),
                importance=int(item.get("importance", 3)),
                source_session=str(item.get("source_session") or "import"),
                pinned=bool(item.get("pinned", False)),
                titan_scope=str(item.get("titan_scope") or "global"),
            )
            if rec is not None and st in ("inserted", "superseded"):
                imported += 1
        return imported


_DEFAULT_ADAPTIVE_MEM: Optional[AdaptiveMemoryEngine] = None
_AM_LOCK = threading.Lock()


def get_adaptive_memory() -> AdaptiveMemoryEngine:
    global _DEFAULT_ADAPTIVE_MEM
    with _AM_LOCK:
        if _DEFAULT_ADAPTIVE_MEM is None:
            _DEFAULT_ADAPTIVE_MEM = AdaptiveMemoryEngine()
        return _DEFAULT_ADAPTIVE_MEM


__all__ = [
    "AdaptiveMemoryEngine",
    "AdaptiveMemoryRecord",
    "DEFAULT_ADDRESS",
    "VALID_CATEGORIES",
    "VALID_SCOPES",
    "VALID_STATUSES",
    "compute_local_embedding",
    "contains_secret",
    "cosine_similarity",
    "extract_facts_heuristic",
    "get_adaptive_memory",
    "is_ephemeral_junk",
]
