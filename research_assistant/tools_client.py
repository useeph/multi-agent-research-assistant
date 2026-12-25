"""MCP client side: connects to the research-tools server over stdio and adapts
its tools to the Anthropic Messages API tool format."""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Protocol

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class ToolProvider(Protocol):
    def anthropic_tools(self) -> list[dict[str, Any]]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str: ...


class MCPToolProvider:
    def __init__(self, session: ClientSession, tools: list[Any]):
        self.session = session
        self._tools = tools

    def anthropic_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": t.inputSchema or {"type": "object", "properties": {}},
            }
            for t in self._tools
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        result = await self.session.call_tool(name, arguments)
        parts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        text = "\n".join(parts)
        if result.isError:
            return f"ERROR: {text}"
        return text


@asynccontextmanager
async def mcp_tools() -> AsyncIterator[MCPToolProvider]:
    """Spawn the MCP server as a subprocess (stdio) and yield a tool provider."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "research_assistant.mcp_server"],
        env={**os.environ},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            yield MCPToolProvider(session, listed.tools)
