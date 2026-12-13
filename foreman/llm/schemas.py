from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RouteDecision(BaseModel):
    route: Literal["access", "incident", "knowledge", "escalate"]
    reason: str = Field(min_length=1, max_length=400)


class Handoff(BaseModel):
    route: Literal["access", "incident", "escalate"]
    reason: str = Field(min_length=1, max_length=400)


class AccessParse(BaseModel):
    entitlement_key: str = Field(default="", max_length=64)
    justification: str = Field(min_length=1, max_length=400)


class IncidentAssessment(BaseModel):
    severity: Literal["sev1", "sev2", "sev3", "sev4"]
    component: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=400)
    next_steps: list[str] = Field(min_length=1, max_length=4)


class KnowledgeAnswer(BaseModel):
    answer: str = Field(default="", max_length=4000)
    citations: list[str] = Field(default_factory=list, max_length=5)
    confident: bool
