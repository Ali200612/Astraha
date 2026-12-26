"""Configuration and performance profile management (AGENTS.md Rules 5, 7)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.constants import DEFAULT_MATCH_CONFIDENCE_THRESHOLD, PERFORMANCE_PROFILES


def _load_env_file(env_path: Path) -> None:
    """Parse KEY=VALUE lines from a .env file into os.environ without overriding existing keys."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class PerformanceProfile:
    """Resource limits and concurrency settings for a given runtime profile."""

    name: str
    threads: int
    process_priority: str
    ffprobe_threads: int
    robocopy_ipg_ms: int
    batch_fetch_size: int
    circuit_breaker_threshold: int
    cpu_warn_pct: float
    cpu_pause_pct: float
    ram_warn_pct: float
    ram_pause_pct: float
    min_free_bytes: int
    max_wal_bytes: int


PROFILES: dict[str, PerformanceProfile] = {
    "legacy_server": PerformanceProfile(
        name="legacy_server",
        threads=1,
        process_priority="idle",
        ffprobe_threads=1,
        robocopy_ipg_ms=50,
        batch_fetch_size=200,
        circuit_breaker_threshold=3,
        cpu_warn_pct=60.0,
        cpu_pause_pct=80.0,
        ram_warn_pct=70.0,
        ram_pause_pct=85.0,
        min_free_bytes=50 * 1024 * 1024 * 1024,
        max_wal_bytes=128 * 1024 * 1024,
    ),
    "balanced": PerformanceProfile(
        name="balanced",
        threads=2,
        process_priority="below_normal",
        ffprobe_threads=1,
        robocopy_ipg_ms=10,
        batch_fetch_size=350,
        circuit_breaker_threshold=3,
        cpu_warn_pct=75.0,
        cpu_pause_pct=90.0,
        ram_warn_pct=80.0,
        ram_pause_pct=92.0,
        min_free_bytes=30 * 1024 * 1024 * 1024,
        max_wal_bytes=256 * 1024 * 1024,
    ),
    "fast": PerformanceProfile(
        name="fast",
        threads=4,
        process_priority="normal",
        ffprobe_threads=2,
        robocopy_ipg_ms=0,
        batch_fetch_size=500,
        circuit_breaker_threshold=5,
        cpu_warn_pct=85.0,
        cpu_pause_pct=96.0,
        ram_warn_pct=85.0,
        ram_pause_pct=95.0,
        min_free_bytes=20 * 1024 * 1024 * 1024,
        max_wal_bytes=512 * 1024 * 1024,
    ),
}


@dataclass(frozen=True)
class AppConfig:
    """Immutable runtime configuration loaded from environment and optional JSON file."""

    profile: PerformanceProfile
    log_level: str
    tmdb_api_key: str
    tvmaze_api_key: str
    anilist_client_id: str
    match_confidence_threshold: float
    providers_dir: Path
    clients_dir: Path
    global_cache_path: Path

    def secret_values(self) -> tuple[str, ...]:
        """Return non-empty secret strings for log redaction."""
        return tuple(
            val
            for val in (self.tmdb_api_key, self.tvmaze_api_key, self.anilist_client_id)
            if val
        )


def get_profile(name: str) -> PerformanceProfile:
    """Look up a performance profile by name; raise ValueError if unknown."""
    normalized = name.strip().lower()
    if normalized not in PERFORMANCE_PROFILES:
        valid = ", ".join(PERFORMANCE_PROFILES)
        raise ValueError(f"Unknown performance profile {name!r}; expected one of: {valid}")
    return PROFILES[normalized]


def load_config(
    config_file: Path | None = None,
    *,
    env_file: Path | None = None,
    base_dir: Path | None = None,
) -> AppConfig:
    """Load runtime config from .env, environment variables, and optional JSON overrides."""
    root = base_dir if base_dir is not None else Path.cwd()
    if env_file is not None:
        _load_env_file(env_file)
    else:
        _load_env_file(root / ".env")

    file_data: dict[str, Any] = {}
    if config_file is not None and config_file.is_file():
        raw = json.loads(config_file.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError(f"Config file must contain a JSON object: {config_file}")
        file_data = raw
    profile_name = str(
        os.environ.get("ISTIRAHA_PROFILE") or file_data.get("profile") or "legacy_server"
    )
    profile = get_profile(profile_name)

    log_level = str(
        os.environ.get("ISTIRAHA_LOG_LEVEL") or file_data.get("log_level") or "INFO"
    ).upper()

    threshold_raw = file_data.get(
        "match_confidence_threshold", DEFAULT_MATCH_CONFIDENCE_THRESHOLD
    )
    threshold = float(threshold_raw)
    if not (0.0 <= threshold <= 1.0):
        raise ValueError(f"match_confidence_threshold must be between 0.0 and 1.0: {threshold}")

    return AppConfig(
        profile=profile,
        log_level=log_level,
        tmdb_api_key=os.environ.get("TMDB_API_KEY", "").strip(),
        tvmaze_api_key=os.environ.get("TVMAZE_API_KEY", "").strip(),
        anilist_client_id=os.environ.get("ANILIST_CLIENT_ID", "").strip(),
        match_confidence_threshold=threshold,
        providers_dir=Path(file_data.get("providers_dir") or (root / "providers")),
        clients_dir=Path(file_data.get("clients_dir") or (root / "clients")),
        global_cache_path=Path(file_data.get("global_cache_path") or (root / "global_cache.db")),
    )


__all__ = ["AppConfig", "PROFILES", "PerformanceProfile", "get_profile", "load_config"]
