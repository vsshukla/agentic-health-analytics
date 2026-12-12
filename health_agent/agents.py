"""Specialist agents. Each one returns a typed Pydantic object (structured output), never free text."""

import json
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class Route(BaseModel):
    intent: Literal["data_question", "definition", "out_of_scope"]
    reason: str


class QueryPlan(BaseModel):
    tables: list[str]
    joins: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list, description="Glossary metrics used, if any")
    steps: list[str]


class SQLDraft(BaseModel):
    sql: str = Field(description="One SQLite SELECT statement")
    rationale: str


class Insight(BaseModel):
    summary: str = Field(description="2-3 plain-English sentences with the key numbers")
    key_findings: list[str]
    chart: Literal["bar", "line", "table", "none"]
    follow_up_questions: list[str]


class Agents(Protocol):
    async def route(self, question: str) -> Route: ...
    async def plan(self, question: str, schema: str, glossary: dict) -> QueryPlan: ...
    async def write_sql(self, question: str, schema: str, plan: QueryPlan, feedback: str | None) -> SQLDraft: ...
    async def explain(self, question: str, sql: str, result: dict) -> Insight: ...
    async def define(self, question: str, glossary: dict) -> str: ...


SUPERVISOR = """You are the supervisor of a healthcare analytics team.
Classify the user's message:
- data_question: needs numbers from the epidemiology warehouse (cases, diseases, regions, 2025).
- definition: asks what a metric or term means.
- out_of_scope: anything else, including individual medical advice."""

PLANNER = """You are a senior healthcare data analyst. Plan how to answer the question with SQL.
Use only the tables and columns in the schema. Use the approved metric definitions exactly.
Prefer aggregated answers; never select patient-level rows unless the user explicitly asks for them."""

SQL_ENGINEER = """You are a SQL engineer. Write ONE read-only SQLite SELECT that follows the plan.
Use explicit JOINs and readable column aliases. Round percentages to 2 decimals.
If feedback from a failed attempt is given, fix exactly that problem."""

INSIGHT_WRITER = """You are an insight writer for healthcare leaders. Explain the result in plain English
with the key numbers, list the findings, pick the best chart, and suggest follow-up questions.
Never invent numbers that are not in the result."""


class LLMAgents:
    """Provider-agnostic implementation using LangChain's init_chat_model."""

    def __init__(self, model: str):
        from langchain.chat_models import init_chat_model

        self.llm = init_chat_model(model, temperature=0)

    async def _ask(self, schema: type[BaseModel], system: str, user: str):
        return await self.llm.with_structured_output(schema).ainvoke([("system", system), ("user", user)])

    async def route(self, question: str) -> Route:
        return await self._ask(Route, SUPERVISOR, question)

    async def plan(self, question: str, schema: str, glossary: dict) -> QueryPlan:
        user = f"Schema:\n{schema}\n\nMetric definitions:\n{json.dumps(glossary, indent=2)}\n\nQuestion: {question}"
        return await self._ask(QueryPlan, PLANNER, user)

    async def write_sql(self, question: str, schema: str, plan: QueryPlan, feedback: str | None) -> SQLDraft:
        user = f"Schema:\n{schema}\n\nPlan:\n{plan.model_dump_json(indent=2)}\n\nQuestion: {question}"
        if feedback:
            user += f"\n\nThe previous attempt failed: {feedback}"
        return await self._ask(SQLDraft, SQL_ENGINEER, user)

    async def explain(self, question: str, sql: str, result: dict) -> Insight:
        preview = {**result, "rows": result["rows"][:50]}
        user = f"Question: {question}\nSQL: {sql}\nResult: {json.dumps(preview, default=str)}"
        return await self._ask(Insight, INSIGHT_WRITER, user)

    async def define(self, question: str, glossary: dict) -> str:
        msg = await self.llm.ainvoke(
            [("system", "Answer using only these approved definitions:\n" + json.dumps(glossary)), ("user", question)]
        )
        return str(msg.content)
