"""MCP server: governed, read-only access to the health warehouse.

Usable by this project's agents and by any MCP client (Claude Desktop, Cursor, VS Code, other agents).
Run:  uv run python -m health_agent.mcp_server                       # stdio
      uv run python -m health_agent.mcp_server --transport streamable-http
"""

import argparse
import json

from mcp.server.fastmcp import FastMCP

from . import db
from .config import get_settings
from .guardrails import UnsafeSQLError, validate_sql

mcp = FastMCP(
    "health-data",
    instructions="Read-only, governed access to a synthetic epidemiology warehouse. "
    "Call get_schema and get_metric_definitions before writing SQL.",
)

GLOSSARY = {
    "incidence_per_100k": "COUNT(cases) / regions.population * 100000 for the chosen period.",
    "hospitalization_rate": "SUM(cases.hospitalized) / COUNT(cases), as a percentage.",
    "case_fatality_rate": "Share of cases with outcome = 'deceased', as a percentage.",
    "reporting_period": "cases.report_date is an ISO date (YYYY-MM-DD); data covers calendar year 2025.",
}


@mcp.tool()
def list_tables() -> dict:
    """List the tables an agent may query."""
    return {"tables": db.list_tables()}


@mcp.tool()
def get_schema() -> str:
    """Return every table's columns plus two sample rows."""
    return db.describe_schema()


@mcp.tool()
def get_metric_definitions() -> dict:
    """Return the approved business definitions for healthcare metrics."""
    return GLOSSARY


@mcp.tool()
def run_sql(sql: str, approved: bool = False) -> dict:
    """Run one read-only SELECT. Patient-level (non-aggregated) queries need approved=true from a human."""
    guard = validate_sql(sql, db.list_tables(), get_settings().max_rows)  # defence in depth: checked again here
    if guard.needs_approval and not approved:
        raise UnsafeSQLError("Patient-level data requires human approval (approved=true).")
    return {"sql": guard.sql, **db.run_query(guard.sql)}


@mcp.resource("glossary://metrics")
def metrics_resource() -> str:
    """Metric definitions as an MCP resource."""
    return json.dumps(GLOSSARY, indent=2)


def main() -> None:
    parser = argparse.ArgumentParser(description="health-data MCP server")
    parser.add_argument("--transport", choices=["stdio", "streamable-http", "sse"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    mcp.settings.host, mcp.settings.port = args.host, args.port
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
