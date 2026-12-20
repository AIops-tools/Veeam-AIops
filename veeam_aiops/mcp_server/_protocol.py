"""Project dictionary outcomes into the MCP envelope after governance finishes."""
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult


class OutcomeMCPServer(MCPServer):
    """Keep raw CLI/Python contracts, audit and MCP dictionary outcomes consistent."""

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        if context is None:
            context = Context(mcp_server=self, subscriptions=self._subscriptions)
        # Use the SDK's validation/execution path exactly once. Governance sees
        # the original dict before conversion and completes audit/undo handling.
        raw = await self._tool_manager.call_tool(name, arguments, context, convert_result=False)
        tool = self._tool_manager.get_tool(name)
        result = tool.fn_metadata.convert_result(raw)
        if isinstance(result, CallToolResult) and isinstance(raw, dict):
            if raw.get("error") or raw.get("outcomeUnknown") is True:
                result = result.model_copy(update={"is_error": True})
        return result
