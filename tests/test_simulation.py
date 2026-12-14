import json

import pytest

from fakes import FakeClient
from policysim import prompts
from policysim.llm import LLMError
from policysim.simulation import generate_personas, run_simulation
from policysim.transcript import Transcript
from sim_responder import make_responder, persona_json

BILL = "第八條 警察得要求駕駛人接受酒精濃度測試或毒品唾液快篩試劑之檢定。"


def _t(tmp_path):
    t = Transcript(tmp_path / "t.jsonl")
    t.model = "fake"
    return t


def test_call_count_matches_formula(tmp_path):
    fake = FakeClient(make_responder()); t = _t(tmp_path)
    ps = generate_personas(fake, t, BILL, k=3)
    res = run_simulation(fake, t, BILL, ps, R=2)
    assert len(fake.calls) == 1 + (2 + 3) * 3
    assert res.openings["a"] == "OPEN-a" and res.rounds[1]["c"] == "R2-c"
    assert res.vote0["b"].score == 2 and res.final["a"].score == 3


def test_simultaneous_round_does_not_see_same_round(tmp_path):
    fake = FakeClient(make_responder()); t = _t(tmp_path)
    ps = generate_personas(fake, t, BILL, k=3)
    run_simulation(fake, t, BILL, ps, R=2)
    round2 = [c for c in fake.calls if "第 2 回合討論" in c[-1]["content"]]
    assert len(round2) == 3
    for c in round2:
        assert "R2-" not in c[-1]["content"] and "R1-a" in c[-1]["content"]


def test_other_votes_never_shown(tmp_path):
    fake = FakeClient(make_responder()); t = _t(tmp_path)
    ps = generate_personas(fake, t, BILL, k=3)
    run_simulation(fake, t, BILL, ps, R=1)
    from sim_responder import persona_id
    for c in fake.calls:
        me = persona_id(c)
        if me is None:
            continue
        for other in "abc":
            if other != me:
                assert f"VOTE0-REASON-{other}" not in json.dumps(c, ensure_ascii=False)


def test_overlong_speech_retried_then_truncated(tmp_path):
    fake = FakeClient(make_responder(overrides={(prompts.TAG_OPENING, "a"): lambda m: "字" * 600}))
    t = _t(tmp_path)
    ps = generate_personas(fake, t, BILL, k=3)
    res = run_simulation(fake, t, BILL, ps, R=1)
    assert len([c for c in fake.calls if prompts.TAG_OPENING in c[1]["content"] and "id: a\n" in c[0]["content"]]) == 3
    assert res.openings["a"] == "字" * 500
    assert ("open:a", "truncated") in res.flags


def test_retry_attempts_all_recorded(tmp_path):
    fake = FakeClient(make_responder(overrides={(prompts.TAG_OPENING, "a"): lambda m: "字" * 600}))
    t = _t(tmp_path)
    run_simulation(fake, t, BILL, generate_personas(fake, t, BILL, k=3), R=1)
    rows = [json.loads(l) for l in (tmp_path / "t.jsonl").read_text(encoding="utf-8").splitlines()]
    att = [r["n"] for r in rows if r["type"] == "attempt" and r["key"] == "open:a"]
    done = [r for r in rows if r["type"] == "done" and r["key"] == "open:a"]
    assert att == [0, 1, 2] and done[0]["flags"] == ["truncated"]


def test_invalid_vote_after_retries(tmp_path):
    fake = FakeClient(make_responder(overrides={(prompts.TAG_VOTE0, "b"): lambda m: "no json"}))
    t = _t(tmp_path)
    res = run_simulation(fake, t, BILL, generate_personas(fake, t, BILL, k=3), R=1)
    assert res.vote0["b"] is None and ("vote0:b", "invalid") in res.flags
    assert len([c for c in fake.calls if prompts.TAG_VOTE0 in c[1]["content"] and "id: b\n" in c[0]["content"]]) == 3


def test_resume_skips_recorded_calls(tmp_path):
    state = {"n": 0}

    def failing(messages):
        if "第 2 回合討論" in messages[-1]["content"]:
            state["n"] += 1
            if state["n"] == 2:
                raise LLMError("quota")
        return make_responder()(messages)

    t = _t(tmp_path)
    fake1 = FakeClient(failing)
    ps = generate_personas(fake1, t, BILL, k=3)
    with pytest.raises(LLMError):
        run_simulation(fake1, t, BILL, ps, R=2)
    fake2 = FakeClient(make_responder())
    t2 = Transcript(tmp_path / "t.jsonl"); t2.model = "fake"
    res = run_simulation(fake2, t2, BILL, ps, R=2)
    # 只補打第 1 次失敗時沒完成的第 2 回合（b），加上 3 個最終投票；已完成的步驟不重打
    from sim_responder import persona_id
    redone = sorted((c[1]["content"].splitlines()[0], persona_id(c)) for c in fake2.calls)
    expected = [(prompts.TAG_ROUND.format(r=2), "b")] + [(prompts.TAG_FINAL, x) for x in "abc"]
    assert redone == sorted(expected)
    assert res.rounds[1]["a"] == "R2-a" and res.openings["c"] == "OPEN-c"


def test_generate_personas_wrong_count_and_dupes(tmp_path):
    fake = FakeClient(lambda m: persona_json(["driver", "driver", "Cop Officer", "x", "y"]))
    ps = generate_personas(fake, _t(tmp_path), BILL, k=4)
    assert [p.id for p in ps] == ["driver", "driver-2", "cop-officer", "x"]
    fake2 = FakeClient(lambda m: persona_json(["a", "b"]))
    with pytest.raises(ValueError):
        generate_personas(fake2, Transcript(tmp_path / "t2.jsonl"), BILL, k=4)


def test_every_prompt_requires_traditional_chinese(tmp_path):
    fake = FakeClient(make_responder()); t = _t(tmp_path)
    run_simulation(fake, t, BILL, generate_personas(fake, t, BILL, k=3), R=1)
    for c in fake.calls:
        assert "繁體中文" in c[0]["content"]
