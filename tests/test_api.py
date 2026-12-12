from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from health_agent.api import create_app
from health_agent.graph import build_graph
from health_agent.tools import LocalDataTools

ROW_LEVEL = "SELECT case_id FROM cases WHERE outcome = 'deceased'"


def client(fake_agents, sqls):
    graph = build_graph(fake_agents(sqls), LocalDataTools(), checkpointer=InMemorySaver())
    return TestClient(create_app(graph))


def test_ask_and_health(fake_agents):
    with client(fake_agents, ["SELECT name, population FROM regions"]) as c:
        assert c.get("/health").json() == {"status": "ok"}
        body = c.post("/v1/ask", json={"question": "Population by region?"}).json()
        assert body["status"] == "answered" and body["result"]["row_count"] == 4 and body["trace"]


def test_approval_flow_over_http(fake_agents):
    with client(fake_agents, [ROW_LEVEL]) as c:
        paused = c.post("/v1/ask", json={"question": "List deceased cases"}).json()
        assert paused["status"] == "needs_approval"
        done = c.post(f"/v1/threads/{paused['thread_id']}/resume", json={"approved": True}).json()
        assert done["status"] == "answered"
        assert c.post(f"/v1/threads/{paused['thread_id']}/resume", json={"approved": True}).status_code == 404


def test_streaming_emits_steps_and_answer(fake_agents):
    with client(fake_agents, ["SELECT name FROM regions"]) as c:
        text = c.post("/v1/ask/stream", json={"question": "Regions?"}).text
        assert "event: step" in text and "event: answer" in text and "sql_writer" in text
