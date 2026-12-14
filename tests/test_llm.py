import httpx2 as httpx
import openai
import pytest

from policysim.config import Settings
from policysim.llm import LLMError, OpenAIClient


def _settings(**kw):
    base = dict(base_url="http://x/v1", api_key="k", model="m", call_delay=0.0, concurrency=1,
                max_backoff_retries=2)
    base.update(kw)
    return Settings(**base)


class _Msg:
    def __init__(self, content): self.content = content


class _Choice:
    def __init__(self, content): self.message = _Msg(content)


class _Resp:
    def __init__(self, content): self.choices = [_Choice(content)]


def _rate_limit():
    resp = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    return openai.RateLimitError("slow down", response=resp, body=None)


def test_sdk_retries_disabled():
    assert OpenAIClient(_settings())._client.max_retries == 0


def test_openai_client_retries_then_succeeds(monkeypatch):
    c = OpenAIClient(_settings())
    calls = []

    def create(**kw):
        calls.append(kw)
        if len(calls) == 1:
            raise _rate_limit()
        return _Resp("ok")

    monkeypatch.setattr(c._client.chat.completions, "create", create)
    assert c.complete([{"role": "user", "content": "q"}]) == "ok"
    assert len(calls) == 2 and calls[0]["model"] == "m"


def test_openai_client_gives_up(monkeypatch):
    c = OpenAIClient(_settings(max_backoff_retries=1))

    def create(**kw):
        raise _rate_limit()

    monkeypatch.setattr(c._client.chat.completions, "create", create)
    with pytest.raises(LLMError):
        c.complete([{"role": "user", "content": "q"}])


def test_empty_content_is_retried(monkeypatch):
    c = OpenAIClient(_settings())
    outs = iter([_Resp(""), _Resp("ok")])
    monkeypatch.setattr(c._client.chat.completions, "create", lambda **kw: next(outs))
    assert c.complete([{"role": "user", "content": "q"}]) == "ok"
