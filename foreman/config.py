from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://foreman:foreman@localhost:5432/foreman"
    redis_url: str = "redis://localhost:6379/0"
    llm_provider: str = "mock"
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    embedding_backend: str = "hash"
    chroma_path: str = ".chroma"
    demo_seed: bool = False
    api_url: str = "http://localhost:8000"
    llm_attempts: int = 2


def get_settings() -> Settings:
    return Settings()
