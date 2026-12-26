"""Unit tests for app/config.py and app/logger.py (Task 0.2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import get_profile, load_config
from app.logger import REDACTED_TOKEN, redact_secrets, setup_logger


def test_default_profile_is_legacy_server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ISTIRAHA_PROFILE", raising=False)
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    cfg = load_config(base_dir=tmp_path)
    assert cfg.profile.name == "legacy_server"
    assert cfg.profile.threads == 1
    assert cfg.profile.ffprobe_threads == 1
    assert cfg.profile.circuit_breaker_threshold == 3


def test_load_profiles_and_reject_unknown() -> None:
    assert get_profile("balanced").threads == 2
    assert get_profile("fast").threads == 4
    with pytest.raises(ValueError, match="Unknown performance profile"):
        get_profile("turbo_invalid")


def test_load_config_reads_env_and_json_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("TMDB_API_KEY=super_secret_tmdb_9876\n", encoding="utf-8")
    cfg_file = tmp_path / "settings.json"
    cfg_file.write_text(
        json.dumps({"profile": "balanced", "match_confidence_threshold": 0.9}),
        encoding="utf-8",
    )
    monkeypatch.delenv("ISTIRAHA_PROFILE", raising=False)
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    cfg = load_config(config_file=cfg_file, env_file=env_file, base_dir=tmp_path)
    assert cfg.profile.name == "balanced"
    assert cfg.match_confidence_threshold == 0.9
    assert "super_secret_tmdb_9876" in cfg.secret_values()


def test_logger_writes_jsonl_and_redacts_secrets(tmp_path: Path) -> None:
    secret = "tmdb_live_key_ABCDEF123456"
    logger = setup_logger("test_istiraha_redact", log_dir=tmp_path, secrets=[secret])
    logger.info("Calling https://api.themoviedb.org/3/tv/1396?api_key=%s", secret)
    logger.warning("Header Authorization: Bearer tok_9876543210abcdef")
    for handler in logger.handlers:
        handler.flush()

    jsonl_path = tmp_path / "test_istiraha_redact.jsonl"
    assert jsonl_path.is_file()
    lines = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert secret not in lines[0]["message"]
    assert REDACTED_TOKEN in lines[0]["message"]
    assert "tok_9876543210abcdef" not in lines[1]["message"]
    assert REDACTED_TOKEN in lines[1]["message"]

    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)


def test_redact_secrets_handles_empty_values() -> None:
    assert redact_secrets("plain message", ("", "ab")) == "plain message"
