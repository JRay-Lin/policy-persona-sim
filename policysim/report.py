"""分析投票結果、請 AI 彙整，並產生給承辦人的報告。"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from . import prompts
from .persona import Persona
from .rules import (VoteStats, check_citation, is_contradiction, sycophancy_warning, vote_stats)
from .simulation import SimResult, format_history
from .transcript import Transcript

DISCLAIMER = "本報告由 AI 模擬產生，不代表真實民意，僅供參考；決定權在承辦人。"
AMENDMENT_NOTICE = "> AI 產生，僅供參考，決定權在承辦人。"
REQUIRED_SUMMARY_SECTIONS = ["## 各方立場摘要", "## 衝突點", "## 被忽略或聲音最小的族群", "## 修正方向"]
_FLAG_LABELS = {"invalid": "無效票", "truncated": "發言超過 500 字被截斷"}


@dataclass
class PersonaOutcome:
    persona: Persona
    score0: int | None
    score_final: int | None
    delta: int | None
    citation_issue: str | None
    contradiction: bool


@dataclass
class Analysis:
    outcomes: list[PersonaOutcome]
    stats0: VoteStats
    stats_final: VoteStats
    sycophancy: bool
    flags: list[tuple[str, str]]


def _speeches_by_id(result: SimResult) -> dict[str, list[str]]:
    out = {p.id: [] for p in result.personas}
    for pid, text in result.openings.items():
        out[pid].append(text)
    for speeches in result.rounds:
        for pid, text in speeches.items():
            out[pid].append(text)
    return out


def analyze(result: SimResult) -> Analysis:
    speeches = _speeches_by_id(result)
    outcomes = []
    for p in result.personas:
        v0, vf = result.vote0.get(p.id), result.final.get(p.id)
        s0 = v0.score if v0 else None
        sf = vf.score if vf else None
        delta = sf - s0 if s0 is not None and sf is not None else None
        issue = None
        if delta:
            if vf.changed_because is None:
                issue = "改票但未說明理由"
            else:
                issue = check_citation(p.id, vf.changed_because, speeches)
        elif delta == 0 and vf.changed_because is not None:
            issue = "未改票卻填寫改票理由"
        elif delta is None and vf is not None and vf.changed_because is not None:
            cited = vf.changed_because.persuader_id
            if cited not in speeches:
                issue = "引用的角色不存在"
            elif cited == p.id:
                issue = "引用自己"
        outcomes.append(PersonaOutcome(p, s0, sf, delta, issue, is_contradiction(p, delta)))
    stats0 = vote_stats([o.score0 for o in outcomes if o.score0 is not None])
    stats_f = vote_stats([o.score_final for o in outcomes if o.score_final is not None])
    return Analysis(outcomes, stats0, stats_f, sycophancy_warning(stats0.std, stats_f.std), list(result.flags))


def write_votes_csv(analysis: Analysis, path: Path) -> None:
    with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "name", "persuadability", "score0", "score_final", "delta", "citation_issue",
                    "contradiction"])
        for o in analysis.outcomes:
            w.writerow([o.persona.id, o.persona.name, o.persona.persuadability,
                        "" if o.score0 is None else o.score0, "" if o.score_final is None else o.score_final,
                        "無法計算" if o.delta is None else o.delta, o.citation_issue or "",
                        "是" if o.contradiction else ""])


def _fmt(x: float | None) -> str:
    return "—" if x is None else f"{x:.2f}"


def _warnings(analysis: Analysis, summary_missing: list[str]) -> list[str]:
    lines = []
    if analysis.sycophancy:
        lines.append(f"分歧大幅縮小（標準差 {_fmt(analysis.stats0.std)} → {_fmt(analysis.stats_final.std)}），"
                     "可能是 AI 互相附和，不代表真實共識。")
    for o in analysis.outcomes:
        if o.citation_issue:
            lines.append(f"可疑引用：{o.persona.id}（{o.persona.name}）— {o.citation_issue}")
    for o in analysis.outcomes:
        if o.contradiction:
            lines.append(f"疑似人設崩壞或附和：{o.persona.id}（{o.persona.name}）說服門檻 "
                         f"{o.persona.persuadability}，卻改票 {o.delta:+d} 分")
    for key, flag in analysis.flags:
        lines.append(f"{_FLAG_LABELS.get(flag, flag)}：{key}")
    for heading in summary_missing:
        lines.append(f"AI 未產生「{heading.removeprefix('## ')}」段落")
    return lines


def analysis_text(analysis: Analysis) -> str:
    rows = [f"第 0 次投票：n={analysis.stats0.n}，平均 {_fmt(analysis.stats0.mean)}，標準差 {_fmt(analysis.stats0.std)}",
            f"最終投票：n={analysis.stats_final.n}，平均 {_fmt(analysis.stats_final.mean)}，"
            f"標準差 {_fmt(analysis.stats_final.std)}"]
    for o in analysis.outcomes:
        rows.append(f"{o.persona.id}：{o.score0} → {o.score_final}")
    rows += _warnings(analysis, [])
    return "\n".join(rows)


def missing_sections(md: str) -> list[str]:
    lines = {ln.strip() for ln in md.splitlines()}
    return [h for h in REQUIRED_SUMMARY_SECTIONS if h not in lines]


def summarize(client, transcript: Transcript, bill: str, result: SimResult,
              analysis: Analysis) -> tuple[str, list[str]]:
    def validate(out: str) -> str | None:
        missing = missing_sections(out)
        return f"缺少以下標題：{'、'.join(missing)}" if missing else None

    done = transcript.done("summary")
    if done is None:
        history = format_history(result.personas, result.openings, result.rounds)
        msgs = prompts.summary(bill, result.personas, history, analysis_text(analysis))
        out, _ = transcript.call_step(client, "summary", msgs, validate)
        missing = missing_sections(out)
        done = transcript.record_done("summary", output=out.strip(), flags=[f"missing:{h}" for h in missing])
    md = done["output"]
    missing = [f.removeprefix("missing:") for f in done["flags"] if f.startswith("missing:")]
    for heading in missing:
        md += f"\n\n{heading}\n（AI 未產生此段）"
    return md, missing


def render_report(*, bill_title: str, meta: dict, analysis: Analysis, summary_md: str,
                  summary_missing: list[str]) -> str:
    out = [f"# 政策多角色模擬報告：{bill_title}", ""]
    warnings = _warnings(analysis, summary_missing)
    out += ["## ⚠️ 警告", ""] + ([f"- {w}" for w in warnings] if warnings else ["無"]) + [""]
    out += ["## SOUL 確認狀態", "", meta.get("souls_review", "未知"), ""]
    out += ["## 參數", "", f"- 角色數 k：{meta.get('k')}", f"- 討論回合 R：{meta.get('R')}",
            f"- 模型：{meta.get('model')}", ""]
    s0, sf = analysis.stats0, analysis.stats_final
    out += ["## 投票統計", "", "分數：1 = 強烈反對，3 = 中立，5 = 強烈支持。", "",
            "| | 第 0 次（討論前） | 最終（討論後） |", "|---|---|---|",
            f"| 有效票數 | {s0.n} | {sf.n} |", f"| 平均 | {_fmt(s0.mean)} | {_fmt(sf.mean)} |",
            f"| 標準差 | {_fmt(s0.std)} | {_fmt(sf.std)} |"]
    out += [f"| {s} 分 | {s0.distribution[s]} | {sf.distribution[s]} |" for s in range(1, 6)]
    out += ["", "| 角色 | 說服門檻 | 第 0 次 | 最終 | 變化 | 備註 |", "|---|---|---|---|---|---|"]
    for o in analysis.outcomes:
        note = "；".join(x for x in [o.citation_issue, "疑似人設崩壞或附和" if o.contradiction else None] if x)
        delta = "無法計算" if o.delta is None else f"{o.delta:+d}"
        out.append(f"| {o.persona.id}（{o.persona.name}） | {o.persona.persuadability} | "
                   f"{'—' if o.score0 is None else o.score0} | {'—' if o.score_final is None else o.score_final} | "
                   f"{delta} | {note} |")
    body = summary_md.strip() + "\n"
    body = body.replace("## 修正方向\n", f"## 修正方向\n\n{AMENDMENT_NOTICE}\n", 1)
    out += ["", body, "## 限制聲明", "", DISCLAIMER,
            "AI 扮演的角色可能帶有刻板印象、資訊程度失真，也可能互相附和；請以真人訪談、公聽會等方式驗證。", ""]
    return "\n".join(out)
