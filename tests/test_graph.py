from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from health_agent.graph import build_graph
from health_agent.tools import LocalDataTools

GOOD = "SELECT r.name, COUNT(*) AS n FROM cases c JOIN regions r ON r.region_id = c.region_id GROUP BY r.name"


def cfg(tid="t1"):
    return {"configurable": {"thread_id": tid}}


async def test_happy_path(fake_agents):
    graph = build_graph(fake_agents([GOOD]), LocalDataTools(), checkpointer=InMemorySaver())
    state = await graph.ainvoke({"question": "Cases by region?"}, cfg())
    assert state["answer"]["status"] == "answered"
    assert state["answer"]["result"]["row_count"] == 4
    assert state["attempts"] == 1


async def test_self_corrects_after_guard_and_db_errors(fake_agents):
    agents = fake_agents(["DROP TABLE cases", "SELECT nope FROM regions", GOOD])
    graph = build_graph(agents, LocalDataTools(), checkpointer=InMemorySaver())
    state = await graph.ainvoke({"question": "Cases by region?"}, cfg())
    assert state["answer"]["status"] == "answered" and state["attempts"] == 3
    assert agents.feedback_seen[0] is None
    assert "read-only" in agents.feedback_seen[1]
    assert "Execution error" in agents.feedback_seen[2]


async def test_gives_up_after_max_attempts(fake_agents):
    graph = build_graph(fake_agents(["DELETE FROM cases"] * 3), LocalDataTools(), checkpointer=InMemorySaver())
    state = await graph.ainvoke({"question": "x?"}, cfg())
    assert state["answer"]["status"] == "failed" and len(state["errors"]) == 3


async def test_human_in_the_loop_approve_and_reject(fake_agents):
    row_level = "SELECT case_id, age_group FROM cases WHERE outcome = 'deceased'"
    graph = build_graph(fake_agents([row_level, row_level]), LocalDataTools(), checkpointer=InMemorySaver())

    paused = await graph.ainvoke({"question": "List deceased cases"}, cfg("a"))
    assert paused["__interrupt__"][0].value["type"] == "approval"
    done = await graph.ainvoke(Command(resume={"approved": True}), cfg("a"))
    assert done["answer"]["status"] == "answered" and done["result"]["row_count"] > 0

    await graph.ainvoke({"question": "List deceased cases"}, cfg("b"))
    done = await graph.ainvoke(Command(resume={"approved": False}), cfg("b"))
    assert done["answer"]["status"] == "rejected"


async def test_routes_definitions_and_out_of_scope(fake_agents):
    graph = build_graph(fake_agents([], intent="definition"), LocalDataTools())
    assert (
        "SUM(cases.hospitalized)"
        in (await graph.ainvoke({"question": "What is hospitalization rate?"}))["answer"]["summary"]
    )
    graph = build_graph(fake_agents([], intent="out_of_scope"), LocalDataTools())
    assert (await graph.ainvoke({"question": "Should I take aspirin?"}))["answer"]["status"] == "out_of_scope"
