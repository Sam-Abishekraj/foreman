from __future__ import annotations

import logging
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from foreman.config import Settings, get_settings
from foreman.errors import OutputError, TransientError
from foreman.llm.mock import (
    ROUTE_REASON,
    answer_from_passages,
    assess_incident,
    classify,
    parse_access,
)
from foreman.util import parse_json_object

logger = logging.getLogger(__name__)

_RETRYABLE = {429, 500, 502, 503}


class Provider(Protocol):
    def complete_json(self, system: str, user: str) -> dict: ...


class MockProvider:
    def complete_json(self, system: str, user: str) -> dict:
        task = _task_name(system)
        request = _field(user, "request") or user
        if task == "route":
            route = classify(request)
            return {"route": route, "reason": ROUTE_REASON[route]}
        if task == "handoff":
            route = classify(request)
            if route == "knowledge":
                route = "escalate"
            return {"route": route, "reason": "No KB article was close enough."}
        if task == "access":
            return parse_access(request, _field(user, "department"))
        if task == "incident":
            return assess_incident(request)
        if task == "knowledge":
            return answer_from_passages(user)
        raise OutputError(f"unknown task {task}")


class GroqProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def complete_json(self, system: str, user: str) -> dict:
        if not self.settings.groq_api_key:
            raise OutputError("GROQ_API_KEY is not set")
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
            json={
                "model": self.settings.groq_model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=45,
        )
        if response.status_code in _RETRYABLE:
            raise TransientError(f"Groq returned {response.status_code}")
        if response.status_code >= 400:
            raise OutputError(f"Groq returned {response.status_code}")
        content = response.json()["choices"][0]["message"]["content"]
        return parse_json_object(content)


class OllamaProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def complete_json(self, system: str, user: str) -> dict:
        try:
            response = httpx.post(
                f"{self.settings.ollama_base_url.rstrip('/')}/api/chat",
                json={
                    "model": self.settings.ollama_model,
                    "stream": False,
                    "format": "json",
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "options": {"temperature": 0},
                },
                timeout=90,
            )
        except httpx.HTTPError as exc:
            raise TransientError(str(exc)) from exc
        if response.status_code in _RETRYABLE:
            raise TransientError(f"Ollama returned {response.status_code}")
        if response.status_code >= 400:
            raise OutputError(f"Ollama returned {response.status_code}")
        content = response.json()["message"]["content"]
        return parse_json_object(content)


class LLM:
    def __init__(self, provider: Provider, attempts: int = 2) -> None:
        self.provider = provider
        self.attempts = attempts

    def complete(self, schema: type[BaseModel], system: str, user: str) -> BaseModel:
        prompt = user
        last: Exception | None = None
        for _ in range(self.attempts):
            try:
                raw = self.provider.complete_json(system, prompt)
            except (OutputError, TransientError):
                raise
            except Exception as exc:
                last = exc
                prompt = (
                    f"{user}\n\nYour previous output was not valid JSON ({exc}). "
                    "Return one JSON object and nothing else."
                )
                continue
            try:
                return schema.model_validate(raw)
            except ValidationError as exc:
                last = exc
                detail = str(exc)[:1500]
                prompt = (
                    f"{user}\n\nYour previous output failed validation:\n{detail}\n"
                    "Return one JSON object that matches the schema."
                )
                logger.info("model output failed validation, retrying")
        raise OutputError(str(last))


def build_provider(settings: Settings | None = None) -> Provider:
    settings = settings or get_settings()
    name = settings.llm_provider.lower()
    if name == "mock":
        return MockProvider()
    if name == "groq":
        return GroqProvider(settings)
    if name == "ollama":
        return OllamaProvider(settings)
    raise OutputError(f"Unknown LLM_PROVIDER {settings.llm_provider}")


def build_llm(settings: Settings | None = None) -> LLM:
    settings = settings or get_settings()
    return LLM(build_provider(settings), attempts=settings.llm_attempts)


_llm: LLM | None = None


def get_llm() -> LLM:
    global _llm
    if _llm is None:
        _llm = build_llm()
    return _llm


def set_llm(llm: LLM | None) -> None:
    global _llm
    _llm = llm


def _task_name(system: str) -> str:
    first = system.strip().splitlines()[0].lower()
    if first.startswith("task:"):
        return first.split(":", 1)[1].strip()
    return ""


def _field(text: str, name: str) -> str:
    prefix = f"{name}:"
    for line in text.splitlines():
        if line.lower().startswith(prefix):
            return line.split(":", 1)[1].strip()
    return ""
