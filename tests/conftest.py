import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from health_agent.agents import Insight, QueryPlan, Route, SQLDraft  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded_db():
    subprocess.run([sys.executable, str(ROOT / "data" / "seed.py")], check=True, capture_output=True)
    os.environ["DB_PATH"] = str(ROOT / "data" / "health.db")


class FakeAgents:
    """Scripted agents so the orchestration is tested deterministically, without an LLM."""

    def __init__(self, sqls: list[str], intent: str = "data_question"):
        self.sqls = list(sqls)
        self.intent = intent
        self.feedback_seen: list[str | None] = []

    async def route(self, question):
        return Route(intent=self.intent, reason="test")

    async def plan(self, question, schema, glossary):
        return QueryPlan(tables=["cases", "regions"], steps=["join", "aggregate"])

    async def write_sql(self, question, schema, plan, feedback):
        self.feedback_seen.append(feedback)
        return SQLDraft(sql=self.sqls.pop(0), rationale="test")

    async def explain(self, question, sql, result):
        return Insight(
            summary=f"{result['row_count']} rows", key_findings=["f"], chart="bar", follow_up_questions=["q"]
        )

    async def define(self, question, glossary):
        return glossary["hospitalization_rate"]


@pytest.fixture
def fake_agents():
    return FakeAgents
