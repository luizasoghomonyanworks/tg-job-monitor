import logging
from pathlib import Path

import pytest

from tg_job_monitor import __main__ as cli
from tg_job_monitor.collector import CollectResult

SECRETS = (
    "TELEGRAM_API_ID",
    "TELEGRAM_API_HASH",
    "ANTHROPIC_API_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_NOTIFY_CHAT_ID",
)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """An empty working directory and no secrets, whatever the developer's machine has."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("tg_job_monitor.config.dotenv_values", lambda path: {})
    for name in SECRETS:
        monkeypatch.delenv(name, raising=False)


def test_offline_demo_end_to_end(capsys):
    for _ in range(2):  # the demo starts from an empty database every time
        assert cli.main(["demo", "--fake-llm", "--dry-run"]) == 0
        out = capsys.readouterr().out
        assert "Collect: 11 new posts" in out
        assert "Score: 11 scored, 0 errors (model: fake)" in out
        assert out.count("--- notification ---") == 3
        assert "Notify: 3 printed, not sent" in out
        assert "demo_report.md" in out
    report = Path("demo_output/demo_report.md").read_text()
    assert "Collected: **11** · Scored: **11**" in report


def test_demo_without_a_key_explains_the_problem(capsys):
    assert cli.main(["demo", "--dry-run"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_missing_config_is_a_clear_error(capsys):
    assert cli.main(["report"]) == 2
    assert "config.example.yaml" in capsys.readouterr().err


def test_run_without_keys_still_collects_and_reports(monkeypatch, capsys):
    async def fake_collect(store, config):
        return CollectResult(added=0, skipped_channels=["gone"])

    monkeypatch.setattr(cli, "_collect_from_telegram", fake_collect)
    Path("config.yaml").write_text("channels: [jobs]")
    assert cli.main(["run"]) == 0
    out = capsys.readouterr().out
    assert "channels skipped: 1" in out
    assert "Score: skipped" in out
    assert "Notify: skipped" in out
    assert Path("report.md").exists()


def test_score_command_requires_a_key(capsys):
    Path("config.yaml").write_text("channels: [jobs]")
    assert cli.main(["score"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_httpx_request_logging_is_off():
    """httpx logs full URLs at INFO, and a Bot API URL contains the token."""
    cli.main(["demo", "--fake-llm", "--dry-run"])
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)


def test_chat_id_works_before_config_yaml_exists(monkeypatch, capsys):
    seen = []

    class FakeBotApi:
        def __init__(self, token):
            seen.append(token)

        def recent_chats(self):
            return {5: "Ann (private)"}

    monkeypatch.setattr(cli, "BotApi", FakeBotApi)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    assert not Path("config.yaml").exists()
    assert cli.main(["chat-id"]) == 0
    assert seen == ["test-token"]
    assert "5  Ann (private)" in capsys.readouterr().out


def test_chat_id_without_a_token_explains_the_problem(capsys):
    assert cli.main(["chat-id"]) == 2
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err
