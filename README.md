# Agentic Health Analytics

**Ask healthcare questions in plain English. A team of LangGraph agents plans the analysis, writes governed SQL through an MCP server, pauses for human approval before touching patient-level data, and returns an answer with a chart, the SQL and follow-up questions.**

[![CI](https://github.com/vsshukla/agentic-health-analytics/actions/workflows/ci.yml/badge.svg)](https://github.com/vsshukla/agentic-health-analytics/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![LangGraph](https://img.shields.io/badge/LangGraph-1.x-1C3C3C)
![MCP](https://img.shields.io/badge/MCP-server%20%2B%20client-6D5BD0)
![FastAPI](https://img.shields.io/badge/FastAPI-SSE%20streaming-009688)
![uv](https://img.shields.io/badge/uv-managed-DE5FE9)

![Demo UI](docs/demo.webp)

> Built by [Vikas Shukla](https://vsshukla.github.io), Senior Tech Lead & GenAI Architect. This is an open, synthetic-data reference of patterns I use in production healthcare GenAI work: multi-agent orchestration, governed data access, human oversight and measurable quality.

---

## What it does

| Task | How it is handled |
|---|---|
| Answer analytics questions ("Which region had the highest dengue hospitalization rate?") | Supervisor → planner → SQL engineer → guard → execute → insight writer |
| Explain business metrics ("What does case fatality rate mean?") | Routed to the glossary path, answered only from approved definitions |
| Protect patient-level data | Non-aggregated queries on patient tables **pause the graph** until a human approves or rejects |
| Recover from bad SQL | Guard or database errors go back to the SQL engineer (max 3 attempts), then the graph stops safely |
| Refuse off-topic or medical-advice requests | Supervisor routes to a polite decline |
| Serve any MCP client | The same data tools work from Claude Desktop, Cursor, VS Code or other agents |
| Prove quality | Execution-accuracy evals against a golden set, plus 26 deterministic tests |

## Architecture

```mermaid
flowchart LR
    U([User / UI]) -->|REST + SSE| API[FastAPI]
    API --> G

    subgraph G[LangGraph workflow · checkpointed per thread]
        S{Supervisor} -->|data question| C[Load context]
        S -->|definition| D[Glossary answer]
        S -->|out of scope| X[Decline]
        C --> P[Planner agent] --> W[SQL engineer agent] --> GD{Guard<br/>sqlglot AST}
        GD -->|unsafe| W
        GD -->|patient-level rows| H[[Human approval<br/>interrupt]]
        GD -->|safe| E[Execute]
        H -->|approve| E
        H -->|reject| R[Rejected]
        E -->|DB error| W
        E --> I[Insight agent]
    end

    C & E -. MCP .-> M[(health-data<br/>MCP server)]
    M --> DB[(Read-only<br/>warehouse)]
    CD([Claude Desktop / Cursor]) -. MCP .-> M
```

### Design decisions

- **LangGraph state machine, not a free-running agent loop.** Every step is an explicit node with typed state, so behaviour is predictable, testable and easy to audit. Conditional edges make the retry and approval paths visible in code.
- **MCP as the data boundary.** Agents never hold a database connection. They call `list_tables`, `get_schema`, `get_metric_definitions` and `run_sql` on an MCP server, which is reusable by any MCP-compatible client.
- **Defence in depth.** SQL is checked in the graph *and* again inside the MCP server, and the database is opened read-only. A prompt-injected query still cannot write data.
- **AST-level guardrails with sqlglot**, not regex: single statement, `SELECT`/`WITH` only, allow-listed tables (CTEs understood), automatic row limit, and detection of non-aggregated patient-level reads.
- **Human-in-the-loop with `interrupt()`** and a checkpointer: the run pauses, the API returns `needs_approval`, and `POST /v1/threads/{id}/resume` continues from the exact same state.
- **Structured outputs everywhere.** Each agent returns a Pydantic model (`Route`, `QueryPlan`, `SQLDraft`, `Insight`), so no fragile text parsing.
- **Ports and adapters.** The graph depends on `Agents` and `DataTools` protocols. Production uses LLM agents + MCP; tests use scripted agents, so CI needs no API key.
- **Model-agnostic.** One setting switches between OpenAI, Azure OpenAI, Anthropic Claude, AWS Bedrock or local Ollama via `init_chat_model`.
- **Observable.** Every node writes a trace line that streams to the UI. Langfuse is enabled by setting its keys; LangSmith works with `LANGSMITH_TRACING=true`.

## Tech stack

| Layer | Tools |
|---|---|
| Orchestration | LangGraph 1.x (StateGraph, conditional edges, `interrupt`, checkpointer) |
| Tools protocol | Model Context Protocol: `mcp` FastMCP server, `langchain-mcp-adapters` client |
| LLM | LangChain `init_chat_model` with structured output (OpenAI, Azure, Anthropic, Bedrock, Ollama) |
| Governance | sqlglot AST checks, read-only connection, PHI approval gate |
| API | FastAPI, Server-Sent Events streaming (`sse-starlette`), Pydantic v2, pydantic-settings |
| Quality | pytest + pytest-asyncio (26 tests incl. real MCP stdio round-trip), execution-accuracy evals |
| Ops | uv, Ruff, Docker, Docker Compose, GitHub Actions; Langfuse / LangSmith tracing |

## Quick start

```bash
git clone https://github.com/vsshukla/agentic-health-analytics.git
cd agentic-health-analytics
uv sync                                  # install
uv run python data/seed.py               # create the synthetic warehouse
cp .env.example .env                     # set MODEL and your API key
uv run uvicorn health_agent.api:app --reload
```

Open <http://localhost:8000> for the UI or <http://localhost:8000/docs> for the API.

Or with Docker: `docker compose up --build`

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/ask` | Run the workflow; returns an answer or `needs_approval` |
| `POST` | `/v1/ask/stream` | Same, streamed as SSE events: `thread`, `step`, `approval`, `answer` |
| `POST` | `/v1/threads/{thread_id}/resume` | Approve or reject a paused query: `{"approved": true}` |
| `GET` | `/health` | Liveness |

```bash
curl -s localhost:8000/v1/ask -H 'Content-Type: application/json' \
  -d '{"question": "List the deceased tuberculosis cases"}'
# → {"thread_id": "...", "status": "needs_approval", "approval": {"sql": "...", "reason": "Returns patient-level rows ..."}}

curl -s localhost:8000/v1/threads/<thread_id>/resume -H 'Content-Type: application/json' -d '{"approved": true}'
```

## Use the MCP server from Claude Desktop or Cursor

```json
{
  "mcpServers": {
    "health-data": {
      "command": "uv",
      "args": ["--directory", "/path/to/agentic-health-analytics", "run", "health-mcp"]
    }
  }
}
```

For remote clients: `uv run health-mcp --transport streamable-http --port 8001` (endpoint `/mcp`; Docker Compose also starts it on port 8001).

## Quality

```bash
uv run pytest            # 26 tests, no API key needed
uv run python evals/run_evals.py   # needs a model key; writes evals/report.md
```

- **Tests** cover guardrails (writes, multi-statements, unknown tables, PRAGMA, parse errors), the MCP server over a real stdio connection, every graph path (happy path, self-correction, give-up, approve, reject, glossary, out-of-scope) and the HTTP and SSE API.
- **Evals** compare the result set of the agents' SQL with a reference query for each question in `evals/golden.json` (execution accuracy, attempts and latency per question).

## Project structure

```
health_agent/
  graph.py        LangGraph workflow: nodes, routing, retry and approval paths
  agents.py       Supervisor, planner, SQL engineer, insight writer (structured output)
  mcp_server.py   health-data MCP server (tools + glossary resource)
  tools.py        DataTools port with MCP and in-process adapters
  guardrails.py   sqlglot governance and PHI approval rule
  api.py          FastAPI: REST, SSE streaming, resume, tracing hooks
  db.py, config.py
  static/         Single-page UI with live agent trace and approval buttons
evals/            Golden questions and execution-accuracy runner
tests/            pytest suite
data/seed.py      Synthetic epidemiology data (5,000 cases, 4 regions, 5 diseases)
```

## Taking it to production

The same design scales: replace SQLite with Snowflake or PostgreSQL behind the MCP server, swap `InMemorySaver` for the Postgres checkpointer, put the API behind your identity provider, and send traces to Langfuse or LangSmith. Approvals can be routed to a reviewer queue instead of the UI.

## Data

All data is synthetic and generated by `data/seed.py`. No real patient information is used.

## License

MIT
