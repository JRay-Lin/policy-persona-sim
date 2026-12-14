"""確定性規則：由 Python 負責、每次結果都必須一樣的部分。"""
from __future__ import annotations

import json
from dataclasses import dataclass

SPEECH_LIMIT = 500


@dataclass(frozen=True)
class Citation:
    persuader_id: str
    argument: str


@dataclass(frozen=True)
class Vote:
    score: int
    reason: str
    changed_because: Citation | None = None


class VoteParseError(ValueError):
    pass


def _first_json_object(text: str) -> dict:
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    raise VoteParseError("找不到 JSON 物件，請只輸出規定格式的 JSON。")


def _parse_score(value) -> int:
    if isinstance(value, bool):
        raise VoteParseError("score 必須是 1 到 5 的整數。")
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if not isinstance(value, int) or not 1 <= value <= 5:
        raise VoteParseError("score 必須是 1 到 5 的整數。")
    return value


def _parse_citation(value) -> Citation | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise VoteParseError("changed_because 必須是 null 或含 persuader_id 與 argument 的物件。")
    pid, arg = value.get("persuader_id"), value.get("argument")
    if not (isinstance(pid, str) and pid.strip() and isinstance(arg, str) and arg.strip()):
        raise VoteParseError("changed_because 必須包含非空字串 persuader_id 與 argument。")
    return Citation(pid.strip(), arg.strip())


def parse_vote(text: str, *, final: bool) -> Vote:
    obj = _first_json_object(text)
    score = _parse_score(obj.get("score"))
    reason = obj.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise VoteParseError("reason 必須是非空字串。")
    citation = None
    if final:
        if "changed_because" not in obj:
            raise VoteParseError("最終投票必須包含 changed_because 欄位（沒改票請填 null）。")
        citation = _parse_citation(obj["changed_because"])
    return Vote(score, reason.strip(), citation)


def check_speech(text: str) -> bool:
    return len(text.strip()) <= SPEECH_LIMIT


def truncate_speech(text: str) -> str:
    return text.strip()[:SPEECH_LIMIT]
