import pytest

from helpers import make_persona
from policysim.persona import (REVIEW_CHECKLIST, Persona, dedupe_ids, load_souls, slugify_id,
                               souls_digest, write_souls)


def test_roundtrip(tmp_path):
    p = Persona(id="rx-patient", name="依處方服用安眠藥的上班族", background="35 歲…", interests="…",
                values="…", red_lines="…", persuadability=3, knowledge="只看過新聞", speaking_style="直接",
                notes="補充")
    write_souls([p], tmp_path)
    assert load_souls(tmp_path) == [p]


def test_bad_persuadability():
    md = make_persona(id="a").to_markdown().replace("persuadability: 3", "persuadability: 9")
    with pytest.raises(ValueError):
        Persona.from_markdown(md)


def test_missing_field():
    md = make_persona(id="a").to_markdown().replace("red_lines: 紅線\n", "")
    with pytest.raises(ValueError, match="red_lines"):
        Persona.from_markdown(md)


def test_slugify_and_dedupe():
    assert slugify_id("Taxi Driver!") == "taxi-driver"
    assert slugify_id("計程車司機") == "persona"
    ps = [make_persona(id="x", name=str(i)) for i in range(3)]
    assert [p.id for p in dedupe_ids(ps)] == ["x", "x-2", "x-3"]


def test_load_empty_dir(tmp_path):
    with pytest.raises(ValueError):
        load_souls(tmp_path)


def test_load_duplicate_ids(tmp_path):
    p = make_persona(id="a")
    (tmp_path / "a.md").write_text(p.to_markdown(), encoding="utf-8")
    (tmp_path / "b.md").write_text(p.to_markdown(), encoding="utf-8")
    with pytest.raises(ValueError, match="a"):
        load_souls(tmp_path)


def test_load_rejects_non_slug_id(tmp_path):
    (tmp_path / "x.md").write_text(make_persona(id="Bad Id").to_markdown(), encoding="utf-8")
    with pytest.raises(ValueError):
        load_souls(tmp_path)


def test_digest_changes_on_edit(tmp_path):
    write_souls([make_persona(id="a")], tmp_path)
    d1 = souls_digest(tmp_path)
    (tmp_path / "a.md").write_text(make_persona(id="a", name="改過").to_markdown(), encoding="utf-8")
    assert souls_digest(tmp_path) != d1


def test_checklist_mentions_key_checks():
    for word in ["刻板印象", "資訊程度", "依處方服藥者", "說服門檻"]:
        assert word in REVIEW_CHECKLIST
