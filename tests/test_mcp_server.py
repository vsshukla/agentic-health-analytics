import pytest

from health_agent import mcp_server
from health_agent.guardrails import UnsafeSQLError
from health_agent.tools import MCPDataTools


def test_tools_are_registered():
    names = {t.name for t in mcp_server.mcp._tool_manager.list_tools()}
    assert names == {"list_tables", "get_schema", "get_metric_definitions", "run_sql"}


def test_run_sql_is_governed():
    out = mcp_server.run_sql("SELECT COUNT(*) AS n FROM cases")
    assert out["rows"] == [[5000]] and out["sql"].endswith("LIMIT 200")
    with pytest.raises(UnsafeSQLError):
        mcp_server.run_sql("SELECT case_id FROM cases")  # patient-level, not approved
    assert mcp_server.run_sql("SELECT case_id FROM cases", approved=True)["row_count"] == 200


async def test_end_to_end_over_mcp_stdio():
    """Spawns the real MCP server and talks to it over the protocol."""
    tools = await MCPDataTools.connect()
    assert await tools.tables() == ["cases", "diseases", "regions"]
    assert "hospitalization_rate" in await tools.glossary()
    result = await tools.run_sql("SELECT name FROM regions ORDER BY name")
    assert [r[0] for r in result["rows"]] == ["East", "North", "South", "West"]
    with pytest.raises(Exception, match="read-only"):
        await tools.run_sql("DROP TABLE cases")
