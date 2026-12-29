"""Arena PR check: per-file accepted/refused/schema-error summary."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

from observatory.arena import main


def _submission(issued: datetime, targets: list[datetime], **overrides) -> dict:
    payload = {
        "team": "example-team",
        "model_id": "example-model",
        "region": "ERCOT_SYSTEM",
        "issued_at": issued.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "forecasts": [
            {
                "target_time": target.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "quantiles": {"0.5": 52000, "0.9": 54600, "0.95": 55640, "0.99": 57200},
            }
            for target in targets
        ],
    }
    payload.update(overrides)
    return payload


def _write(tmp_path, name: str, payload: dict):
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_summary_counts_accepted_and_already_started_hours(tmp_path, monkeypatch, capsys):
    issued = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    path = _write(
        tmp_path,
        "team.json",
        _submission(issued, [issued + timedelta(hours=1), issued + timedelta(hours=5)]),
    )
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    assert main([str(path)]) == 0

    out = capsys.readouterr().out
    assert "OK - 1 hour(s) accepted, 1 refused (target hour already started), 0 schema error(s)" in out
    written = summary.read_text(encoding="utf-8")
    assert written.startswith("## Arena check")
    assert "1 hour(s) accepted, 1 refused" in written


def test_summary_names_schema_error_fields_and_rejects(tmp_path, monkeypatch, capsys):
    issued = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    path = _write(
        tmp_path,
        "bad.json",
        _submission(issued, [issued + timedelta(hours=3)], team="Not A Slug", region="ELSEWHERE"),
    )
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    assert main([str(path)]) == 1

    out = capsys.readouterr().out
    assert "REJECTED - 0 hour(s) accepted" in out
    assert "team must be a lowercase slug" in out
    assert "region must be one of" in out


def test_check_refuses_files_the_observatory_never_reads(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    issued = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    payload = _submission(issued, [issued + timedelta(hours=5)])
    (tmp_path / "arena" / "inbox" / "lonestar").mkdir(parents=True)
    nested = tmp_path / "arena" / "inbox" / "lonestar" / "a.json"
    nested.write_text(json.dumps(payload), encoding="utf-8")

    assert main(["arena/inbox/lonestar/a.json"]) == 1
    assert "directly in arena/inbox/" in capsys.readouterr().out

    wrong_ext = tmp_path / "arena" / "inbox" / "a.txt"
    wrong_ext.write_text(json.dumps(payload), encoding="utf-8")
    assert main(["arena/inbox/a.txt"]) == 1
    assert "directly in arena/inbox/" in capsys.readouterr().out

    valid = tmp_path / "arena" / "inbox" / "lonestar-20261212T0600Z.json"
    valid.write_text(json.dumps(payload), encoding="utf-8")
    assert main(["arena/inbox/lonestar-20261212T0600Z.json"]) == 0
    assert "OK - 1 hour(s) accepted" in capsys.readouterr().out


def _git(*args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        check=True,
        capture_output=True,
    )


def test_changed_check_follows_renames(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    issued = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    payload = _submission(issued, [issued + timedelta(hours=5)])
    inbox = tmp_path / "arena" / "inbox"
    inbox.mkdir(parents=True)
    (inbox / ".gitkeep").write_text("", encoding="utf-8")
    (inbox / "draft.json").write_text(json.dumps(payload), encoding="utf-8")
    _git("init", "-q")
    _git("add", "-A")
    _git("commit", "-q", "-m", "base")

    # Rename inside the inbox to a valid name: the check must validate it.
    os.rename(inbox / "draft.json", inbox / "lonestar-20261212T0600Z.json")
    _git("add", "-A")
    _git("commit", "-q", "-m", "rename within inbox")
    assert main(["--changed", "HEAD~1"]) == 0
    out = capsys.readouterr().out
    assert "arena/inbox/lonestar-20261212T0600Z.json: OK - 1 hour(s) accepted" in out

    # Rename the same file into a subfolder: ingest() would never read it, so the check must refuse it.
    (inbox / "lonestar").mkdir()
    os.rename(inbox / "lonestar-20261212T0600Z.json", inbox / "lonestar" / "a.json")
    _git("add", "-A")
    _git("commit", "-q", "-m", "rename into subfolder")
    assert main(["--changed", "HEAD~1"]) == 1
    out = capsys.readouterr().out
    assert "arena/inbox/lonestar/a.json: REJECTED" in out
    assert "directly in arena/inbox/" in out
