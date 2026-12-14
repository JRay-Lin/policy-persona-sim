"""OpenAI 相容 API 的呼叫：節流、指數退避重試。"""
from __future__ import annotations

import threading
import time
from typing import Protocol

import openai

from .config import Settings


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    def complete(self, messages: list[dict[str, str]]) -> str: ...


class OpenAIClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = openai.OpenAI(base_url=settings.base_url, api_key=settings.api_key, max_retries=0)
        self._lock = threading.Lock()
        self._last_start = float("-inf")

    def _wait_for_slot(self) -> None:
        # 只在鎖內排定開始時間，網路呼叫在鎖外進行，平行呼叫不會被串行化。
        with self._lock:
            start = max(time.monotonic(), self._last_start + self.settings.call_delay)
            self._last_start = start
        delay = start - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def complete(self, messages: list[dict[str, str]]) -> str:
        last_error: Exception | None = None
        for attempt in range(self.settings.max_backoff_retries + 1):
            if attempt:
                time.sleep(self.settings.call_delay * 2 ** attempt)
            self._wait_for_slot()
            try:
                resp = self._client.chat.completions.create(
                    model=self.settings.model, messages=messages, temperature=0.8)
            except (openai.RateLimitError, openai.APIConnectionError) as e:
                last_error = e
                continue
            except openai.APIStatusError as e:
                if e.status_code >= 500:
                    last_error = e
                    continue
                raise LLMError(f"API 錯誤 {e.status_code}：{e}") from e
            content = resp.choices[0].message.content if resp.choices else None
            if content and content.strip():
                return content
            last_error = LLMError("模型回傳空白內容")
        raise LLMError(f"重試 {self.settings.max_backoff_retries} 次後仍失敗：{last_error}") from last_error
