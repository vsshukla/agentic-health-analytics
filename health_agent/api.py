"""FastAPI service: sync + streaming (SSE) endpoints, human-in-the-loop resume, health and schema."""

import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from .config import get_settings

STATIC = Path(__file__).parent / "static" / "index.html"


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, examples=["Which region had the highest dengue hospitalization rate?"])
    thread_id: str | None = None


class ResumeRequest(BaseModel):
    approved: bool


def _callbacks() -> list:
    """Langfuse tracing when keys are set. LangSmith works with LANGSMITH_TRACING=true, no code needed."""
    if os.getenv("LANGFUSE_PUBLIC_KEY"):
        from langfuse.langchain import CallbackHandler

        return [CallbackHandler()]
    return []


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "callbacks": _callbacks()}


def _response(thread_id: str, state: dict) -> dict:
    if state.get("__interrupt__"):
        return {
            "thread_id": thread_id,
            "status": "needs_approval",
            "approval": state["__interrupt__"][0].value,
            "trace": state.get("trace", []),
        }
    return {"thread_id": thread_id, **(state.get("answer") or {}), "trace": state.get("trace", [])}


async def _default_graph():
    from .agents import LLMAgents
    from .graph import build_graph
    from .tools import LocalDataTools, MCPDataTools

    s = get_settings()
    tools = await MCPDataTools.connect() if s.use_mcp else LocalDataTools()
    return build_graph(
        LLMAgents(s.model), tools, max_attempts=s.max_sql_attempts, max_rows=s.max_rows, checkpointer=InMemorySaver()
    )


def create_app(graph=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.graph = graph or await _default_graph()
        yield

    app = FastAPI(title="Agentic Health Analytics", version="1.0.0", lifespan=lifespan)

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(STATIC)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/v1/ask")
    async def ask(body: AskRequest, request: Request) -> dict:
        tid = body.thread_id or str(uuid.uuid4())
        state = await request.app.state.graph.ainvoke({"question": body.question}, _config(tid))
        return _response(tid, state)

    @app.post("/v1/threads/{thread_id}/resume")
    async def resume(thread_id: str, body: ResumeRequest, request: Request) -> dict:
        graph = request.app.state.graph
        snapshot = await graph.aget_state(_config(thread_id))
        if not snapshot.next:
            raise HTTPException(404, "No pending approval for this thread.")
        state = await graph.ainvoke(Command(resume={"approved": body.approved}), _config(thread_id))
        return _response(thread_id, state)

    @app.post("/v1/ask/stream")
    async def ask_stream(body: AskRequest, request: Request) -> EventSourceResponse:
        graph = request.app.state.graph
        tid = body.thread_id or str(uuid.uuid4())

        async def events():
            yield {"event": "thread", "data": json.dumps({"thread_id": tid})}
            async for chunk in graph.astream({"question": body.question}, _config(tid), stream_mode="updates"):
                for node, update in chunk.items():
                    if node == "__interrupt__":
                        yield {"event": "approval", "data": json.dumps(update[0].value)}
                    elif update and update.get("trace"):
                        yield {"event": "step", "data": json.dumps({"node": node, "message": update["trace"][-1]})}
            final = (await graph.aget_state(_config(tid))).values
            if final.get("answer"):
                yield {"event": "answer", "data": json.dumps(final["answer"], default=str)}

        return EventSourceResponse(events())

    return app


app = create_app()
