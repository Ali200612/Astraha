"""End-to-end MVP pipeline test via app/cli.py (Phase 0 -> Phase 1 -> Phase 2)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from app.cli import main

SNAPSHOT_HTML = """<!DOCTYPE html>
<html><head><script>
// [SNAPMETA]
meta = ["Server F", "2026-12-26T12:00:00", "Snap2HTML 2.52"];
// [SNAPDATA]
D.p(["F:\\\\Anime\\\\One Piece\\\\seson 1*0*1",
"1.mp4*4s0*1z0",
"2.mp4*0*1z0"]);
D.p(["F:\\\\$RECYCLE.BIN*0*1", "trash.mp4*0*1z0"]);
</script></head></html>
"""


def test_mvp_cli_end_to_end_pipeline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clients_dir = tmp_path / "clients"
    zip_path = tmp_path / "الجرد.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Server F.html", SNAPSHOT_HTML)

    assert main(["--clients-dir", str(clients_dir), "client-create", "--slug", "mvp-test",
                 "--name", "استراحة MVP"]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["slug"] == "mvp-test"

    assert main(["--clients-dir", str(clients_dir), "snapshot-import", "--client", "mvp-test",
                 "--source", str(zip_path)]) == 0
    imp = json.loads(capsys.readouterr().out)
    assert len(imp["snapshot_ids"]) == 1
    sid = str(imp["snapshot_ids"][0])
    assert imp["anomalies"][sid]["zero_byte"] == 1

    assert main(["--clients-dir", str(clients_dir), "report", "--client", "mvp-test"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["csv"]["web_needed.csv"] == 2  # 1 zero-byte + 1 tiny (< 5 MB)
    assert rep["markdown"]["episodes_written"] == 0

    out_dir = Path(rep["out_dir"])
    assert (out_dir / "INDEX.md").is_file()
    assert (out_dir / "export_checkpoint.json").is_file()

    assert main(["--clients-dir", str(clients_dir), "client-backup", "--client", "mvp-test",
                 "--tag", "mvp"]) == 0
    bkp = json.loads(capsys.readouterr().out)
    assert Path(bkp["backup_path"]).is_file()

    assert main(["--clients-dir", str(clients_dir), "errors", "--client", "mvp-test"]) == 0
    err_data = json.loads(capsys.readouterr().out)
    assert err_data["summary"]["TOTAL"] == 0
