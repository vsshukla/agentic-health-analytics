"""Execution-accuracy evals: does the agent's SQL return the same data as the reference SQL?

Run: uv run python evals/run_evals.py   (needs a model API key; writes evals/report.md)
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.types import Command  # noqa: E402

from health_agent import db  # noqa: E402
from health_agent.agents import LLMAgents  # noqa: E402
from health_agent.config import get_settings  # noqa: E402
from health_agent.graph import build_graph  # noqa: E402
from health_agent.tools import LocalDataTools  # noqa: E402

HERE = Path(__file__).resolve().parent


def normalise(rows: list[list]) -> list[tuple]:
    """Compare values only: ignore column names/order of rows, round floats."""
    return sorted(tuple(round(v, 1) if isinstance(v, float) else v for v in r) for r in rows)


def matches(expected: list[list], actual: list[list]) -> bool:
    exp, act = normalise(expected), normalise(actual)
    if exp == act:
        return True
    # Accept extra columns in the agent's answer if every expected value appears in its row.
    return len(exp) == len(act) and all(set(e) <= set(a) for e, a in zip(exp, act, strict=True))


async def main() -> None:
    settings = get_settings()
    graph = build_graph(LLMAgents(settings.model), LocalDataTools(), checkpointer=InMemorySaver())
    cases = json.loads((HERE / "golden.json").read_text())
    rows, passed = [], 0
    for i, case in enumerate(cases):
        cfg = {"configurable": {"thread_id": f"eval-{i}"}}
        start = time.perf_counter()
        state = await graph.ainvoke({"question": case["question"]}, cfg)
        if state.get("__interrupt__"):
            state = await graph.ainvoke(Command(resume={"approved": True}), cfg)
        latency = time.perf_counter() - start
        answer = state.get("answer") or {}
        ok = answer.get("status") == "answered" and matches(db.run_query(case["sql"])["rows"], answer["result"]["rows"])
        passed += ok
        rows.append(f"| {case['question']} | {'✅' if ok else '❌'} | {state.get('attempts', 0)} | {latency:.1f}s |")
        print(("PASS" if ok else "FAIL"), case["question"])

    accuracy = 100 * passed / len(cases)
    report = (
        f"# Eval report\n\nModel: `{settings.model}` · Execution accuracy: **{accuracy:.0f}%** "
        f"({passed}/{len(cases)})\n\n| Question | Correct | SQL attempts | Latency |\n|---|---|---|---|\n"
        + "\n".join(rows)
        + "\n"
    )
    (HERE / "report.md").write_text(report)
    print(f"\nExecution accuracy: {accuracy:.0f}%  → evals/report.md")


if __name__ == "__main__":
    asyncio.run(main())
