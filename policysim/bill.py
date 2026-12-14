"""讀取法案文字（PDF 或純文字）。"""
from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader

_HEADER = re.compile(r"^\s*立法院第.*議案關係文書\s*$")


def load_bill(path: str | Path) -> str:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    elif suffix in (".txt", ".md"):
        text = path.read_text(encoding="utf-8")
    else:
        raise ValueError(f"不支援的檔案格式：{suffix}（請用 .pdf、.txt 或 .md）")
    lines = [ln for ln in text.splitlines() if not _HEADER.match(ln)]
    return "\n".join(lines).strip()
