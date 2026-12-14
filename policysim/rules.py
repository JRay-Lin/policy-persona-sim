"""確定性規則：由 Python 負責、每次結果都必須一樣的部分。"""
from __future__ import annotations

import json
import statistics
import unicodedata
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
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            raise VoteParseError("score 必須是 1 到 5 的整數。") from None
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


# ---- 統計與檢查 ----

CITATION_THRESHOLD = 0.5
CONTRADICTION_PERSUADABILITY = 4
CONTRADICTION_DELTA = 3
SYCOPHANCY_DROP = 0.5


@dataclass(frozen=True)
class VoteStats:
    n: int
    mean: float | None
    std: float | None
    distribution: dict[int, int]


def vote_stats(scores: list[int]) -> VoteStats:
    dist = {s: scores.count(s) for s in range(1, 6)}
    if not scores:
        return VoteStats(0, None, None, dist)
    return VoteStats(len(scores), statistics.fmean(scores), statistics.pstdev(scores), dist)


def _normalize(text: str) -> str:
    return "".join(c for c in text if unicodedata.category(c)[0] not in "PZS" and not c.isspace())


def _bigrams(text: str) -> set[str]:
    return {text[i:i + 2] for i in range(len(text) - 1)}


def bigram_overlap(argument: str, source: str) -> float:
    arg = _bigrams(_normalize(argument))
    if not arg:
        return 0.0
    return len(arg & _bigrams(_normalize(source))) / len(arg)


def check_citation(voter_id: str, citation: Citation, speeches_by_id: dict[str, list[str]]) -> str | None:
    if citation.persuader_id not in speeches_by_id:
        return "引用的角色不存在"
    if citation.persuader_id == voter_id:
        return "引用自己"
    source = "\n".join(speeches_by_id[citation.persuader_id])
    if bigram_overlap(citation.argument, source) < CITATION_THRESHOLD:
        return "論點與該角色發言不符"
    return None


def is_contradiction(persona, delta: int | None) -> bool:
    return (delta is not None and persona.persuadability >= CONTRADICTION_PERSUADABILITY
            and abs(delta) >= CONTRADICTION_DELTA)


def sycophancy_warning(std0: float | None, std_final: float | None) -> bool:
    if std0 is None or std_final is None or std0 <= 0:
        return False
    return (std0 - std_final) / std0 > SYCOPHANCY_DROP
