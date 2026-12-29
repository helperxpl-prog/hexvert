"""
core/git_copilot.py — First-Class Git Status, Diff Review, Test Runner & Confirm-Gated Commit.

Strictly uses `subprocess.run([...], shell=False, timeout=...)`.
Never force-pushes, never resets hard, never commits without `confirmed=True`.
"""
from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger("hexvert.git_copilot")


@dataclass(frozen=True)
class GitResult:
    ok: bool
    command: str
    stdout: str
    stderr: str
    returncode: int


class GitCopilot:
    """Safe, read-first Git & patch review assistant bound to a repository path."""

    def __init__(self, repo_path: Optional[Path] = None, timeout_s: float = 15.0) -> None:
        self._repo = Path(repo_path).resolve() if repo_path is not None else Path.cwd().resolve()
        self._timeout = max(2.0, float(timeout_s))

    @property
    def repo_path(self) -> Path:
        return self._repo

    def _run(self, args: list[str], *, timeout: Optional[float] = None) -> GitResult:
        cmd = ["git", "-C", str(self._repo)] + args
        try:
            cp = subprocess.run(
                cmd,
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout or self._timeout,
                check=False,
            )
            return GitResult(cp.returncode == 0, " ".join(args), cp.stdout.strip(), cp.stderr.strip(), cp.returncode)
        except Exception as exc:
            return GitResult(False, " ".join(args), "", f"{type(exc).__name__}: {exc}", -1)

    def status(self, *, short: bool = True) -> GitResult:
        return self._run(["status", "--short", "--branch"] if short else ["status"])

    def branch(self) -> GitResult:
        return self._run(["rev-parse", "--abbrev-ref", "HEAD"])

    def recent_log(self, count: int = 8) -> GitResult:
        n = max(1, min(30, int(count)))
        return self._run(["log", f"-n{n}", "--oneline", "--decorate"])

    def diff(self, *, staged: bool = False, stat_only: bool = False, max_chars: int = 6000) -> GitResult:
        args = ["diff"]
        if staged:
            args.append("--staged")
        if stat_only:
            args.append("--stat")
        res = self._run(args)
        if len(res.stdout) > max_chars:
            trimmed = res.stdout[:max_chars] + f"\n... [truncated {len(res.stdout) - max_chars} chars]"
            return GitResult(res.ok, res.command, trimmed, res.stderr, res.returncode)
        return res

    def suggest_commit_message(self) -> str:
        st = self.diff(stat_only=True)
        if not st.stdout:
            st = self.diff(staged=True, stat_only=True)
        lines = [ln.strip() for ln in st.stdout.splitlines() if "|" in ln]
        if not lines:
            return "chore: update workspace files"
        files = [ln.split("|", 1)[0].strip() for ln in lines[:3]]
        suffix = f" (+{len(lines) - 3} more)" if len(lines) > 3 else ""
        return f"update: revise {', '.join(files)}{suffix}"

    def safe_commit(self, message: str, *, confirmed: bool = False, stage_all: bool = False) -> GitResult:
        if not confirmed:
            return GitResult(False, "commit", "", "Refusing to commit without confirmed=True.", 1)
        msg = str(message or "").strip()
        if not msg:
            return GitResult(False, "commit", "", "Commit message cannot be empty.", 1)
        if stage_all:
            add_r = self._run(["add", "-A"])
            if not add_r.ok:
                return add_r
        return self._run(["commit", "-m", msg])

    def run_tests(self, test_args: list[str], *, python_bin: str = "python3", timeout_s: float = 60.0) -> GitResult:
        cmd = [python_bin, "-m", "unittest"] + list(test_args)
        try:
            cp = subprocess.run(
                cmd,
                cwd=str(self._repo),
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            return GitResult(cp.returncode == 0, " ".join(cmd), cp.stdout.strip(), cp.stderr.strip(), cp.returncode)
        except Exception as exc:
            return GitResult(False, " ".join(cmd), "", f"{type(exc).__name__}: {exc}", -1)


__all__ = ["GitCopilot", "GitResult"]
