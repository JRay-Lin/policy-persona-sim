"""Regression tests for findings from the final whole-branch review."""
import json
import os

import pytest

from fakes import FakeClient
from helpers import make_persona
from policysim import cli
from policysim.cli import main
from policysim.llm import LLMError
from policysim.persona import dedupe_ids
from policysim.report import analyze
from policysim.rules import Citation, Vote, VoteParseError, parse_vote
from policysim.simulation import SimResult, generate_personas
from policysim.transcript import Transcript
from sim_responder import make_responder, persona_json

BILL = "data/bill_police_art8.pdf"


def test_meta_write_is_atomic(tmp_path, monkeypatch):
    cli._save_meta(tmp_path, {"stage": "reviewed"})

    def boom(src, dst):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli.os, "replace", boom)
    with pytest.raises(KeyboardInterrupt):
        cli._save_meta(tmp_path, {"stage": "done", "x": "y" * 10000})
    assert json.loads((tmp_path / "meta.json").read_text(encoding="utf-8")) == {"stage": "reviewed"}


def test_transcript_tail_cut_inside_multibyte_char(tmp_path):
    p = tmp_path / "t.jsonl"; t = Transcript(p); t.model = "m"
    t.record_attempt("k", 0, messages=[], output="毒駕")
    with p.open("ab") as f:
        f.write('{"type": "attempt", "output": "毒'.encode()[:-1])
    t2 = Transcript(p)
    assert t2.attempt("k", 0)["output"] == "毒駕"


def test_transcript_keeps_u2028_inside_output(tmp_path):
    p = tmp_path / "t.jsonl"; t = Transcript(p); t.model = "m"
    t.record_attempt("k", 0, messages=[], output="甲 乙")
    assert Transcript(p).attempt("k", 0)["output"] == "甲 乙"


def test_transcript_complete_last_record_without_newline(tmp_path):
    p = tmp_path / "t.jsonl"; t = Transcript(p); t.model = "m"
    t.record_attempt("a", 0, messages=[], output="x")
    p.write_bytes(p.read_bytes().rstrip(b"\n"))
    t2 = Transcript(p); t2.model = "m"
    t2.record_attempt("b", 0, messages=[], output="y")
    t3 = Transcript(p)
    assert t3.attempt("a", 0)["output"] == "x" and t3.attempt("b", 0)["output"] == "y"


def test_failed_souls_import_leaves_no_resumable_run(tmp_path):
    bad = tmp_path / "bad"; bad.mkdir()
    (bad / "x.md").write_text("not a soul", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["run", BILL, "--souls", str(bad), "--out", str(out)], client=FakeClient(make_responder())) == 2
    assert not list(out.glob("*/meta.json"))


def test_resume_refuses_changed_bill(tmp_path):
    def failing(messages):
        if "【任務：最終投票】" in messages[-1]["content"]:
            raise LLMError("quota")
        return make_responder()(messages)

    main(["run", BILL, "-k", "3", "-R", "1", "--yes", "--out", str(tmp_path)], client=FakeClient(failing))
    run = next(d for d in tmp_path.iterdir() if d.is_dir())
    (run / "bill.txt").write_text("被改過的法案", encoding="utf-8")
    assert main(["resume", str(run)], client=FakeClient(make_responder())) == 2


def test_dedupe_avoids_existing_suffix():
    ps = [make_persona(id="persona"), make_persona(id="persona"), make_persona(id="persona-2")]
    ids = [p.id for p in dedupe_ids(ps)]
    assert len(set(ids)) == 3 and ids[0] == "persona"


def test_extra_malformed_persona_beyond_k_is_ignored(tmp_path):
    good = json.loads(persona_json(["a"]))
    fake = FakeClient(lambda m: json.dumps(good + [{}]))
    ps = generate_personas(fake, Transcript(tmp_path / "t.jsonl"), "法案", k=1)
    assert [p.id for p in ps] == ["a"] and len(fake.calls) == 1


def test_superscript_digit_score_is_parse_error():
    with pytest.raises(VoteParseError):
        parse_vote('{"score": "²", "reason": "r"}', final=False)


def test_citation_checked_even_when_vote0_invalid():
    me = make_persona(id="me"); other = make_persona(id="other")
    r = SimResult(personas=[me, other], vote0={"me": None, "other": Vote(3, "r")},
                  openings={"me": "x", "other": "y"}, rounds=[],
                  final={"me": Vote(4, "r", Citation("me", "x")), "other": Vote(3, "r")})
    o = next(o for o in analyze(r).outcomes if o.persona.id == "me")
    assert o.citation_issue == "引用自己"
