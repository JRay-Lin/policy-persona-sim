import pytest

from policysim.config import load_settings


def test_settings_defaults():
    s = load_settings({"OPENAI_BASE_URL": "http://x/v1", "MODEL": "m"})
    assert (s.api_key, s.call_delay, s.concurrency, s.max_backoff_retries) == ("not-needed", 3.0, 1, 5)


def test_settings_missing_model():
    with pytest.raises(ValueError, match="MODEL"):
        load_settings({"OPENAI_BASE_URL": "http://x/v1"})
