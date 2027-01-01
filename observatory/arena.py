"""The arena: anyone can put forecasts in the same ledger, under the same gates.

GERT's open problem was independent replication.  The arena turns it around:
instead of waiting for others to re-run GERT, others *compete* against it,
and the referee (ledger + gates) is the same for everyone.

A submission is a JSON file placed in ``arena/inbox/`` through a pull
request::

    {
      "team": "lonestar-stats",
      "model_id": "qrf-v1",
      "region": "ERCOT_SYSTEM",
      "issued_at": "2026-12-12T12:00:00Z",
      "description": "Quantile random forest on ERCOT's 7-day forecast",
      "forecasts": [
        {"target_time": "2026-12-13T18:00:00Z",
         "quantiles": {"0.5": 52100, "0.9": 54800, "0.95": 55600, "0.99": 57400}}
      ]
    }

The scheduled cycle ingests new files.  Each forecast is written with
``written_at`` = ingestion time, so a target hour that has already started
by then is refused -- merging late can only cost a team hours, never let it
peek.  Rules (also enforced by the PR check):

* ``team`` and ``model_id``: lowercase slug, 3-40 chars;
* quantiles must include 0.5, 0.9, 0.95 and 0.99 and must not cross;
* targets within 168 hours after ``issued_at``; at most 400 per file.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from observatory.gates import load_spec
from observatory.ledger import Forecast, Ledger
from observatory.scoring import ScoredQuantile, quantile_score
from observatory.timeutil import parse_utc

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
REQUIRED_LEVELS = ("0.5", "0.9", "0.95", "0.99")
MIN_PAIRED_HOURS = 24
REGIONS = ("ERCOT_SYSTEM",)
MAX_TARGETS = 400
MAX_HORIZON_H = 168
INBOX = "arena/inbox"
KEEP_FILE = ".gitkeep"


def is_submission_name(name: str) -> bool:
    """Shared by ingest() and the PR check: a submission is a *.json file."""
    return name.endswith(".json")


def submission_files(inbox: Path) -> list[Path]:
    """The submissions ingest() reads: *.json files directly in the inbox."""
    if not inbox.is_dir():
        return []
    return sorted(p for p in inbox.iterdir() if p.is_file() and is_submission_name(p.name))


def inbox_problem(path: str) -> str | None:
    """Why a repository path under arena/inbox/ would never be ingested, or None."""
    posix = path.replace("\\", "/")
    if not posix.startswith(INBOX + "/"):
        return None
    rest = posix[len(INBOX) + 1:]
    if "/" in rest or not is_submission_name(rest):
        return (
            f"{path}: REJECTED - not a submission the observatory reads; put the file "
            f"directly in {INBOX}/ with a .json name such as lonestar-20261212T0600Z.json"
        )
    return None


def changed_inbox_paths(base: str) -> list[str]:
    """Paths added, changed or renamed under arena/inbox/ since git ref ``base``.

    Uses ``git diff -z`` so names with spaces or newlines arrive intact.
    """
    out = subprocess.run(
        ["git", "diff", "-z", "--name-only", "--diff-filter=ACMR", f"{base}...HEAD", "--", INBOX],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [p for p in out.split("\0") if p and p != f"{INBOX}/{KEEP_FILE}"]


@dataclass
class IngestReport:
    file: str
    sha256: str
    accepted: int
    refused: list[str]


def validate_submission(payload: Mapping[str, Any], now: datetime | None = None) -> list[str]:
    errors: list[str] = []
    for field in ("team", "model_id"):
        if not SLUG.match(str(payload.get(field, ""))):
            errors.append(f"{field} must be a lowercase slug of 3-40 characters")
    if payload.get("region") not in REGIONS:
        errors.append(f"region must be one of {REGIONS}")
    try:
        issued = parse_utc(payload["issued_at"])
    except (KeyError, ValueError, TypeError):
        return errors + ["issued_at must be an ISO-8601 UTC timestamp"]
    if now is not None and issued > now + timedelta(minutes=5):
        errors.append("issued_at is in the future")
    forecasts = payload.get("forecasts")
    if not isinstance(forecasts, list) or not forecasts:
        return errors + ["forecasts must be a non-empty list"]
    if len(forecasts) > MAX_TARGETS:
        errors.append(f"at most {MAX_TARGETS} forecasts per file")
    seen: set[str] = set()
    for index, item in enumerate(forecasts):
        where = f"forecasts[{index}]"
        try:
            target = parse_utc(item["target_time"])
        except (KeyError, ValueError, TypeError):
            errors.append(f"{where}: bad target_time")
            continue
        if target.minute or target.second:
            errors.append(f"{where}: target_time must be on the hour")
        horizon = (target - issued).total_seconds() / 3600
        if not 0 < horizon <= MAX_HORIZON_H:
            errors.append(f"{where}: target must be 1-{MAX_HORIZON_H} h after issued_at")
        if item["target_time"] in seen:
            errors.append(f"{where}: duplicate target_time")
        seen.add(item["target_time"])
        quantiles = item.get("quantiles") or {}
        missing = [level for level in REQUIRED_LEVELS if level not in quantiles]
        if missing:
            errors.append(f"{where}: missing quantiles {missing}")
            continue
        try:
            levels = sorted((float(k), float(v)) for k, v in quantiles.items())
        except (TypeError, ValueError):
            errors.append(f"{where}: quantiles must be numeric")
            continue
        if any(not 0 < k < 1 for k, _ in levels) or any(not math.isfinite(v) for _, v in levels):
            errors.append(f"{where}: levels must be in (0,1) and values finite")
        values = [v for _, v in levels]
        if any(b < a for a, b in zip(values, values[1:])):
            errors.append(f"{where}: quantiles cross")
    return errors


def ingest(inbox: Path, ledger: Ledger, state_path: Path, now: datetime) -> list[IngestReport]:
    state = json.loads(state_path.read_text()) if state_path.exists() else {"ingested": []}
    done = set(state["ingested"])
    reports: list[IngestReport] = []
    for path in submission_files(inbox):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in done:
            continue
        payload = json.loads(raw)
        errors = validate_submission(payload, now)
        report = IngestReport(file=path.name, sha256=digest, accepted=0, refused=list(errors))
        if not errors:
            issued = parse_utc(payload["issued_at"])
            accepted: list[Forecast] = []
            for item in payload["forecasts"]:
                target = parse_utc(item["target_time"])
                if target <= now:
                    report.refused.append(f"{item['target_time']}: target already started at ingestion")
                    continue
                accepted.append(
                    Forecast(
                        issuer=f"arena:{payload['team']}",
                        model_id=payload["model_id"],
                        region=payload["region"],
                        issued_at=min(issued, now),
                        target_time=target,
                        quantiles={float(k): float(v) for k, v in item["quantiles"].items()},
                        note=f"arena submission {digest[:12]}",
                    )
                )
            ledger.append_forecasts(accepted, written_at=now)
            report.accepted = len(accepted)
        done.add(digest)
        reports.append(report)
    state["ingested"] = sorted(done)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n")
    return reports


def leaderboard(
    rows: Sequence[ScoredQuantile],
    bucket: str,
    min_targets: int = MIN_PAIRED_HOURS,
    *,
    skill_reference: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Compare each model with the fixed reference on that pair's own hours."""
    if skill_reference is None:
        spec, _ = load_spec()
        skill_reference = spec["skill_reference"]
    per_model: dict[tuple[str, str], dict[str, dict[float, float]]] = {}
    observed: dict[str, float] = {}
    for r in rows:
        if r.bucket != bucket:
            continue
        per_model.setdefault((r.issuer, r.model_id), {}).setdefault(r.target_time, {})[r.tau] = r.forecast
        observed[r.target_time] = r.observed
    required = {float(level) for level in REQUIRED_LEVELS}
    full = {
        key: {t: q for t, q in targets.items() if required <= set(q)}
        for key, targets in per_model.items()
    }
    levels = sorted(required)
    reference = full.get((skill_reference["issuer"], skill_reference["model_id"]), {})
    reference_loss = {
        t: quantile_score(levels, [q[level] for level in levels], observed[t])
        for t, q in reference.items()
    }
    board: list[dict[str, Any]] = []
    for (issuer, model_id), targets in full.items():
        paired = targets.keys() & reference.keys()
        n = len(paired)
        mean_loss = coverage = skill = None
        if n and n >= min_targets:
            mean_loss = math.fsum(
                quantile_score(levels, [targets[t][level] for level in levels], observed[t])
                for t in paired
            ) / n
            ref_loss = math.fsum(reference_loss[t] for t in paired) / n
            coverage = sum(observed[t] <= targets[t][0.99] for t in paired) / n
            if ref_loss > 0:
                skill = 1 - mean_loss / ref_loss
        board.append(
            {
                "issuer": issuer,
                "model_id": model_id,
                "common_targets": n,
                "mean_quantile_score": round(mean_loss, 2) if mean_loss is not None else None,
                "top_quantile_coverage": round(coverage, 4) if coverage is not None else None,
                "skill_vs_reference": skill,
            }
        )
    board.sort(key=lambda e: (e["skill_vs_reference"] is not None, e["skill_vs_reference"]), reverse=True)
    for rank, entry in enumerate(board, start=1):
        entry["rank"] = rank if entry["skill_vs_reference"] is not None else None
    return board


