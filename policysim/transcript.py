"""可接續的呼叫紀錄：每次模型回應一列 JSONL。"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Callable

from .prompts import retry_message

MAX_ATTEMPTS = 3  # 第一次 + 最多重試 2 次


class Transcript:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.model = ""
        self._lock = threading.Lock()
        self._attempts: dict[tuple[str, int], dict] = {}
        self._done: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        chunks = data.split(b"\n")  # 只以 LF 分列；回應中的 U+2028 等字元不會被拆開
        tail = chunks.pop()  # 檔案以換行結尾時為 b""；否則是最後一列（可能寫到一半）
        rows = []
        for i, chunk in enumerate(chunks):
            if not chunk.strip():
                continue
            try:
                rows.append(json.loads(chunk.decode("utf-8")))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ValueError(f"{self.path} 第 {i + 1} 列損毀")
        if tail.strip():
            try:
                rows.append(json.loads(tail.decode("utf-8")))
                repaired = data + b"\n"  # 完整的最後一列只是少了換行
            except (UnicodeDecodeError, json.JSONDecodeError):
                repaired = data[: len(data) - len(tail)]  # 寫到一半被中斷：丟掉這一列
            self.path.write_bytes(repaired)
        for r in rows:
            if r.get("type") == "attempt":
                self._attempts[(r["key"], r["n"])] = r
            elif r.get("type") == "done":
                self._done[r["key"]] = r

    def _append(self, row: dict) -> dict:
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            if row["type"] == "attempt":
                self._attempts[(row["key"], row["n"])] = row
            else:
                self._done[row["key"]] = row
        return row

    def attempt(self, key: str, n: int) -> dict | None:
        return self._attempts.get((key, n))

    def record_attempt(self, key: str, n: int, *, messages: list[dict], output: str) -> dict:
        return self._append({"type": "attempt", "key": key, "n": n, "messages": messages, "output": output,
                             "model": self.model, "ts": time.time()})

    def done(self, key: str) -> dict | None:
        return self._done.get(key)

    def record_done(self, key: str, *, output: str, flags: list[str]) -> dict:
        return self._append({"type": "done", "key": key, "output": output, "flags": flags,
                             "model": self.model, "ts": time.time()})

    def call_step(self, client, key: str, messages: list[dict],
                  validate: Callable[[str], str | None]) -> tuple[str, int]:
        done = self.done(key)
        if done is not None:
            return done["output"], 0
        convo = list(messages)
        output = ""
        for n in range(MAX_ATTEMPTS):
            recorded = self.attempt(key, n)
            if recorded is not None:
                output = recorded["output"]
            else:
                output = client.complete(convo)
                self.record_attempt(key, n, messages=convo, output=output)
            error = validate(output)
            if error is None:
                return output, n + 1
            convo = convo + [{"role": "assistant", "content": output}, retry_message(error)]
        return output, MAX_ATTEMPTS
