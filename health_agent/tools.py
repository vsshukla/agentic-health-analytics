"""Data-tool adapters. The graph depends on the DataTools port, not on how tools are reached."""

import json
import os
import sys
from typing import Any, Protocol

from . import mcp_server


class DataTools(Protocol):
    async def tables(self) -> list[str]: ...
    async def schema(self) -> str: ...
    async def glossary(self) -> dict[str, str]: ...
    async def run_sql(self, sql: str, approved: bool = False) -> dict: ...


class LocalDataTools:
    """Calls the MCP server's tool functions in-process (same governance, no subprocess)."""

    async def tables(self) -> list[str]:
        return mcp_server.list_tables()["tables"]

    async def schema(self) -> str:
        return mcp_server.get_schema()

    async def glossary(self) -> dict[str, str]:
        return mcp_server.get_metric_definitions()

    async def run_sql(self, sql: str, approved: bool = False) -> dict:
        return mcp_server.run_sql(sql, approved)


def _parse(output: Any) -> Any:
    """Normalise MCP tool output (string or content blocks) back into Python data."""
    if isinstance(output, tuple):
        output = output[0]
    if isinstance(output, list):
        output = "".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", str(b)) for b in output)
    try:
        return json.loads(output)
    except (TypeError, json.JSONDecodeError):
        return output


class MCPDataTools:
    """Reaches the health-data MCP server over the Model Context Protocol."""

    def __init__(self, tools: dict[str, Any]):
        self._tools = tools

    @classmethod
    async def connect(cls, connection: dict | None = None) -> "MCPDataTools":
        from langchain_mcp_adapters.client import MultiServerMCPClient

        connection = connection or {
            "command": sys.executable,
            "args": ["-m", "health_agent.mcp_server"],
            "transport": "stdio",
            "env": dict(os.environ),
        }
        client = MultiServerMCPClient({"health-data": connection})
        return cls({t.name: t for t in await client.get_tools()})

    async def _call(self, name: str, **kwargs: Any) -> Any:
        return _parse(await self._tools[name].ainvoke(kwargs))

    async def tables(self) -> list[str]:
        return (await self._call("list_tables"))["tables"]

    async def schema(self) -> str:
        return await self._call("get_schema")

    async def glossary(self) -> dict[str, str]:
        return await self._call("get_metric_definitions")

    async def run_sql(self, sql: str, approved: bool = False) -> dict:
        result = await self._call("run_sql", sql=sql, approved=approved)
        if not isinstance(result, dict):
            raise RuntimeError(str(result))
        return result
