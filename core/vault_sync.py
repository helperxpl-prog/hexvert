"""
core/vault_sync.py — Second-Brain Markdown / Obsidian Vault Connector.

Safe path-confined connector for Obsidian, Logseq, or plain Markdown vaults:
  - Daily note creation & timestamped capture (`Daily/YYYY-MM-DD.md`)
  - Wikilink (`[[Topic]]`) parser & backlink finder
  - Tag & full-text search across notes
  - Structured meeting / study note export with YAML frontmatter
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import threading
from pathlib import Path
from typing import Optional

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
_TAG_RE = re.compile(r"(?<!\w)#([A-Za-z][A-Za-z0-9_/\-]*)")


def _default_vault_dir() -> Path:
    env = os.getenv("BT_VAULT_DIR", "").strip()
    if env:
        return Path(env)
    try:
        from core.bt_suite_tab import load_bt_suite_prefs
        saved = str(load_bt_suite_prefs().get("vault_dir") or "").strip()
        if saved and Path(saved).is_dir():
            return Path(saved)
    except Exception:
        pass
    try:
        from core.paths import get_data_dir
        return Path(get_data_dir()) / "vault"
    except Exception:
        return Path("data") / "vault"


class VaultSync:
    """Path-safe Markdown / Obsidian vault reader & writer."""

    def __init__(self, vault_dir: Optional[Path] = None) -> None:
        self._root = (Path(vault_dir) if vault_dir is not None else _default_vault_dir()).resolve()
        self._lock = threading.RLock()

    @property
    def root(self) -> Path:
        return self._root

    def _safe_path(self, rel_path: str) -> Path:
        clean = str(rel_path or "").strip().lstrip("/\\")
        if not clean.endswith(".md"):
            clean += ".md"
        candidate = (self._root / clean).resolve()
        if candidate != self._root and self._root not in candidate.parents:
            raise ValueError(f"Path traversal blocked outside vault: {rel_path!r}")
        return candidate

    def ensure_ready(self) -> Path:
        with self._lock:
            self._root.mkdir(parents=True, exist_ok=True)
        return self._root

    def write_note(
        self,
        rel_path: str,
        body: str,
        *,
        tags: Optional[list[str]] = None,
        title: str = "",
        append: bool = False,
    ) -> Path:
        target = self._safe_path(rel_path)
        with self._lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            if append and target.is_file():
                existing = target.read_text(encoding="utf-8", errors="replace")
                target.write_text(existing.rstrip() + "\n\n" + body.strip() + "\n", encoding="utf-8")
                return target
            fm_lines = []
            if title or tags:
                fm_lines.append("---")
                if title:
                    fm_lines.append(f"title: {title}")
                if tags:
                    fm_lines.append("tags: [" + ", ".join(t.lstrip("#") for t in tags) + "]")
                fm_lines.append(f"updated: {_dt.datetime.now().isoformat(timespec='seconds')}")
                fm_lines.append("---\n")
            target.write_text("\n".join(fm_lines) + body.strip() + "\n", encoding="utf-8")
        return target

    def append_daily(self, entry: str, *, date: Optional[_dt.date] = None, heading: str = "Captures") -> Path:
        d = date or _dt.date.today()
        rel = f"Daily/{d.isoformat()}.md"
        target = self._safe_path(rel)
        stamp = _dt.datetime.now().strftime("%H:%M")
        line = f"- [{stamp}] {str(entry or '').strip()}"
        with self._lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_file():
                content = f"---\ntitle: {d.isoformat()}\ntags: [daily, bt7274]\n---\n\n# {d.isoformat()}\n\n## {heading}\n{line}\n"
                target.write_text(content, encoding="utf-8")
            else:
                existing = target.read_text(encoding="utf-8", errors="replace")
                if f"## {heading}" not in existing:
                    existing = existing.rstrip() + f"\n\n## {heading}\n"
                target.write_text(existing.rstrip() + f"\n{line}\n", encoding="utf-8")
        return target

    def extract_wikilinks(self, text: str) -> list[str]:
        return list(dict.fromkeys(m.strip() for m in _WIKILINK_RE.findall(text or "") if m.strip()))

    def extract_tags(self, text: str) -> list[str]:
        raw = str(text or "")
        tags = [m.strip().lower() for m in _TAG_RE.findall(raw) if m.strip()]
        m_fm = re.match(r"^---\s*\n(.*?)\n---", raw, flags=re.S)
        if m_fm:
            m_list = re.search(r"^tags:\s*\[([^\]]*)\]", m_fm.group(1), flags=re.M | re.I)
            if m_list:
                for tok in m_list.group(1).split(","):
                    clean = tok.strip().strip("'\"").lstrip("#").lower()
                    if clean:
                        tags.append(clean)
        return list(dict.fromkeys(tags))

    def find_backlinks(self, note_stem: str) -> list[str]:
        needle = str(note_stem or "").strip().lower().removesuffix(".md")
        if not needle or not self._root.is_dir():
            return []
        hits: list[str] = []
        for p in sorted(self._root.rglob("*.md")):
            try:
                txt = p.read_text(encoding="utf-8", errors="replace")
                links = {lk.lower() for lk in self.extract_wikilinks(txt)}
                if needle in links:
                    hits.append(p.relative_to(self._root).as_posix())
            except Exception:
                continue
        return hits

    def search_notes(self, query: str = "", *, tag: str = "", limit: int = 20) -> list[dict[str, object]]:
        if not self._root.is_dir():
            return []
        q = str(query or "").strip().lower()
        t_filter = str(tag or "").strip().lstrip("#").lower()
        results: list[dict[str, object]] = []
        for p in sorted(self._root.rglob("*.md")):
            try:
                txt = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            tags = self.extract_tags(txt)
            if t_filter and t_filter not in tags:
                continue
            if q and q not in p.name.lower() and q not in txt.lower():
                continue
            results.append(
                {
                    "path": p.relative_to(self._root).as_posix(),
                    "stem": p.stem,
                    "tags": tags,
                    "links": self.extract_wikilinks(txt),
                    "snippet": txt[:180].replace("\n", " ").strip(),
                }
            )
            if len(results) >= max(1, int(limit)):
                break
        return results


_DEFAULT_VAULT: Optional[VaultSync] = None
_VAULT_LOCK = threading.Lock()


def get_vault_sync() -> VaultSync:
    global _DEFAULT_VAULT
    with _VAULT_LOCK:
        if _DEFAULT_VAULT is None or _DEFAULT_VAULT.root != _default_vault_dir().resolve():
            _DEFAULT_VAULT = VaultSync()
        return _DEFAULT_VAULT


__all__ = ["VaultSync", "get_vault_sync"]
