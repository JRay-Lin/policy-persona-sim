"""所有送給模型的提示詞（繁體中文）。"""
from __future__ import annotations


def retry_message(error: str) -> dict[str, str]:
    return {"role": "user", "content": f"你上一個回答不符合規定：{error}\n請修正後重新回答，只輸出符合規定的內容。"}
