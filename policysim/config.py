"""從環境變數（.env）讀取 LLM 連線設定。"""
from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass
from typing import Mapping

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    base_url: str
    api_key: str
    model: str
    call_delay: float
    concurrency: int
    max_backoff_retries: int


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    if env is None:
        load_dotenv(Path.cwd() / ".env", override=True)
        env = os.environ
    for name in ("OPENAI_BASE_URL", "MODEL"):
        if not env.get(name):
            raise ValueError(f"缺少環境變數 {name}（請參考 .env.example）")
    return Settings(
        base_url=env["OPENAI_BASE_URL"],
        api_key=env.get("OPENAI_API_KEY") or "not-needed",
        model=env["MODEL"],
        call_delay=float(env.get("CALL_DELAY", 3)),
        concurrency=int(env.get("CONCURRENCY", 1)),
        max_backoff_retries=int(env.get("MAX_BACKOFF_RETRIES", 5)),
    )
