FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY health_agent ./health_agent
COPY data ./data
RUN uv sync --no-dev --extra observability && uv run --no-sync python data/seed.py

RUN useradd --create-home app && chown -R app /app
USER app

EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uv", "run", "--no-sync", "uvicorn", "health_agent.api:app", "--host", "0.0.0.0", "--port", "8000"]
