import pytest

from fakes import FakeClient
from helpers import make_persona
from policysim.report import (REQUIRED_SUMMARY_SECTIONS, analyze, missing_sections, render_report,
                              summarize, write_votes_csv)
from policysim.rules import Citation, Vote
from policysim.simulation import SimResult
from policysim.transcript import Transcript

RX_SPEECH = "我每天吃安眠藥，快篩如果偽陽性，我會被當成毒駕，這對病人不公平"
SUMMARY = "## 各方立場摘要\n甲\n## 衝突點\n乙\n## 被忽略或聲音最小的族群\n丙\n## 修正方向\n丁"


def _result():
    cop = make_persona(id="cop", name="警察", persuadability=4)
    rx = make_persona(id="rx", name="服藥者", persuadability=2)
    drv = make_persona(id="drv", name="司機", persuadability=3)
    return SimResult(
        personas=[cop, rx, drv],
        vote0={"cop": Vote(1, "a"), "rx": Vote(2, "b"), "drv": None},
        openings={"cop": "警察開場", "rx": RX_SPEECH, "drv": "司機開場"},
        rounds=[{"cop": "c1", "rx": "r1", "drv": "d1"}],
        final={"cop": Vote(4, "x", Citation("rx", "快篩偽陽性會被當成毒駕")), "rx": Vote(2, "y"),
               "drv": Vote(3, "z")},
        flags=[("vote0:drv", "invalid")],
    )


def _outcome(a, pid):
    return next(o for o in a.outcomes if o.persona.id == pid)


def test_analyze_flags():
    a = analyze(_result())
    cop = _outcome(a, "cop")
    assert cop.delta == 3 and cop.citation_issue is None and cop.contradiction
    assert _outcome(a, "drv").delta is None
    assert a.stats0.n == 2 and a.stats_final.n == 3


def test_changed_without_reason_and_reason_without_change():
    r = _result()
    r.final["cop"] = Vote(4, "x", None)
    r.final["rx"] = Vote(2, "y", Citation("cop", "警察開場"))
    a = analyze(r)
    assert _outcome(a, "cop").citation_issue == "改票但未說明理由"
    assert _outcome(a, "rx").citation_issue == "未改票卻填寫改票理由"


def test_bad_citation_detected():
    r = _result()
    r.final["cop"] = Vote(4, "x", Citation("rx", "政府應該發放補助金"))
    assert _outcome(analyze(r), "cop").citation_issue == "論點與該角色發言不符"


def test_votes_csv(tmp_path):
    write_votes_csv(analyze(_result()), tmp_path / "v.csv")
    raw = (tmp_path / "v.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    assert text.splitlines()[0] == "id,name,persuadability,score0,score_final,delta,citation_issue,contradiction"
    assert "無法計算" in text


def _render(summary_md=SUMMARY, missing=()):
    return render_report(bill_title="警察職權行使法第八條", meta={"k": 3, "R": 1, "model": "m",
                         "souls_review": "已跳過（--yes）"}, analysis=analyze(_result()),
                         summary_md=summary_md, summary_missing=list(missing))


def test_render_report_sections():
    md = _render()
    for h in ["## ⚠️ 警告", "## SOUL 確認狀態", "## 參數", "## 投票統計", "## 修正方向", "## 限制聲明"]:
        assert h in md
    assert md.index("## ⚠️ 警告") < md.index("## 投票統計") < md.index("## 修正方向") < md.index("## 限制聲明")
    assert "AI 產生，僅供參考，決定權在承辦人。" in md and "已跳過（--yes）" in md
    assert "不代表真實民意" in md
    assert "無效票" in md and "疑似人設崩壞或附和" in md


def test_render_distribution_in_stats():
    md = _render()
    assert "| 1 分 |" in md or "1 分" in md


def test_missing_sections():
    assert missing_sections(SUMMARY) == []
    assert missing_sections("## 各方立場摘要\nx") == REQUIRED_SUMMARY_SECTIONS[1:]


def test_summary_missing_section_is_filled(tmp_path):
    t = Transcript(tmp_path / "t.jsonl"); t.model = "m"
    bad = SUMMARY.replace("## 修正方向\n丁", "")
    fake = FakeClient(lambda m: bad)
    r = _result()
    md, missing = summarize(fake, t, "法案", r, analyze(r))
    assert len(fake.calls) == 3 and missing == ["## 修正方向"]
    assert "## 修正方向\n（AI 未產生此段）" in md
    report = _render(md, missing)
    assert "AI 未產生「修正方向」段落" in report or "## 修正方向" in report.split("## 投票統計")[0]
    assert "AI 產生，僅供參考，決定權在承辦人。" in report
