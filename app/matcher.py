"""Config-driven metadata matcher with global cache, retry/backoff, and FTS5 sync."""

from __future__ import annotations

import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from app.constants import DEFAULT_MATCH_CONFIDENCE_THRESHOLD
from app.parse_snapshots import normalize_arabic_title

HttpFetchFn = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, str]]

_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_CLEAN_SEP_RE = re.compile(r"[._\-\[\]\(\)]+")


class RateLimiter:
    """Sliding-window rate limiter enforcing provider rate_limit rules."""

    def __init__(self, max_requests: int, per_seconds: float) -> None:
        self._max_requests = max(1, max_requests)
        self._per_seconds = max(0.01, per_seconds)
        self._timestamps: deque[float] = deque()

    def wait(self, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        now = time.monotonic()
        cutoff = now - self._per_seconds
        while self._timestamps and self._timestamps[0] <= cutoff:
            self._timestamps.popleft()
        if len(self._timestamps) >= self._max_requests:
            wait_sec = self._per_seconds - (now - self._timestamps[0])
            if wait_sec > 0:
                sleep_fn(wait_sec)
        self._timestamps.append(time.monotonic())


def get_nested(data: Any, dotted_path: str, default: Any = None) -> Any:
    """Safely traverse nested dicts using dot notation without crashing on None."""
    if not dotted_path:
        return data
    current = data
    for key in dotted_path.split("."):
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
        if current is None:
            return default
    return current


def load_provider_config(provider_path: Path) -> dict[str, Any]:
    """Load and validate an external provider JSON definition file."""
    if not provider_path.is_file():
        raise FileNotFoundError(f"Provider config not found: {provider_path}")
    data = json.loads(provider_path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Provider config must be a JSON object: {provider_path}")

    required = ("id", "base_url", "rate_limit", "retry", "cache_ttl_days")
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError(f"Provider config {provider_path} missing required keys: {missing}")

    protocol = str(data.get("protocol", "rest")).lower()
    if protocol == "graphql":
        if not isinstance(data.get("queries"), dict) or not data["queries"]:
            raise ValueError(f"GraphQL provider {provider_path} must define non-empty 'queries'")
    else:
        if not isinstance(data.get("endpoints"), dict) or not isinstance(
            data.get("field_mapping"), dict
        ):
            raise ValueError(
                f"REST provider {provider_path} must define 'endpoints' and 'field_mapping'"
            )
    return data


def _default_http_fetch(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout_sec: float,
) -> tuple[int, str]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8-sig", errors="replace")
            return int(resp.status), raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8-sig", errors="replace") if exc.fp else ""
        return int(exc.code), raw


def _parse_year(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1900 <= value <= 2100 else None
    text = str(value).strip()
    m = _YEAR_RE.search(text)
    return int(m.group(1)) if m else None


def _clean_title_for_compare(text: str) -> str:
    norm = normalize_arabic_title(text).casefold()
    norm = _YEAR_RE.sub("", norm)
    norm = _CLEAN_SEP_RE.sub(" ", norm)
    return " ".join(norm.split())


def compute_match_confidence(
    local_title: str,
    local_year: int | None,
    candidate_titles: list[str],
    candidate_year: int | None,
) -> float:
    """Compute similarity score [0..1] enforcing ±1 year check when both years exist."""
    local_clean = _clean_title_for_compare(local_title)
    if not local_clean or not candidate_titles:
        return 0.0

    best_ratio = 0.0
    for cand in candidate_titles:
        cand_clean = _clean_title_for_compare(cand)
        if not cand_clean:
            continue
        if local_clean == cand_clean:
            ratio = 1.0
        else:
            ratio = SequenceMatcher(None, local_clean, cand_clean).ratio()
        if ratio > best_ratio:
            best_ratio = ratio

    if local_year is not None and candidate_year is not None:
        diff = abs(local_year - candidate_year)
        if diff <= 1:
            return min(1.0, best_ratio)
        # Prevent silent merging of remakes (e.g. Hunter x Hunter 1999 vs 2011).
        return round(min(best_ratio * 0.55, 0.54), 4)
    return round(best_ratio, 4)


def _cache_get(
    cache_conn: sqlite3.Connection,
    provider_id: str,
    endpoint_key: str,
) -> dict[str, Any] | list[Any] | None:
    now_iso = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    row = cache_conn.execute(
        "SELECT response_json, expires_at FROM provider_cache "
        "WHERE provider_id = ? AND endpoint_key = ?",
        (provider_id, endpoint_key),
    ).fetchone()
    if row is None:
        return None
    if str(row["expires_at"]) <= now_iso:
        return None
    parsed = json.loads(str(row["response_json"]))
    if isinstance(parsed, (dict, list)):
        return parsed
    return None


def _cache_put(
    cache_conn: sqlite3.Connection,
    provider_id: str,
    endpoint_key: str,
    http_status: int,
    payload: dict[str, Any] | list[Any],
    ttl_days: int,
) -> None:
    expires = (datetime.now(UTC) + timedelta(days=max(1, ttl_days))).strftime("%Y-%m-%d %H:%M:%S")
    cache_conn.execute(
        "INSERT INTO provider_cache(provider_id, endpoint_key, response_json, "
        "http_status, fetched_at, expires_at) VALUES (?, ?, ?, ?, datetime('now'), ?) "
        "ON CONFLICT(provider_id, endpoint_key) DO UPDATE SET "
        "response_json=excluded.response_json, http_status=excluded.http_status, "
        "fetched_at=datetime('now'), expires_at=excluded.expires_at",
        (provider_id, endpoint_key, json.dumps(payload, ensure_ascii=False), http_status, expires),
    )
    if not cache_conn.in_transaction:
        cache_conn.commit()


def _request_with_retry(
    provider_cfg: dict[str, Any],
    *,
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    http_fetch: HttpFetchFn,
    limiter: RateLimiter,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[int, dict[str, Any] | list[Any] | None, str]:
    retry_cfg = provider_cfg.get("retry", {})
    max_attempts = int(retry_cfg.get("max_attempts", 3))
    timeout_sec = float(retry_cfg.get("timeout_sec", 20.0))
    backoff_base = float(retry_cfg.get("backoff_base_sec", 1.5))

    last_err = ""
    for attempt in range(max_attempts):
        limiter.wait(sleep_fn=sleep_fn)
        try:
            status, raw = http_fetch(method, url, headers, body, timeout_sec)
        except (TimeoutError, OSError, urllib.error.URLError) as exc:
            last_err = str(exc)
            if attempt + 1 < max_attempts:
                sleep_fn(backoff_base * (2**attempt))
                continue
            return 0, None, last_err

        if status == 429 or status >= 500:
            last_err = f"HTTP {status}"
            if attempt + 1 < max_attempts:
                sleep_fn(backoff_base * (2**attempt))
                continue
            return status, None, last_err

        if 200 <= status < 300:
            parsed = json.loads(raw)
            if isinstance(parsed, (dict, list)):
                return status, parsed, ""
            return status, None, "Unexpected JSON root type"

        return status, None, f"HTTP {status}"

    return 0, None, last_err or "Exhausted retries"


def _normalize_candidates(
    provider_cfg: dict[str, Any],
    payload: dict[str, Any] | list[Any],
) -> list[dict[str, Any]]:
    provider_id = str(provider_cfg["id"])
    protocol = str(provider_cfg.get("protocol", "rest")).lower()

    if protocol == "graphql":
        media = get_nested(payload, "data.Page.media", default=[])
        if not isinstance(media, list):
            return []
        normalized: list[dict[str, Any]] = []
        for item in media:
            if not isinstance(item, dict):
                continue
            titles = [
                str(t)
                for t in (
                    get_nested(item, "title.english"),
                    get_nested(item, "title.romaji"),
                    get_nested(item, "title.native"),
                    *(item.get("synonyms") or []),
                )
                if t
            ]
            normalized.append(
                {
                    "provider_id": provider_id,
                    "external_id": item.get("id"),
                    "title": get_nested(item, "title.english")
                    or get_nested(item, "title.romaji")
                    or "",
                    "original_title": get_nested(item, "title.native")
                    or get_nested(item, "title.romaji"),
                    "titles": titles,
                    "year": _parse_year(get_nested(item, "startDate.year")),
                    "status": item.get("status"),
                    "expected_episodes": item.get("episodes"),
                    "vote_average": item.get("averageScore"),
                }
            )
        return normalized

    mapping = provider_cfg["field_mapping"]
    results_path = str(mapping.get("search_results", ""))
    raw_items = payload if not results_path else get_nested(payload, results_path, default=[])
    if not isinstance(raw_items, list):
        return []

    item_root = str(mapping.get("search_item_root", ""))
    normalized_rest: list[dict[str, Any]] = []
    for raw_item in raw_items:
        item = get_nested(raw_item, item_root, default=None) if item_root else raw_item
        if not isinstance(item, dict):
            continue
        title = get_nested(item, str(mapping.get("title", "name"))) or get_nested(
            item, str(mapping.get("movie_title", "title"))
        )
        orig_title = get_nested(item, str(mapping.get("original_title", "original_name")))
        year = _parse_year(
            get_nested(item, str(mapping.get("first_air_date", "first_air_date")))
            or get_nested(item, str(mapping.get("release_date", "release_date")))
        )
        titles = [str(t) for t in (title, orig_title) if t]
        normalized_rest.append(
            {
                "provider_id": provider_id,
                "external_id": get_nested(item, str(mapping.get("external_id", "id"))),
                "title": str(title or orig_title or ""),
                "original_title": str(orig_title) if orig_title else None,
                "titles": titles,
                "year": year,
                "status": get_nested(item, str(mapping.get("status", "status"))),
                "expected_episodes": get_nested(
                    item, str(mapping.get("number_of_episodes", "number_of_episodes"))
                ),
                "vote_average": get_nested(item, str(mapping.get("vote_average", "vote_average"))),
            }
        )
    return normalized_rest


def _query_provider(
    provider_cfg: dict[str, Any],
    cache_conn: sqlite3.Connection,
    title: str,
    *,
    http_fetch: HttpFetchFn,
    limiter: RateLimiter,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[list[dict[str, Any]], str | None]:
    provider_id = str(provider_cfg["id"])
    clean_query = _clean_title_for_compare(title)
    endpoint_key = f"search:{clean_query}"
    cached = _cache_get(cache_conn, provider_id, endpoint_key)
    if cached is not None:
        return _normalize_candidates(provider_cfg, cached), None

    protocol = str(provider_cfg.get("protocol", "rest")).lower()
    base_url = str(provider_cfg["base_url"]).rstrip("/")
    ttl_days = int(get_nested(provider_cfg, "cache_ttl_days.search", default=7))
    headers = {"Accept": "application/json", "User-Agent": "IstirahaSuite/3.2.0"}

    if protocol == "graphql":
        query_str = str(provider_cfg["queries"]["search_anime"])
        body = json.dumps({"query": query_str, "variables": {"search": title}}).encode("utf-8")
        headers["Content-Type"] = "application/json"
        status, payload, err = _request_with_retry(
            provider_cfg,
            method="POST",
            url=base_url,
            headers=headers,
            body=body,
            http_fetch=http_fetch,
            limiter=limiter,
            sleep_fn=sleep_fn,
        )
    else:
        search_path = str(provider_cfg["endpoints"]["search_tv"])
        params: dict[str, str] = {"q": title} if provider_id == "tvmaze" else {"query": title}
        default_params = provider_cfg.get("default_params", {})
        if isinstance(default_params, dict):
            for k, v in default_params.items():
                params.setdefault(str(k), str(v).lower() if isinstance(v, bool) else str(v))
        url = f"{base_url}{search_path}?{urllib.parse.urlencode(params)}"
        status, payload, err = _request_with_retry(
            provider_cfg,
            method="GET",
            url=url,
            headers=headers,
            body=None,
            http_fetch=http_fetch,
            limiter=limiter,
            sleep_fn=sleep_fn,
        )

    if payload is None:
        return [], err or f"HTTP {status}"

    _cache_put(cache_conn, provider_id, endpoint_key, status, payload, ttl_days)
    return _normalize_candidates(provider_cfg, payload), None


def rebuild_series_fts(conn: sqlite3.Connection) -> int:
    """Rebuild series_fts with Arabic-normalized tokens for accurate FTS5 search."""
    conn.execute("DELETE FROM series_fts")
    rows = conn.execute(
        "SELECT series_id, canonical_title, original_title, arabic_title FROM series"
    ).fetchall()
    count = 0
    for row in rows:
        sid = int(row["series_id"])
        alias_rows = conn.execute(
            "SELECT alias_text FROM series_aliases WHERE series_id = ?", (sid,)
        ).fetchall()
        aliases_blob = " ".join(normalize_arabic_title(str(a["alias_text"])) for a in alias_rows)
        conn.execute(
            "INSERT INTO series_fts("
            "series_id, canonical_title, original_title, arabic_title, aliases_blob"
            ") VALUES (?, ?, ?, ?, ?)",
            (
                sid,
                normalize_arabic_title(str(row["canonical_title"] or "")),
                normalize_arabic_title(str(row["original_title"] or "")),
                normalize_arabic_title(str(row["arabic_title"] or "")),
                aliases_blob,
            ),
        )
        count += 1
    if not conn.in_transaction:
        conn.commit()
    return count


def search_series_fts(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search series_fts using Arabic-normalized query tokens."""
    norm = normalize_arabic_title(query)
    safe_tokens = [tok.replace('"', "") for tok in norm.split() if tok.replace('"', "")]
    if not safe_tokens:
        return []
    fts_query = " ".join(f'"{tok}"*' for tok in safe_tokens)
    rows = conn.execute(
        "SELECT s.series_id, s.canonical_title, s.original_title, s.arabic_title, "
        "s.media_section, s.first_air_year, s.tmdb_id "
        "FROM series_fts f JOIN series s ON s.series_id = f.series_id "
        "WHERE series_fts MATCH ? LIMIT ?",
        (fts_query, max(1, min(limit, 100))),
    ).fetchall()
    return [dict(row) for row in rows]


def _default_provider_chain(section: str) -> list[str]:
    low = section.strip().lower()
    if low == "anime":
        return ["anilist", "tmdb", "tvmaze"]
    return ["tmdb", "tvmaze"]


def _insert_unresolved(
    unresolved_conn: sqlite3.Connection,
    *,
    raw_parent_path: str,
    folder_name: str,
    section: str,
    video_count: int,
    total_bytes: int,
    candidates: list[dict[str, Any]],
    reason: str,
) -> None:
    unresolved_conn.execute(
        "INSERT INTO unresolved_items("
        "raw_parent_path, folder_name, media_section, video_count, total_bytes, "
        "top_candidates, reason"
        ") VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            raw_parent_path,
            folder_name,
            section,
            video_count,
            total_bytes,
            json.dumps(candidates[:3], ensure_ascii=False),
            reason,
        ),
    )
    if not unresolved_conn.in_transaction:
        unresolved_conn.commit()


def match_series_batch(
    istiraha_conn: sqlite3.Connection,
    unresolved_conn: sqlite3.Connection,
    cache_conn: sqlite3.Connection,
    section: str,
    *,
    providers_dir: Path | None = None,
    threshold: float = DEFAULT_MATCH_CONFIDENCE_THRESHOLD,
    http_fetch: HttpFetchFn | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    """Match series folders for a section using fallback chain; isolate low-confidence matches."""
    pdir = providers_dir if providers_dir is not None else Path("providers")
    fetch_fn = http_fetch if http_fetch is not None else _default_http_fetch
    chain_ids = _default_provider_chain(section)

    providers: list[dict[str, Any]] = []
    limiters: dict[str, RateLimiter] = {}
    for pid in chain_ids:
        cfg_path = pdir / f"{pid}.json"
        if cfg_path.is_file():
            cfg = load_provider_config(cfg_path)
            if cfg.get("enabled", True):
                providers.append(cfg)
                rl = cfg.get("rate_limit", {})
                limiters[pid] = RateLimiter(
                    int(rl.get("requests", 20)),
                    float(rl.get("per_seconds", 10.0)),
                )

    stats = {"matched": 0, "unresolved": 0, "api_errors": 0, "skipped_locked": 0}
    rows = istiraha_conn.execute(
        "SELECT series_id, canonical_title, original_title, first_air_year, is_locked_by_human "
        "FROM series WHERE media_section = ? OR ? = 'all'",
        (section, section),
    ).fetchall()

    for row in rows:
        if int(row["is_locked_by_human"]) == 1:
            stats["skipped_locked"] += 1
            continue

        sid = int(row["series_id"])
        title = str(row["canonical_title"])
        local_year = row["first_air_year"]
        best_cand: dict[str, Any] | None = None
        best_score = 0.0
        all_candidates: list[dict[str, Any]] = []
        saw_api_error = False

        for pcfg in providers:
            pid = str(pcfg["id"])
            cands, err = _query_provider(
                pcfg,
                cache_conn,
                title,
                http_fetch=fetch_fn,
                limiter=limiters[pid],
                sleep_fn=sleep_fn,
            )
            if err is not None:
                saw_api_error = True
                continue
            for cand in cands:
                score = compute_match_confidence(
                    title,
                    int(local_year) if local_year is not None else None,
                    list(cand.get("titles") or []),
                    cand.get("year"),
                )
                cand_scored = {**cand, "confidence": score}
                all_candidates.append(cand_scored)
                if score > best_score:
                    best_score = score
                    best_cand = cand_scored
            if best_score >= threshold:
                break

        if best_cand is not None and best_score >= threshold:
            pid = str(best_cand["provider_id"])
            ext_id = best_cand.get("external_id")
            id_col = {"tmdb": "tmdb_id", "tvmaze": "tvmaze_id", "anilist": "anilist_id"}.get(pid)
            if id_col and ext_id is not None:
                istiraha_conn.execute(
                    f"UPDATE series SET {id_col} = ?, primary_provider = ?, "
                    "match_confidence = ?, status = COALESCE(?, status), "
                    "first_air_year = COALESCE(?, first_air_year), "
                    "expected_episodes = COALESCE(?, expected_episodes), "
                    "last_synced_at = datetime('now') WHERE series_id = ?",
                    (
                        int(ext_id),
                        pid,
                        best_score,
                        best_cand.get("status"),
                        best_cand.get("year"),
                        best_cand.get("expected_episodes"),
                        sid,
                    ),
                )
                alias_text = str(best_cand.get("title") or "")
                if alias_text:
                    istiraha_conn.execute(
                        "INSERT INTO series_aliases(series_id, alias_text, alias_norm, source) "
                        "VALUES (?, ?, ?, ?)",
                        (sid, alias_text, normalize_arabic_title(alias_text).casefold(), pid),
                    )
            stats["matched"] += 1
        else:
            if not all_candidates and saw_api_error:
                reason = "api_error"
                stats["api_errors"] += 1
            elif not all_candidates:
                reason = "no_match"
            else:
                reason = "low_confidence"
            all_candidates.sort(key=lambda c: float(c.get("confidence", 0.0)), reverse=True)
            _insert_unresolved(
                unresolved_conn,
                raw_parent_path=f"series:{sid}",
                folder_name=title,
                section=section,
                video_count=0,
                total_bytes=0,
                candidates=all_candidates[:3],
                reason=reason,
            )
            stats["unresolved"] += 1

    if not istiraha_conn.in_transaction:
        istiraha_conn.commit()
    rebuild_series_fts(istiraha_conn)
    return stats


__all__ = [
    "RateLimiter",
    "compute_match_confidence",
    "get_nested",
    "load_provider_config",
    "match_series_batch",
    "rebuild_series_fts",
    "search_series_fts",
]
