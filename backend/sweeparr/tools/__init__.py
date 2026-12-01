"""External cleanup tools Sweeparr controls through adapters (registered by tool id)."""

import httpx

from sweeparr.tools.base import ToolAdapter, ToolConfig
from sweeparr.tools.cleanuparr import CleanuparrTool
from sweeparr.tools.qbit_manage import QbitManageTool

TOOLS: dict[str, type[ToolAdapter]] = {
    CleanuparrTool.tool_id: CleanuparrTool,
    QbitManageTool.tool_id: QbitManageTool,
}


def make_tool(tool_id: str, http: httpx.AsyncClient, cfg: ToolConfig) -> ToolAdapter | None:
    """An adapter for a registered tool, or None if unknown, not enabled, or its URL is missing."""
    cls = TOOLS.get(tool_id)
    if cls is None or not cfg.enabled or not cfg.url:
        return None
    return cls(http, cfg)
