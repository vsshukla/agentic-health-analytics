.PHONY: install seed run mcp test lint evals docker

install:
	uv sync

seed:
	uv run python data/seed.py

run: seed
	uv run uvicorn health_agent.api:app --reload

mcp:
	uv run health-mcp

test: seed
	uv run pytest -q

lint:
	uv run ruff check . && uv run ruff format --check .

evals: seed
	uv run python evals/run_evals.py

docker:
	docker compose up --build
