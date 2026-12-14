"""模擬流程：產生角色 → 第 0 次投票 → 開場 → R 回合討論 → 最終投票。"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import prompts
from .persona import Persona, dedupe_ids, slugify_id
from .rules import SPEECH_LIMIT, Vote, VoteParseError, check_speech, parse_vote, truncate_speech
from .transcript import Transcript

_PERSONA_FIELDS = ["id", "name", "background", "interests", "values", "red_lines", "persuadability",
                   "knowledge", "speaking_style"]


@dataclass
class SimResult:
    personas: list[Persona]
    vote0: dict[str, Vote | None] = field(default_factory=dict)
    openings: dict[str, str] = field(default_factory=dict)
    rounds: list[dict[str, str]] = field(default_factory=list)
    final: dict[str, Vote | None] = field(default_factory=dict)
    flags: list[tuple[str, str]] = field(default_factory=list)


def _parse_personas(text: str, k: int) -> list[Persona]:
    start = text.find("[")
    if start < 0:
        raise ValueError("找不到 JSON 陣列")
    try:
        data, _ = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON 格式錯誤：{e}") from e
    if not isinstance(data, list) or not all(isinstance(d, dict) for d in data):
        raise ValueError("必須是由物件組成的 JSON 陣列")
    if len(data) < k:
        raise ValueError(f"需要 {k} 個角色，只收到 {len(data)} 個")
    personas = []
    for d in data:
        missing = [f for f in _PERSONA_FIELDS if f not in d]
        if missing:
            raise ValueError(f"角色缺少欄位：{', '.join(missing)}")
        try:
            pers = int(d["persuadability"])
        except (TypeError, ValueError):
            raise ValueError("persuadability 必須是 1–5 的整數")
        if not 1 <= pers <= 5:
            raise ValueError("persuadability 必須是 1–5 的整數")
        values = {f: str(d[f]) for f in _PERSONA_FIELDS if f != "persuadability"}
        values["id"] = slugify_id(values["id"])
        personas.append(Persona(**values, persuadability=pers, notes=str(d.get("notes") or "")))
    return dedupe_ids(personas)[:k]


def generate_personas(client, transcript: Transcript, bill: str, k: int, key: str = "personas") -> list[Persona]:
    def validate(out: str) -> str | None:
        try:
            _parse_personas(out, k)
        except ValueError as e:
            return str(e)
        return None

    out, _ = transcript.call_step(client, key, prompts.persona_generation(bill, k), validate)
    personas = _parse_personas(out, k)  # 三次都失敗時在這裡丟出 ValueError
    if transcript.done(key) is None:
        transcript.record_done(key, output=out, flags=[])
    return personas


def format_history(personas: list[Persona], openings: dict[str, str], rounds: list[dict[str, str]]) -> str:
    names = {p.id: p.name for p in personas}
    blocks = [f"【開場】{pid}（{names[pid]}）：{openings[pid]}" for pid in names if pid in openings]
    for r, speeches in enumerate(rounds, start=1):
        blocks += [f"【第 {r} 回合】{pid}（{names[pid]}）：{speeches[pid]}" for pid in names if pid in speeches]
    return "\n\n".join(blocks)


def _vote_step(client, transcript, key, messages, final) -> tuple[Vote | None, list[str]]:
    def validate(out: str) -> str | None:
        try:
            parse_vote(out, final=final)
        except VoteParseError as e:
            return str(e)
        return None

    done = transcript.done(key)
    if done is None:
        out, _ = transcript.call_step(client, key, messages, validate)
        flags = [] if validate(out) is None else ["invalid"]
        done = transcript.record_done(key, output=out, flags=flags)
    if "invalid" in done["flags"]:
        return None, done["flags"]
    return parse_vote(done["output"], final=final), done["flags"]


def _speech_step(client, transcript, key, messages) -> tuple[str, list[str]]:
    def validate(out: str) -> str | None:
        if check_speech(out):
            return None
        return f"發言超過 {SPEECH_LIMIT} 字（目前 {len(out.strip())} 字），請縮短。"

    done = transcript.done(key)
    if done is None:
        out, _ = transcript.call_step(client, key, messages, validate)
        if check_speech(out):
            done = transcript.record_done(key, output=out.strip(), flags=[])
        else:
            done = transcript.record_done(key, output=truncate_speech(out), flags=["truncated"])
    return done["output"], done["flags"]


def run_simulation(client, transcript: Transcript, bill: str, personas: list[Persona], R: int,
                   concurrency: int = 1) -> SimResult:
    result = SimResult(personas=list(personas))

    def phase(make_key, step):
        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
            outs = list(pool.map(step, personas))
        values = {}
        for p, (value, flags) in zip(personas, outs):
            values[p.id] = value
            result.flags.extend((make_key(p), f) for f in flags)
        return values

    result.vote0 = phase(lambda p: f"vote0:{p.id}", lambda p: _vote_step(
        client, transcript, f"vote0:{p.id}",
        prompts.vote(bill, p, final=False, history=None, own_vote0=None), final=False))

    result.openings = phase(lambda p: f"open:{p.id}", lambda p: _speech_step(
        client, transcript, f"open:{p.id}", prompts.opening(bill, p, result.vote0[p.id])))

    for r in range(1, R + 1):
        history = format_history(personas, result.openings, result.rounds)
        speeches = phase(lambda p, r=r: f"round{r}:{p.id}", lambda p, r=r, h=history: _speech_step(
            client, transcript, f"round{r}:{p.id}", prompts.discussion(bill, p, result.vote0[p.id], h, r)))
        result.rounds.append(speeches)

    history = format_history(personas, result.openings, result.rounds)
    result.final = phase(lambda p: f"final:{p.id}", lambda p: _vote_step(
        client, transcript, f"final:{p.id}",
        prompts.vote(bill, p, final=True, history=history, own_vote0=result.vote0[p.id]), final=True))
    return result
