from pathlib import Path

import pytest

from tg_job_monitor.config import DEFAULT_JUNK, ConfigError, load_config

LEGACY = """
telegram: {api_id: 111, api_hash: yaml-hash, session_name: job_monitor}
channels: [a, b]
backfill_days: 7
keywords: {include: [react], exclude: [team lead]}
claude: {enabled: true, api_key: yaml-key, model: old-model, min_score: 6, profile: me}
output: {db_path: jobs.db, report_path: report.md}
"""


@pytest.fixture
def write(tmp_path):
    def write(text: str) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(text)
        return path

    return write


def test_defaults_of_optional_keys(write):
    config = load_config(write("channels: [a]"), env={})
    assert config.model == "claude-haiku-5-5"
    assert config.junk == DEFAULT_JUNK
    assert (config.notify_min_score, config.max_per_run, config.max_chars) == (8, 50, 4000)
    assert config.note_language == "English"
    assert config.notify_enabled


def test_legacy_config_works_and_warns_once_without_showing_secrets(write, caplog):
    config = load_config(write(LEGACY), env={})
    assert config.telegram_credentials() == (111, "yaml-hash")
    assert config.anthropic_api_key == "yaml-key"
    assert config.model == "old-model"  # never replaced silently
    assert len(caplog.records) == 1
    assert "TELEGRAM_API_HASH" in caplog.text
    assert "yaml-hash" not in caplog.text and "yaml-key" not in caplog.text


def test_env_wins_over_yaml_without_a_warning(write, caplog):
    env = {"TELEGRAM_API_ID": "222", "TELEGRAM_API_HASH": "h", "ANTHROPIC_API_KEY": "k"}
    config = load_config(write(LEGACY), env=env)
    assert config.telegram_credentials() == (222, "h")
    assert config.anthropic_api_key == "k"
    assert not caplog.records


def test_dotenv_next_to_config_is_read_and_real_env_wins(write, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=from-file\nANTHROPIC_API_KEY=from-file\n")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "from-env")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")  # empty means "not set"
    config = load_config(write("channels: [a]"))
    assert config.bot_token == "from-env"
    assert config.anthropic_api_key == "from-file"


def test_paths_are_relative_to_the_config_file(write, tmp_path):
    config = load_config(write(LEGACY), env={})
    assert config.db_path == tmp_path / "jobs.db"
    assert config.session_path == tmp_path / "job_monitor"


def test_secrets_are_not_in_repr(write):
    assert "yaml-key" not in repr(load_config(write(LEGACY), env={}))


@pytest.mark.parametrize(
    "text",
    ["", "- just\n- a list", "channels: one", "backfill_days: soon", "claude: text", "a: [1"],
)
def test_broken_config_gives_a_config_error(write, text):
    with pytest.raises(ConfigError):
        load_config(write(text), env={})


def test_missing_file_and_missing_or_invalid_credentials(write, tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml", env={})
    with pytest.raises(ConfigError, match="not set"):
        load_config(write("channels: [a]"), env={}).telegram_credentials()
    env = {"TELEGRAM_API_ID": "abc", "TELEGRAM_API_HASH": "h"}
    with pytest.raises(ConfigError, match="number"):
        load_config(write("channels: [a]"), env=env).telegram_credentials()
