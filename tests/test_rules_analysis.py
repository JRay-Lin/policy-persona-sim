from helpers import make_persona
from policysim.rules import (Citation, bigram_overlap, check_citation, is_contradiction,
                             sycophancy_warning, vote_stats)


def test_vote_stats():
    s = vote_stats([1, 5, 3])
    assert (s.n, s.mean, round(s.std, 4), s.distribution) == (3, 3.0, 1.633, {1: 1, 2: 0, 3: 1, 4: 0, 5: 1})
    empty = vote_stats([])
    assert empty.mean is None and empty.std is None and empty.n == 0


def test_bigram_overlap_ignores_punctuation():
    assert bigram_overlap("快篩，陽性", "快篩陽性") == 1.0
    assert bigram_overlap("快", "快篩") == 0.0


def test_citation_ok_and_failures():
    sp = {"cop": ["唾液快篩只是初步篩檢，陽性還要送驗確認"], "me": ["…"]}
    assert check_citation("me", Citation("cop", "快篩只是初步篩檢，還要送驗"), sp) is None
    assert check_citation("me", Citation("ghost", "x"), sp) == "引用的角色不存在"
    assert check_citation("me", Citation("me", "x"), sp) == "引用自己"
    assert check_citation("me", Citation("cop", "政府應該發放補助金"), sp) == "論點與該角色發言不符"


def test_contradiction():
    stubborn = make_persona(persuadability=4)
    assert is_contradiction(stubborn, -3) and not is_contradiction(stubborn, 2)
    assert not is_contradiction(make_persona(persuadability=3), 4)
    assert not is_contradiction(stubborn, None)


def test_sycophancy():
    assert sycophancy_warning(1.6, 0.7) and not sycophancy_warning(1.6, 0.9)
    assert not sycophancy_warning(0.0, 0.0) and not sycophancy_warning(None, 1.0)
