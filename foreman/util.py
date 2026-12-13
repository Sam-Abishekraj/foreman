from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path


def utcnow() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def data_dir() -> Path:
    override = os.environ.get("FOREMAN_DATA")
    if override:
        return Path(override)
    bundled = Path(__file__).resolve().parent.parent / "data"
    if (bundled / "directory.json").exists():
        return bundled
    cwd = Path.cwd() / "data"
    if (cwd / "directory.json").exists():
        return cwd
    raise FileNotFoundError("directory.json not found; set FOREMAN_DATA")


def parse_json_object(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def checkpoint_dsn(database_url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://"):
        if database_url.startswith(prefix):
            return "postgresql://" + database_url[len(prefix) :]
    return database_url
