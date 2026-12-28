"""
core/resilience_tuner.py — Auto Cloud <-> Local Offline Failover & Hardware-Aware Model Sizing.

Provides:
  1. Cached connectivity check with zero UI blocking
  2. Automatic route decision: cloud (`gemini-helium`) vs local (`ollama` + `piper`)
     with silent recovery once network returns
  3. Hardware-aware local model recommender sized for real VRAM/RAM/CPU
     (e.g., RTX 3050 4–6 GB VRAM -> `qwen2.5:3b` / `llama3.2:3b` Q4_K_M)
"""
from __future__ import annotations

import os
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class HardwareProfile:
    gpu_name: str
    vram_mb: int
    ram_mb: int
    cpu_cores: int
    recommended_model: str
    recommended_quant: str
    recommended_ctx: int


@dataclass(frozen=True)
class FailoverDecision:
    mode: str  # "cloud" | "local_offline"
    llm_provider: str
    tts_engine: str
    online: bool
    reason: str


def detect_hardware_profile() -> HardwareProfile:
    cpu_cores = max(1, os.cpu_count() or 1)
    ram_mb = 8192
    try:
        import psutil
        ram_mb = int(psutil.virtual_memory().total / (1024 * 1024))
    except Exception:
        pass

    gpu_name = "CPU"
    vram_mb = 0
    try:
        cp = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
        )
        if cp.returncode == 0 and cp.stdout.strip():
            line = cp.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2:
                gpu_name = parts[0]
                vram_mb = int(float(parts[1]))
    except Exception:
        pass

    return recommend_local_model(gpu_name=gpu_name, vram_mb=vram_mb, ram_mb=ram_mb, cpu_cores=cpu_cores)


def recommend_local_model(*, gpu_name: str, vram_mb: int, ram_mb: int, cpu_cores: int) -> HardwareProfile:
    """Choose the best quantized local LLM for the machine's actual memory envelope."""
    if vram_mb >= 12000:
        model, quant, ctx = "qwen2.5:14b", "Q4_K_M", 8192
    elif vram_mb >= 7500:
        model, quant, ctx = "qwen2.5:7b", "Q4_K_M", 8192
    elif vram_mb >= 3500:
        # RTX 3050 4GB/6GB sweet spot: ultra-fast, leaves room for desktop + Wayland + MediaPipe
        model, quant, ctx = "qwen2.5:3b", "Q4_K_M", 4096
    elif ram_mb >= 12000:
        model, quant, ctx = "llama3.2:3b", "Q4_K_M", 4096
    else:
        model, quant, ctx = "llama3.2:1b", "Q4_K_M", 2048
    return HardwareProfile(
        gpu_name=gpu_name,
        vram_mb=int(vram_mb),
        ram_mb=int(ram_mb),
        cpu_cores=int(cpu_cores),
        recommended_model=model,
        recommended_quant=quant,
        recommended_ctx=ctx,
    )


class OfflineFailoverGuard:
    """Cached network probe driving silent cloud <-> local failover."""

    def __init__(
        self,
        *,
        probe_fn: Optional[Callable[[], bool]] = None,
        cache_ttl_s: float = 15.0,
    ) -> None:
        self._probe_fn = probe_fn or self._default_probe
        self._cache_ttl_s = max(1.0, float(cache_ttl_s))
        self._last_check = 0.0
        self._last_online = True

    def _default_probe(self) -> bool:
        for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
            try:
                with socket.create_connection((host, port), timeout=1.2):
                    return True
            except OSError:
                continue
        return False

    def is_online(self, *, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and self._last_check > 0.0 and (now - self._last_check) < self._cache_ttl_s:
            return self._last_online
        self._last_online = bool(self._probe_fn())
        self._last_check = now
        return self._last_online

    def decide(self, *, prefer_local: bool = False, force_probe: bool = False) -> FailoverDecision:
        if prefer_local:
            return FailoverDecision(
                mode="local_offline",
                llm_provider="ollama",
                tts_engine="piper",
                online=self.is_online(force=force_probe),
                reason="user_prefers_local",
            )
        online = self.is_online(force=force_probe)
        if online:
            return FailoverDecision(
                mode="cloud",
                llm_provider="gemini",
                tts_engine="live",
                online=True,
                reason="network_reachable",
            )
        return FailoverDecision(
            mode="local_offline",
            llm_provider="ollama",
            tts_engine="piper",
            online=False,
            reason="network_unreachable_auto_failover",
        )


__all__ = [
    "FailoverDecision",
    "HardwareProfile",
    "OfflineFailoverGuard",
    "detect_hardware_profile",
    "recommend_local_model",
]
