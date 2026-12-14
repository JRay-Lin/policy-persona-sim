import pytest

from policysim.config import load_settings


def test_settings_defaults():
    s = load_settings({"OPENAI_BASE_URL": "http://x/v1", "MODEL": "m"})
    assert (s.api_key, s.call_delay, s.concurrency, s.max_backoff_retries) == ("not-needed", 3.0, 1, 5)


def test_settings_missing_model():
    with pytest.raises(ValueError, match="MODEL"):
        load_settings({"OPENAI_BASE_URL": "http://x/v1"})


def test_dotenv_overrides_shell_env(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("OPENAI_BASE_URL=http://localhost:1234/v1\nMODEL=local\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("MODEL", "gpt")
    s = load_settings()
    assert (s.base_url, s.model) == ("http://localhost:1234/v1", "local")
