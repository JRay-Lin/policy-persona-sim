import pytest

from policysim.bill import load_bill


def test_load_bill_pdf_contains_core_clause():
    text = load_bill("data/bill_police_art8.pdf")
    assert "毒品唾液快篩" in text and "第八條" in text
    assert "議案關係文書" not in text.splitlines()[0]


def test_load_bill_txt(tmp_path):
    p = tmp_path / "b.txt"
    p.write_text("草案內容", encoding="utf-8")
    assert load_bill(p) == "草案內容"


def test_load_bill_rejects_unknown_ext(tmp_path):
    p = tmp_path / "b.docx"
    p.write_bytes(b"x")
    with pytest.raises(ValueError):
        load_bill(p)


def test_load_bill_missing():
    with pytest.raises(FileNotFoundError):
        load_bill("nope.pdf")
