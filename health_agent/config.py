"""Typed settings, loaded from environment variables or a .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Any provider supported by LangChain's init_chat_model, e.g.
    #   openai:gpt-4.1-mini | azure_openai:<deployment> | anthropic:claude-sonnet-4-5
    #   bedrock_converse:<model-id> | ollama:llama3.1
    model: str = "openai:gpt-4.1-mini"
    db_path: Path = ROOT / "data" / "health.db"
    use_mcp: bool = True  # False = call the same governed tools in-process (handy for local dev)
    max_sql_attempts: int = 3
    max_rows: int = 200


@lru_cache
def get_settings() -> Settings:
    return Settings()
