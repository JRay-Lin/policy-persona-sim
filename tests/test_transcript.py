from fakes import FakeClient
from policysim.transcript import Transcript


def test_transcript_persists_and_reloads(tmp_path):
    t = Transcript(tmp_path / "t.jsonl"); t.model = "m"
    t.record_attempt("vote0:a", 0, messages=[{"role": "user", "content": "q"}], output="o")
    t.record_done("vote0:a", output="o", flags=[])
    t2 = Transcript(tmp_path / "t.jsonl")
    assert t2.attempt("vote0:a", 0)["output"] == "o"
    assert t2.done("vote0:a")["output"] == "o" and t2.done("x") is None


def test_transcript_drops_partial_last_line(tmp_path):
    p = tmp_path / "t.jsonl"; t = Transcript(p); t.model = "m"
    t.record_attempt("k", 0, messages=[], output="毒駕")
    with p.open("a", encoding="utf-8") as f:
        f.write('{"type": "att')
    t2 = Transcript(p)
    assert t2.attempt("k", 0)["output"] == "毒駕"
    assert p.read_text(encoding="utf-8").count("\n") == 1


def _validate(out):
    return None if out == "good" else "格式錯誤"


def test_call_step_retries_until_valid(tmp_path):
    t = Transcript(tmp_path / "t.jsonl"); t.model = "m"
    outs = iter(["bad", "good"])
    fake = FakeClient(lambda m: next(outs))
    out, n = t.call_step(fake, "k", [{"role": "user", "content": "q"}], _validate)
    assert (out, n) == ("good", 2)
    second = fake.calls[1]
    assert second[-2] == {"role": "assistant", "content": "bad"} and "格式錯誤" in second[-1]["content"]


def test_call_step_gives_up_after_three_attempts(tmp_path):
    t = Transcript(tmp_path / "t.jsonl"); t.model = "m"
    fake = FakeClient(lambda m: "bad")
    out, n = t.call_step(fake, "k", [{"role": "user", "content": "q"}], _validate)
    assert (out, n) == ("bad", 3) and len(fake.calls) == 3


def test_call_step_replays_recorded_attempts(tmp_path):
    t = Transcript(tmp_path / "t.jsonl"); t.model = "m"
    t.record_attempt("k", 0, messages=[{"role": "user", "content": "q"}], output="bad")
    fake = FakeClient(lambda m: "good")
    out, n = t.call_step(fake, "k", [{"role": "user", "content": "q"}], _validate)
    assert (out, n) == ("good", 2) and len(fake.calls) == 1
    assert "格式錯誤" in fake.calls[0][-1]["content"]


def test_call_step_done_makes_no_call(tmp_path):
    t = Transcript(tmp_path / "t.jsonl"); t.model = "m"
    t.record_done("k", output="cached", flags=[])
    fake = FakeClient(lambda m: "x")
    assert t.call_step(fake, "k", [], _validate)[0] == "cached" and fake.calls == []
