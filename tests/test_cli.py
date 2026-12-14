import json

import pytest

from fakes import FakeClient
from policysim import prompts
from policysim.cli import main
from policysim.llm import LLMError
from sim_responder import make_responder

BILL = "data/bill_police_art8.pdf"


def _run_dir(out):
    dirs = [d for d in out.iterdir() if d.is_dir()]
    assert len(dirs) == 1
    return dirs[0]


def _meta(run):
    return json.loads((run / "meta.json").read_text(encoding="utf-8"))


def test_full_run_yes(tmp_path):
    fake = FakeClient(make_responder())
    assert main(["run", BILL, "-k", "3", "-R", "1", "--yes", "--out", str(tmp_path)], client=fake) == 0
    run = _run_dir(tmp_path)
    for f in ["meta.json", "transcript.jsonl", "votes.csv", "report.md", "bill.txt"]:
        assert (run / f).exists()
    assert len(list((run / "souls").glob("*.md"))) == 3
    assert len(fake.calls) == (1 + 3) * 3 + 2
    meta = _meta(run)
    assert meta["stage"] == "done" and meta["souls_review"] == "已跳過（--yes）" and meta["k_actual"] == 3
    report = (run / "report.md").read_text(encoding="utf-8")
    assert "警察職權行使法第八條條文修正草案" in report


def test_review_pause_uses_edited_souls(tmp_path):
    def edit(_prompt):
        run = _run_dir(tmp_path)
        f = run / "souls" / "a.md"
        f.write_text(f.read_text(encoding="utf-8").replace("name: 角色a", "name: 依處方服藥的上班族"), encoding="utf-8")
        return ""

    assert main(["run", BILL, "-k", "3", "-R", "1", "--out", str(tmp_path)],
                client=FakeClient(make_responder()), input_fn=edit) == 0
    run = _run_dir(tmp_path)
    assert "依處方服藥的上班族" in (run / "report.md").read_text(encoding="utf-8")
    assert _meta(run)["souls_review"] == "人工確認"


def test_edited_roster_updates_k_actual(tmp_path):
    def delete_one(_prompt):
        (_run_dir(tmp_path) / "souls" / "c.md").unlink()
        return ""

    assert main(["run", BILL, "-k", "3", "-R", "1", "--out", str(tmp_path)],
                client=FakeClient(make_responder()), input_fn=delete_one) == 0
    run = _run_dir(tmp_path)
    assert _meta(run)["k_actual"] == 2
    assert len((run / "votes.csv").read_text(encoding="utf-8-sig").strip().splitlines()) == 3


@pytest.mark.parametrize("args", [["-k", "13"], ["-k", "0"], ["-R", "6"], ["-R", "0"]])
def test_range_errors(tmp_path, args):
    assert main(["run", BILL, *args, "--yes", "--out", str(tmp_path)], client=FakeClient(make_responder())) == 2


def test_missing_bill(tmp_path):
    assert main(["run", "nope.pdf", "--yes", "--out", str(tmp_path)], client=FakeClient(make_responder())) == 2


def test_llm_error_then_resume(tmp_path):
    def failing(messages):
        if prompts.TAG_FINAL in messages[-1]["content"]:
            raise LLMError("quota")
        return make_responder()(messages)

    assert main(["run", BILL, "-k", "3", "-R", "1", "--yes", "--out", str(tmp_path)],
                client=FakeClient(failing)) == 3
    run = _run_dir(tmp_path)
    fake = FakeClient(make_responder())
    assert main(["resume", str(run)], client=fake) == 0
    assert (run / "report.md").exists() and len(fake.calls) == 3 + 1


def test_generation_failure_then_resume_regenerates(tmp_path):
    assert main(["run", BILL, "-k", "3", "-R", "1", "--yes", "--out", str(tmp_path)],
                client=FakeClient(lambda m: "not json")) == 3
    run = _run_dir(tmp_path)
    assert _meta(run)["stage"] == "new"
    assert main(["resume", str(run), "--yes"], client=FakeClient(make_responder())) == 0


def test_resume_at_generated_stage_pauses_for_review(tmp_path):
    def interrupt(_prompt):
        raise KeyboardInterrupt

    assert main(["run", BILL, "-k", "3", "-R", "1", "--out", str(tmp_path)],
                client=FakeClient(make_responder()), input_fn=interrupt) == 130
    run = _run_dir(tmp_path)
    assert _meta(run)["stage"] == "generated"
    seen = []
    fake = FakeClient(make_responder())

    def confirm(_prompt):
        seen.append(len(fake.calls))
        return ""

    assert main(["resume", str(run)], client=fake, input_fn=confirm) == 0
    assert seen == [0]


def test_resume_refuses_edited_souls_and_changed_model(tmp_path):
    def failing(messages):
        if prompts.TAG_FINAL in messages[-1]["content"]:
            raise LLMError("quota")
        return make_responder()(messages)

    main(["run", BILL, "-k", "3", "-R", "1", "--yes", "--out", str(tmp_path)], client=FakeClient(failing))
    run = _run_dir(tmp_path)
    soul = run / "souls" / "a.md"
    original = soul.read_text(encoding="utf-8")
    soul.write_text(original + "\n改過", encoding="utf-8")
    assert main(["resume", str(run)], client=FakeClient(make_responder())) == 2
    soul.write_text(original, encoding="utf-8")
    assert main(["resume", str(run)], client=FakeClient(make_responder()), model="other-model") == 2
    assert main(["resume", str(run)], client=FakeClient(make_responder())) == 0


def test_run_with_existing_souls(tmp_path):
    main(["run", BILL, "-k", "3", "-R", "1", "--yes", "--out", str(tmp_path / "a")], client=FakeClient(make_responder()))
    souls = _run_dir(tmp_path / "a") / "souls"
    fake = FakeClient(make_responder())
    assert main(["run", BILL, "-R", "1", "--souls", str(souls), "--out", str(tmp_path / "b")], client=fake) == 0
    assert len(fake.calls) == (1 + 3) * 3 + 1
    assert _meta(_run_dir(tmp_path / "b"))["souls_review"] == "使用既有 SOUL（--souls）"
