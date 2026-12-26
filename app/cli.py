"""Command-line entry point wiring Package 1 (MVP) modules without business logic."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from app.clients_mgr import backup_client_db, create_client, list_clients
from app.config import load_config
from app.constants import SUITE_VERSION
from app.db import init_db_by_kind, open_db
from app.error_tracker import list_errors, summarize_errors
from app.matcher import match_series_batch, rebuild_series_fts, search_series_fts
from app.parse_snapshots import (
    flag_tier1_anomalies,
    import_snapshot_file,
    import_snapshot_zip,
)
from app.reporter import export_all_csvs, export_download_manager_md


def _print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _resolve_client_dir(clients_dir: Path, slug: str) -> Path:
    cdir = (clients_dir / slug.strip().lower()).resolve()
    if not cdir.is_dir() or not (cdir / "istiraha.db").is_file():
        raise FileNotFoundError(f"Client workspace not found for slug {slug!r}: {cdir}")
    return cdir


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser for Istiraha Suite MVP commands."""
    parser = argparse.ArgumentParser(
        prog="istiraha",
        description=f"Istiraha Suite v{SUITE_VERSION} — Safe read-only media audit CLI",
    )
    parser.add_argument("--version", action="version", version=f"Istiraha Suite {SUITE_VERSION}")
    parser.add_argument("--clients-dir", type=Path, default=None, help="Override clients root dir")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("client-create", help="Create an isolated client workspace")
    p_create.add_argument("--slug", required=True)
    p_create.add_argument("--name", required=True)

    sub.add_parser("client-list", help="List isolated client workspaces")

    p_bkp = sub.add_parser("client-backup", help="Create an atomic SQLite backup for a client")
    p_bkp.add_argument("--client", required=True)
    p_bkp.add_argument("--tag", default="manual")

    p_imp = sub.add_parser("snapshot-import", help="Import Snap2HTML HTML or .zip snapshot")
    p_imp.add_argument("--client", required=True)
    p_imp.add_argument("--source", type=Path, required=True)

    p_match = sub.add_parser("match", help="Match series titles using configured providers")
    p_match.add_argument("--client", required=True)
    p_match.add_argument("--section", default="all")

    p_rep = sub.add_parser(
        "report", help="Export 6 CSVs and streaming Markdown batches (read-only)"
    )
    p_rep.add_argument("--client", required=True)
    p_rep.add_argument("--out-dir", type=Path, default=None)
    p_rep.add_argument("--batch-size", type=int, default=100)

    p_search = sub.add_parser("search", help="Search client series catalog via Arabic FTS5")
    p_search.add_argument("--client", required=True)
    p_search.add_argument("--query", required=True)
    p_search.add_argument("--limit", type=int, default=20)

    p_err = sub.add_parser("errors", help="Show error event summary for a client")
    p_err.add_argument("--client", required=True)
    p_err.add_argument("--status", default="OPEN")

    p_fts = sub.add_parser("fts-rebuild", help="Rebuild Arabic-normalized FTS5 index")
    p_fts.add_argument("--client", required=True)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute a CLI subcommand and return a POSIX exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config()
    clients_dir = args.clients_dir if args.clients_dir is not None else cfg.clients_dir

    if args.command == "client-create":
        cdir = create_client(clients_dir, args.slug, args.name)
        _print_json({"client_dir": str(cdir), "slug": args.slug.strip().lower()})
        return 0

    if args.command == "client-list":
        _print_json(list_clients(clients_dir))
        return 0

    cdir = _resolve_client_dir(clients_dir, args.client)
    db_path = cdir / "istiraha.db"

    if args.command == "client-backup":
        bkp = backup_client_db(cdir, args.tag)
        _print_json({"backup_path": str(bkp)})
        return 0

    if args.command == "snapshot-import":
        conn = open_db(db_path, readonly=False)
        try:
            src: Path = args.source
            if not src.is_file():
                raise FileNotFoundError(f"Snapshot source not found: {src}")
            if src.suffix.lower() == ".zip":
                snap_ids = import_snapshot_zip(conn, src)
            else:
                snap_ids = [import_snapshot_file(conn, src.read_bytes(), source_file=src.name)]
            anomalies = {str(sid): flag_tier1_anomalies(conn, sid) for sid in snap_ids}
            _print_json({"snapshot_ids": snap_ids, "anomalies": anomalies})
            return 0
        finally:
            conn.close()

    if args.command == "match":
        ist_conn = open_db(db_path, readonly=False)
        unres_conn = init_db_by_kind(cdir / "unresolved.db", "unresolved")
        cache_conn = init_db_by_kind(cfg.global_cache_path, "cache")
        try:
            stats = match_series_batch(
                ist_conn,
                unres_conn,
                cache_conn,
                args.section,
                providers_dir=cfg.providers_dir,
                threshold=cfg.match_confidence_threshold,
            )
            _print_json(stats)
            return 0
        finally:
            cache_conn.close()
            unres_conn.close()
            ist_conn.close()

    if args.command == "report":
        out_dir = args.out_dir if args.out_dir is not None else (cdir / "reports")
        csv_counts = export_all_csvs(db_path, out_dir)
        md_stats = export_download_manager_md(db_path, out_dir, batch_size=args.batch_size)
        _print_json({"out_dir": str(out_dir), "csv": csv_counts, "markdown": md_stats})
        return 0

    if args.command == "search":
        conn = open_db(db_path, readonly=True)
        try:
            _print_json(search_series_fts(conn, args.query, limit=args.limit))
            return 0
        finally:
            conn.close()

    if args.command == "fts-rebuild":
        conn = open_db(db_path, readonly=False)
        try:
            rebuilt = rebuild_series_fts(conn)
            _print_json({"indexed_series": rebuilt})
            return 0
        finally:
            conn.close()

    if args.command == "errors":
        conn = open_db(db_path, readonly=True)
        try:
            _print_json(
                {
                    "summary": summarize_errors(conn),
                    "events": list_errors(conn, status=args.status),
                }
            )
            return 0
        finally:
            conn.close()

    raise RuntimeError(f"Unhandled command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
