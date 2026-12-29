"""
core/mcp_client.py — Optional Model Context Protocol (MCP) Connector Registry.

Gracefully degrades if the optional ``mcp`` Python package is not installed —
never crashes startup. Lets users configure external MCP servers (Gmail,
Calendar, GitHub, Drive, Notes) without hardcoding every API inside Hexvert.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

log = logging.getLogger("hexvert.mcp_client")


def is_mcp_installed() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("mcp") is not None
    except Exception:
        return False


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    command: str
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    enabled: bool = True


class MCPConnectorRegistry:
    """Lightweight registry & availability probe for configured MCP servers."""

    def __init__(self) -> None:
        self._servers: dict[str, MCPServerConfig] = {}

    @property
    def available(self) -> bool:
        return is_mcp_installed()

    def register(self, cfg: MCPServerConfig) -> None:
        self._servers[cfg.name.strip().lower()] = cfg

    def remove(self, name: str) -> bool:
        return self._servers.pop(name.strip().lower(), None) is not None

    def list_servers(self) -> list[MCPServerConfig]:
        return list(self._servers.values())

    def status_summary(self) -> dict[str, Any]:
        return {
            "mcp_installed": self.available,
            "configured_servers": [s.name for s in self._servers.values()],
            "enabled_count": sum(1 for s in self._servers.values() if s.enabled),
        }

    def call_tool_stub(self, server_name: str, tool_name: str, arguments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Safe call wrapper returning structured error when MCP package/server is unavailable."""
        if not self.available:
            return {
                "ok": False,
                "error": "Optional 'mcp' package is not installed.",
                "install_hint": "pip install mcp",
            }
        cfg = self._servers.get(server_name.strip().lower())
        if cfg is None or not cfg.enabled:
            return {"ok": False, "error": f"MCP server '{server_name}' is not configured or enabled."}
        log.debug("MCP call requested: %s.%s args=%s", server_name, tool_name, arguments)
        return {
            "ok": False,
            "error": "Active MCP session not connected in this process.",
            "server": cfg.name,
            "tool": tool_name,
        }


__all__ = [
    "MCPConnectorRegistry",
    "MCPServerConfig",
    "is_mcp_installed",
]
