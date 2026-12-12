"""LangGraph orchestration: supervisor routing, plan → SQL → guard → (human approval) → execute → insight,
with a bounded self-correction loop and checkpointed state per conversation thread."""

from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .agents import Agents, QueryPlan
from .guardrails import UnsafeSQLError, validate_sql
from .tools import DataTools


class AgentState(TypedDict, total=False):
    question: str
    intent: str
    tables: list[str]
    schema: str
    glossary: dict[str, str]
    plan: dict[str, Any]
    sql: str | None
    needs_approval: bool
    approval_reason: str | None
    approved: bool
    feedback: str | None
    attempts: int
    errors: list[str]
    result: dict | None
    answer: dict | None
    trace: list[str]


def build_graph(agents: Agents, tools: DataTools, *, max_attempts: int = 3, max_rows: int = 200, checkpointer=None):
    def log(state: AgentState, msg: str) -> list[str]:
        return [*state.get("trace", []), msg]

    async def supervisor(state: AgentState) -> AgentState:
        route = await agents.route(state["question"])
        # Reset per-question fields; the thread keeps the conversation history.
        return {
            "intent": route.intent,
            "sql": None,
            "result": None,
            "answer": None,
            "feedback": None,
            "attempts": 0,
            "errors": [],
            "approved": False,
            "needs_approval": False,
            "trace": [f"supervisor: routed to {route.intent} ({route.reason})"],
        }

    async def load_context(state: AgentState) -> AgentState:
        tables, schema, glossary = await tools.tables(), await tools.schema(), await tools.glossary()
        return {
            "tables": tables,
            "schema": schema,
            "glossary": glossary,
            "trace": log(state, f"context: {len(tables)} tables, {len(glossary)} metric definitions"),
        }

    async def planner(state: AgentState) -> AgentState:
        plan = await agents.plan(state["question"], state["schema"], state["glossary"])
        return {"plan": plan.model_dump(), "trace": log(state, f"planner: {len(plan.steps)} steps over {plan.tables}")}

    async def sql_writer(state: AgentState) -> AgentState:
        draft = await agents.write_sql(
            state["question"], state["schema"], QueryPlan(**state["plan"]), state.get("feedback")
        )
        attempt = state.get("attempts", 0) + 1
        return {"sql": draft.sql, "attempts": attempt, "trace": log(state, f"sql_writer: attempt {attempt}")}

    async def guard(state: AgentState) -> AgentState:
        try:
            g = validate_sql(state["sql"] or "", state["tables"], max_rows)
        except UnsafeSQLError as err:
            return {
                "feedback": str(err),
                "errors": [*state.get("errors", []), str(err)],
                "trace": log(state, f"guard: blocked ({err})"),
            }
        note = "needs human approval" if g.needs_approval else "passed"
        return {
            "sql": g.sql,
            "needs_approval": g.needs_approval,
            "approval_reason": g.reason,
            "feedback": None,
            "trace": log(state, f"guard: {note}"),
        }

    async def human_review(state: AgentState) -> AgentState:
        decision = interrupt({"type": "approval", "sql": state["sql"], "reason": state["approval_reason"]})
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        return {"approved": approved, "trace": log(state, f"human_review: {'approved' if approved else 'rejected'}")}

    async def execute(state: AgentState) -> AgentState:
        try:
            result = await tools.run_sql(state["sql"], approved=state.get("approved", False))
        except Exception as err:  # DB/MCP errors go back to the SQL engineer
            return {
                "feedback": f"Execution error: {err}",
                "errors": [*state.get("errors", []), str(err)],
                "trace": log(state, "execute: failed, sending error back to sql_writer"),
            }
        return {"result": result, "feedback": None, "trace": log(state, f"execute: {result['row_count']} rows")}

    async def insight(state: AgentState) -> AgentState:
        ins = await agents.explain(state["question"], state["sql"], state["result"])
        answer = {
            "status": "answered",
            "sql": state["sql"],
            "result": state["result"],
            **ins.model_dump(),
            "attempts": state["attempts"],
        }
        return {"answer": answer, "trace": log(state, "insight: summary ready")}

    async def define(state: AgentState) -> AgentState:
        glossary = await tools.glossary()
        text = await agents.define(state["question"], glossary)
        return {"answer": {"status": "answered", "summary": text}, "trace": log(state, "glossary: answered")}

    async def decline(state: AgentState) -> AgentState:
        msg = "I can only answer analytics questions about the epidemiology data, not give medical advice."
        return {"answer": {"status": "out_of_scope", "summary": msg}, "trace": log(state, "declined")}

    async def give_up(state: AgentState) -> AgentState:
        return {
            "answer": {
                "status": "failed",
                "summary": "Could not produce a safe, working query.",
                "errors": state.get("errors", []),
            },
            "trace": log(state, "stopped after max attempts"),
        }

    async def rejected(state: AgentState) -> AgentState:
        return {
            "answer": {"status": "rejected", "summary": "The reviewer rejected this query.", "sql": state["sql"]},
            "trace": log(state, "stopped: reviewer rejected the query"),
        }

    def retry_or_stop(state: AgentState) -> Literal["sql_writer", "give_up"]:
        return "sql_writer" if state.get("attempts", 0) < max_attempts else "give_up"

    def after_supervisor(state: AgentState) -> str:
        return {"data_question": "load_context", "definition": "define"}.get(state["intent"], "decline")

    def after_guard(state: AgentState) -> str:
        if state.get("feedback"):
            return retry_or_stop(state)
        return "human_review" if state.get("needs_approval") else "execute"

    def after_execute(state: AgentState) -> str:
        return retry_or_stop(state) if state.get("feedback") else "insight"

    g = StateGraph(AgentState)
    for name, fn in [
        ("supervisor", supervisor),
        ("load_context", load_context),
        ("planner", planner),
        ("sql_writer", sql_writer),
        ("guard", guard),
        ("human_review", human_review),
        ("execute", execute),
        ("insight", insight),
        ("define", define),
        ("decline", decline),
        ("give_up", give_up),
        ("rejected", rejected),
    ]:
        g.add_node(name, fn)

    g.add_edge(START, "supervisor")
    g.add_conditional_edges("supervisor", after_supervisor, ["load_context", "define", "decline"])
    g.add_edge("load_context", "planner")
    g.add_edge("planner", "sql_writer")
    g.add_edge("sql_writer", "guard")
    g.add_conditional_edges("guard", after_guard, ["sql_writer", "give_up", "human_review", "execute"])
    g.add_conditional_edges(
        "human_review", lambda s: "execute" if s.get("approved") else "rejected", ["execute", "rejected"]
    )
    g.add_conditional_edges("execute", after_execute, ["sql_writer", "give_up", "insight"])
    for terminal in ("insight", "define", "decline", "give_up", "rejected"):
        g.add_edge(terminal, END)
    return g.compile(checkpointer=checkpointer)