def main(argv: list[str] | None = None) -> int:
    """Validate submission files (used by the arena pull-request check).

    For each file, print how many target hours are accepted, how many are
    refused because the target hour has already started, and any schema
    errors with the field they belong to. The same summary is appended to
    $GITHUB_STEP_SUMMARY when that variable is set, so it shows on the
    pull request's checks page.
    """
    import argparse
    import os

    from observatory.timeutil import utc_now

    parser = argparse.ArgumentParser(description="Validate GERT arena submissions")
    parser.add_argument("files", nargs="*")
    parser.add_argument(
        "--changed",
        metavar="BASE",
        help="check every file added, changed or renamed under arena/inbox/ since git ref BASE",
    )
    args = parser.parse_args(argv)
    names = changed_inbox_paths(args.changed) if args.changed is not None else args.files
    now = utc_now()
    failed = 0
    lines: list[str] = []
    if not names:
        lines.append("no submissions changed")
    for name in names:
        problem = inbox_problem(name)
        if problem is not None:
            lines.append(problem)
            failed += 1
            continue
        try:
            payload = json.loads(Path(name).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            lines.append(f"{name}: REJECTED - unreadable JSON ({exc})")
            failed += 1
            continue
        if not isinstance(payload, dict):
            lines.append(f"{name}: REJECTED - 0 hour(s) accepted, 0 refused "
                         "(target hour already started), 1 schema error(s)")
            lines.append("  - submission must be a JSON object")
            failed += 1
            continue
        errors = validate_submission(payload, now)
        forecasts = payload.get("forecasts")
        total = len(forecasts) if isinstance(forecasts, list) else 0
        late = sum(
            1
            for item in forecasts or []
            if isinstance(item, dict) and "target_time" in item and _safe_before(item["target_time"], now)
        ) if isinstance(forecasts, list) else 0
        accepted = 0 if errors else total - late
        verdict = "REJECTED" if errors else "OK"
        lines.append(
            f"{name}: {verdict} - {accepted} hour(s) accepted, {late} refused "
            f"(target hour already started), {len(errors)} schema error(s)"
        )
        lines.extend(f"  - {error}" for error in errors)
        if errors:
            failed += 1
    for line in lines:
        print(line)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write("## Arena check\n\n")
            handle.write("\n".join(lines) + "\n")
    return 1 if failed else 0


def _safe_before(value: str, now: datetime) -> bool:
    try:
        return parse_utc(value) <= now
    except (TypeError, ValueError):
        return False


if __name__ == "__main__":
    raise SystemExit(main())
