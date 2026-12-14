import json

import pytest

from policysim.rules import (Citation, Vote, VoteParseError, check_speech, parse_vote,
                             truncate_speech)


def test_parse_plain():
    assert parse_vote('{"score": 2, "reason": "侵犯隱私"}', final=False) == Vote(2, "侵犯隱私")


def test_parse_fenced_with_prose():
    t = '好的，以下是我的投票：\n```json\n{"score": "4", "reason": "r"}\n```'
    assert parse_vote(t, final=False).score == 4


def test_prose_with_braces_before_json():
    t = '我的想法 {不是 JSON} 如下 {"score": 1, "reason": "r"}'
    assert parse_vote(t, final=False).score == 1


@pytest.mark.parametrize("s", [4.0, "4"])
def test_score_accepts_intlike(s):
    assert parse_vote(json.dumps({"score": s, "reason": "r"}), final=False).score == 4


@pytest.mark.parametrize("s", [4.5, 0, 6, True, "四", None])
def test_score_rejects(s):
    with pytest.raises(VoteParseError):
        parse_vote(json.dumps({"score": s, "reason": "r"}), final=False)


def test_reason_required():
    with pytest.raises(VoteParseError):
        parse_vote('{"score": 3, "reason": ""}', final=False)


def test_nonfinal_ignores_changed_because():
    v = parse_vote('{"score":3,"reason":"r","changed_because":{"persuader_id":"x","argument":"y"}}', final=False)
    assert v.changed_because is None


def test_final_with_citation():
    v = parse_vote('{"score":3,"reason":"r","changed_because":{"persuader_id":"cop","argument":"快篩只是初篩"}}',
                   final=True)
    assert v.changed_because == Citation("cop", "快篩只是初篩")


def test_final_requires_changed_because_key():
    with pytest.raises(VoteParseError):
        parse_vote('{"score":3,"reason":"r"}', final=True)
    assert parse_vote('{"score":3,"reason":"r","changed_because":null}', final=True).changed_because is None


def test_final_bad_citation_shape():
    with pytest.raises(VoteParseError):
        parse_vote('{"score":3,"reason":"r","changed_because":{"persuader_id":""}}', final=True)


def test_no_json():
    with pytest.raises(VoteParseError):
        parse_vote("我投 3 分", final=False)


def test_speech_limit():
    assert check_speech("字" * 500) and not check_speech("字" * 501)
    assert truncate_speech("字" * 600) == "字" * 500
