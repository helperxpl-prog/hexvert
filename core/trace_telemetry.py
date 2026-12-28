"""
core/trace_telemetry.py — Local Eval & Interaction Trace Ring-Buffer.

Records structured telemetry for debugging & optimization (strictly local, zero
external reporting):
  - event_type (turn, tool_call, failover, memory_hit, error)
  - active Titan chassis, model used, latency ms, token estimate, ok flag
  - Aggregated summary stats (hit rate, p95/avg latency, failover counts,
    per-Titan usage)
"""
from __future__ import annotations

import json
import threading
import time
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass(frozen=True)
class TraceEvent:
    event_type: str
    name: str
    titan_id: str = "vanguard"
    model: str = ""
    latency_ms: float = 0.0
    tokens_est: int = 0
    ok: bool = True
    meta: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)


class TraceTelemetry:
    """In-memory ring buffer + optional JSONL persistence for local evals."""

    def __init__(self, *, maxlen: int = 500, jsonl_path: Optional[Path] = None) -> None:
        self._buf: deque[TraceEvent] = deque(maxlen=max(20, int(maxlen)))
        self._jsonl_path = Path(jsonl_path) if jsonl_path is not None else None
        self._lock = threading.RLock()

    def record(
        self,
        event_type: str,
        name: str,
        *,
        titan_id: str = "vanguard",
        model: str = "",
        latency_ms: float = 0.0,
        tokens_est: int = 0,
        ok: bool = True,
        meta: Optional[dict[str, Any]] = None,
    ) -> TraceEvent:
        ev = TraceEvent(
            event_type=str(event_type or "turn"),
            name=str(name or ""),
            titan_id=str(titan_id or "vanguard"),
            model=str(model or ""),
            latency_ms=max(0.0, float(latency_ms)),
            tokens_est=max(0, int(tokens_est)),
            ok=bool(ok),
            meta=dict(meta or {}),
        )
        with self._lock:
            self._buf.append(ev)
        if self._jsonl_path is not None:
            try:
                self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)
                with self._jsonl_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(asdict(ev)) + "\n")
            except Exception:
                pass
        return ev

    def recent(self, *, event_type: str = "", limit: int = 50) -> list[TraceEvent]:
        with self._lock:
            items = list(self._buf)
        if event_type:
            items = [e for e in items if e.event_type == event_type]
        return items[-max(1, int(limit)):]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            items = list(self._buf)
        if not items:
            return {"total": 0, "ok_rate": 1.0, "avg_latency_ms": 0.0, "failovers": 0, "by_titan": {}, "by_model": {}}
        lats = sorted(e.latency_ms for e in items if e.latency_ms > 0)
        ok_cnt = sum(1 for e in items if e.ok)
        failovers = sum(1 for e in items if e.event_type == "failover")
        p95 = lats[min(len(lats) - 1, int(len(lats) * 0.95))] if lats else 0.0
        return {
            "total": len(items),
            "ok_rate": round(ok_cnt / len(items), 4),
            "avg_latency_ms": round(sum(lats) / len(lats), 2) if lats else 0.0,
            "p95_latency_ms": round(p95, 2),
            "tokens_est_total": sum(e.tokens_est for e in items),
            "failovers": failovers,
            "by_titan": dict(Counter(e.titan_id for e in items)),
            "by_model": dict(Counter(e.model for e in items if e.model)),
        }


_DEFAULT_TRACE: Optional[TraceTelemetry] = None
_TRACE_LOCK = threading.Lock()


def get_trace_telemetry() -> TraceTelemetry:
    global _DEFAULT_TRACE
    with _TRACE_LOCK:
        if _DEFAULT_TRACE is None:
            _DEFAULT_TRACE = TraceTelemetry()
        return _DEFAULT_TRACE


__all__ = ["TraceEvent", "TraceTelemetry", "get_trace_telemetry"]
