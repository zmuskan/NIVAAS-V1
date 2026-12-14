"""Shared test setup.

Settings modules require DATABASE_URL at import time. Use the project .env
when it exists (local development), otherwise a placeholder so pure unit
tests run anywhere. Tests that need a live database skip themselves when it
is unreachable.
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

if "DATABASE_URL" not in os.environ and ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("DATABASE_URL="):
            os.environ["DATABASE_URL"] = line.split("=", 1)[1].strip()
os.environ.setdefault("DATABASE_URL", "postgresql://placeholder:placeholder@127.0.0.1:1/placeholder")
# Tests exercise the deterministic path unless a test opts into an LLM.
os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("NIVBOT_RATE_LIMIT_PER_MINUTE", "1000")
