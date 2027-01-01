"""Sources, adequacy, arena, bulletin, and the full cycle with a fake fetcher."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from observatory import adequacy, arena, bulletin, gates, run
from observatory.ledger import Forecast, Ledger, Observation
from observatory.scoring import join
from observatory.sources import eia930, ercot_mis, open_meteo
from observatory.timeutil import iso
from observatory.train import baseline_statistics
from observatory.uncertainty import MODEL_ID, FeatureRow, UncertaintyLayer

T0 = datetime(2026, 12, 12, 0, tzinfo=timezone.utc)
CENTRAL = ZoneInfo("America/Chicago")


# -- helpers ---------------------------------------------------------------
def ercot_day_hour(target: datetime) -> tuple[str, int]:
    local_end = target.astimezone(CENTRAL)
    if local_end.hour == 0:
        day = local_end - timedelta(days=1)
        return day.strftime("%m/%d/%Y"), 24
    return local_end.strftime("%m/%d/%Y"), local_end.hour


def zipped(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("report.csv", text)
    return buffer.getvalue()


def load_shape(t: datetime) -> float:
    return 50000 + 6000 * np.sin(2 * np.pi * (t.hour - 8) / 24)


def forecast_csv(start: datetime, hours: int) -> str:
    lines = ["DeliveryDate,HourEnding,SystemTotal,DSTFlag"]
    for h in range(1, hours + 1):
        t = start + timedelta(hours=h)
        day, he = ercot_day_hour(t)
        lines.append(f"{day},{he}:00,{load_shape(t):.1f},N")
    return "\n".join(lines) + "\n"


def actual_csv(start: datetime, end: datetime) -> str:
    lines = ["OperDay,HourEnding,TOTAL,DSTFlag"]
    t = start
    while t <= end:
        day, he = ercot_day_hour(t)
        lines.append(f"{day},{he:02d}:00,{load_shape(t) + 900:.2f},N")
        t += timedelta(hours=1)
    return "\n".join(lines) + "\n"


def adequacy_csv(start: datetime, hours: int, capacity: float = 60000.0) -> str:
    lines = ["DeliveryDate,HourEnding,AvailCapGen,AvailCapReserve,RepeatedHourFlag"]
    for h in range(1, hours + 1):
        t = start + timedelta(hours=h)
        day, he = ercot_day_hour(t)
        lines.append(f"{day},{he:02d}:00,{capacity},{capacity - load_shape(t):.1f},N")
    return "\n".join(lines) + "\n"


def renewables_csv(start: datetime, hours: int, column: str) -> str:
    lines = [f"DELIVERY_DATE,HOUR_ENDING,SYSTEM_WIDE_GEN,{column},DSTFlag"]
    for h in range(1, hours + 1):
        day, he = ercot_day_hour(start + timedelta(hours=h))
        lines.append(f"{day},{he:02d},,8000,N")
    return "\n".join(lines) + "\n"


def ensemble_json(start: datetime, hours: int) -> bytes:
    times = [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours + 2)]
    hourly = {"time": times, "temperature_2m": [5.0] * len(times)}
    for m in range(1, 4):
        hourly[f"temperature_2m_member{m:02d}"] = [5.0 + m] * len(times)
    return json.dumps({"hourly": hourly}).encode()


class FakeFetcher:
    def __init__(self, now: datetime):
        self.now = now

    def _doc(self, report: int) -> ercot_mis.MISDocument:
        return ercot_mis.MISDocument(f"{report}-{self.now:%H}", report, "x_csv", self.now.isoformat())

    def ercot_latest(self, report):
        text = {
            ercot_mis.LOAD_FORECAST: forecast_csv(self.now, 170),
            ercot_mis.SYSTEM_ADEQUACY: adequacy_csv(self.now, 170),
            ercot_mis.WIND: renewables_csv(self.now, 170, "STWPF_SYSTEM_WIDE"),
            ercot_mis.SOLAR: renewables_csv(self.now, 170, "STPPF_SYSTEM_WIDE"),
        }[report]
        return self._doc(report), zipped(text)

    def ercot_recent(self, report, count):
        return [(self._doc(report), zipped(actual_csv(self.now - timedelta(hours=40), self.now - timedelta(hours=1))))]

    def ensemble(self):
        return [
            open_meteo.RawWeather(ensemble_json(self.now, 172), {"point": name})
            for name, *_ in open_meteo.ERCOT_POINTS
        ]


def trained_layer(folder: Path) -> UncertaintyLayer:
    rng = np.random.default_rng(0)
    rows, actual = [], []
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for i in range(24 * 120):
        t = start + timedelta(hours=i)
        official = load_shape(t)
        rows.append(FeatureRow(iso(t), 24.0, official, 10.0 + rng.normal()))
        actual.append(official + rng.normal(300, 800))
    layer = UncertaintyLayer().fit(rows, actual)
    layer.metadata.update(baseline_statistics(rows, actual))
    layer.metadata.update({"first_target": rows[0].target_time, "last_target": rows[-1].target_time, "residual_lag1_rho": 0.5})
    layer.save(folder / "models" / MODEL_ID)
    return layer


# -- sources ---------------------------------------------------------------
def test_ercot_hour_ending_conversion_handles_dst():
    assert ercot_mis.hour_ending_to_utc("12/12/2026", "01:00") == datetime(2026, 12, 12, 7, tzinfo=timezone.utc)
    assert ercot_mis.hour_ending_to_utc("12/12/2026", "24") == datetime(2026, 12, 13, 6, tzinfo=timezone.utc)
    first = ercot_mis.hour_ending_to_utc("11/01/2026", "02", repeated=False)
    second = ercot_mis.hour_ending_to_utc("11/01/2026", "02", repeated=True)
    assert second - first == timedelta(hours=1)


def test_ercot_parsers_roundtrip():
    text = forecast_csv(T0, 5)
    parsed = ercot_mis.parse_load_forecast(ercot_mis.csv_text(zipped(text)))
    assert list(parsed) == [iso(T0 + timedelta(hours=h)) for h in range(1, 6)]
    cap = ercot_mis.parse_system_adequacy(adequacy_csv(T0, 3))
    assert cap[iso(T0 + timedelta(hours=1))].available_capacity_mw == 60000.0


def test_eia_parser_keeps_demand_and_forecast():
    page = json.dumps({"response": {"total": 3, "data": [
        {"period": "2026-12-10T07", "respondent": "ERCO", "type": "D", "value": "49590"},
        {"period": "2026-12-10T07", "respondent": "ERCO", "type": "DF", "value": "50100"},
        {"period": "2026-12-10T08", "respondent": "ERCO", "type": "D", "value": None},
    ]}}).encode()
    series = eia930.parse_pages([page], "ERCO")
    assert series.demand == {"2026-12-10T07:00:00Z": 49590.0}
    assert series.day_ahead_forecast == {"2026-12-10T07:00:00Z": 50100.0}


# -- adequacy --------------------------------------------------------------
def test_adequacy_responds_to_capacity_and_cold():
    q = {0.5: 70000.0, 0.9: 72000.0, 0.95: 73000.0, 0.99: 75000.0}
    def run_with(cap, temp):
        hours = [adequacy.HourInputs(f"h{i}", cap, q, 5000, 0, temp) for i in range(24)]
        return adequacy.simulate(hours, n_paths=3000).window
    roomy, tight, frozen = run_with(90000, 10), run_with(74000, 10), run_with(90000, -12)
    assert roomy["p_any_shortfall"] < tight["p_any_shortfall"]
    assert frozen["eue_mwh"] > roomy["eue_mwh"]
    assert tight["p_any_below_eea_like_2500"] >= tight["p_any_shortfall"]


# -- arena -----------------------------------------------------------------
def submission(issued: datetime, targets: list[int], **override):
    payload = {
        "team": "lonestar-stats", "model_id": "qrf-v1", "region": "ERCOT_SYSTEM",
        "issued_at": iso(issued),
        "forecasts": [
            {"target_time": iso(issued + timedelta(hours=h)), "quantiles": {"0.5": 50000, "0.9": 52000, "0.95": 53000, "0.99": 55000}}
            for h in targets
        ],
    }
    payload.update(override)
    return payload


def test_arena_validation():
    assert arena.validate_submission(submission(T0, [1, 2]), T0) == []
    errors = arena.validate_submission(submission(T0, [0, 200], team="Bad Team"), T0)
    assert any("slug" in e for e in errors) and any("1-168" in e for e in errors)
    crossing = submission(T0, [3])
    crossing["forecasts"][0]["quantiles"]["0.99"] = 1
    assert any("cross" in e for e in arena.validate_submission(crossing, T0))


def test_arena_ingest_refuses_hours_already_started(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.json").write_text(json.dumps(submission(T0, [1, 2, 10])))
    ledger = Ledger(tmp_path / "ledger")
    now = T0 + timedelta(hours=2)
    [report] = arena.ingest(inbox, ledger, tmp_path / "state.json", now)
    assert report.accepted == 1 and len(report.refused) == 2
    assert arena.ingest(inbox, ledger, tmp_path / "state.json", now) == []  # idempotent
    assert ledger.forecasts()[0]["issuer"] == "arena:lonestar-stats"


def test_leaderboard_ranks_by_skill_on_paired_hours(tmp_path):
    ledger = Ledger(tmp_path)
    observed = {}
    for h in range(1, 31):
        target = T0 + timedelta(hours=24 + h)
        observed[iso(target)] = 50000.0
        for issuer, width in (("sharp", 500), ("vague", 5000)):
            ledger.append_forecast(Forecast(issuer, "m", "ERCOT_SYSTEM", T0, target,
                {0.5: 50000, 0.9: 50000 + width, 0.95: 50000 + 1.2 * width, 0.99: 50000 + 1.5 * width}), written_at=T0)
    board = arena.leaderboard(join(ledger.forecasts(), observed), "24-48h",
                              skill_reference={"issuer": "sharp", "model_id": "m"})
    assert [e["issuer"] for e in board] == ["sharp", "vague"]
    assert [e["skill_vs_reference"] for e in board] == pytest.approx([0.0, -9.0])


def test_leaderboard_ignores_extra_quantiles():
    target = T0 + timedelta(hours=25)
    required = {0.5: 50000, 0.9: 52000, 0.95: 53000, 0.99: 55000}
    forecasts = [
        Forecast("baseline", "m", "ERCOT_SYSTEM", T0, target, {**required, 0.5: 51000}),
        Forecast("gert", "m", "ERCOT_SYSTEM", T0, target, {**required, 0.999: 56000}),
    ]
    # The observation exceeds P99 but falls below P99.9.
    rows = join([f.to_record(T0) for f in forecasts], {iso(target): 55500.0})
    assert any(row.tau == 0.999 for row in rows)
    without_extra = [row for row in rows if row.tau != 0.999]
    reference = {"issuer": "baseline", "model_id": "m"}
    board = arena.leaderboard(rows, "24-48h", min_targets=1, skill_reference=reference)
    assert board == arena.leaderboard(without_extra, "24-48h", min_targets=1, skill_reference=reference)
    assert board[1]["issuer"] == "gert"
    assert board[1]["rank"] == 2
    assert board[1]["mean_quantile_score"] == 2192.5
    assert board[1]["top_quantile_coverage"] == 0.0


REFERENCE = ("gert-baseline", "official-plus-static-residual-v1")


def arena_rows(issuer, model_id, start, error):
    """A day of 25–48 h leads with constant error against the same actual load."""
    issued = T0 + timedelta(hours=start)
    q = {tau: 50000 + error for tau in (0.5, 0.9, 0.95, 0.99)}
    targets = [issued + timedelta(hours=h) for h in range(25, 49)]
    forecasts = [Forecast(issuer, model_id, "ERCOT_SYSTEM", issued, t, q).to_record(issued) for t in targets]
    return join(forecasts, {iso(t): 50000 for t in targets})


@pytest.mark.parametrize("overlap", [0, 1, 23])
def test_leaderboard_short_overlap_preserves_other_rows(overlap):
    rows = arena_rows(*REFERENCE, 0, 100) + arena_rows("gert", "m", 0, 50)
    before = arena.leaderboard(rows, "24-48h")
    newcomer = arena_rows("arena:new", "m", 24 - overlap, 0)
    board = arena.leaderboard(rows + newcomer, "24-48h")
    assert board[:-1] == before
    assert board[-1]["issuer"] == "arena:new"
    assert board[-1]["common_targets"] == overlap
    assert board[-1]["rank"] is board[-1]["skill_vs_reference"] is None
    assert board[-1]["mean_quantile_score"] is board[-1]["top_quantile_coverage"] is None


def test_leaderboard_uses_each_entrys_own_reference_hours():
    rows = arena_rows(*REFERENCE, 0, 100) + arena_rows(*REFERENCE, 24, 1000)
    rows += arena_rows("arena:one", "m", 0, 50) + arena_rows("arena:two", "m", 24, 100)
    # Day two has higher absolute loss but greater improvement over its reference.
    # An unpaired third day with missed P99 forecasts must not affect coverage.
    rows += arena_rows("arena:two", "m", 48, -100)
    board = arena.leaderboard(rows, "24-48h")
    assert [r["issuer"] for r in board] == ["arena:two", "arena:one", "gert-baseline"]
    assert [r["rank"] for r in board] == [1, 2, 3]
    assert [r["common_targets"] for r in board] == [24, 24, 48]
    assert [r["mean_quantile_score"] for r in board] == [16.5, 8.25, 90.75]
    assert [r["skill_vs_reference"] for r in board] == pytest.approx([0.9, 0.5, 0.0])
    assert board[0]["top_quantile_coverage"] == 1.0


def test_leaderboard_requires_both_reference_identifiers():
    rows = arena_rows(REFERENCE[0], "sibling", 0, 300) + arena_rows("gert", REFERENCE[1], 0, 100)
    board = arena.leaderboard(rows, "24-48h")
    assert len(board) == 2
    assert all(r["common_targets"] == 0 and r["rank"] is None for r in board)


def test_leaderboard_zero_reference_loss_has_no_skill_or_rank():
    rows = arena_rows(*REFERENCE, 0, 0) + arena_rows("gert", "m", 0, 50)
    board = arena.leaderboard(rows, "24-48h")
    assert len(board) == 2
    assert all(r["common_targets"] == 24 for r in board)
    assert all(r["rank"] is None and r["skill_vs_reference"] is None for r in board)


def test_leaderboard_ranks_before_rounding_display_losses():
    rows = arena_rows(*REFERENCE, 0, 0.02) + arena_rows("gert", "m", 0, 0.01)
    board = arena.leaderboard(rows, "24-48h")
    assert [r["mean_quantile_score"] for r in board] == [0.0, 0.0]
    assert [r["issuer"] for r in board] == ["gert", "gert-baseline"]
    assert [r["skill_vs_reference"] for r in board] == pytest.approx([0.5, 0.0])


def test_leaderboard_requires_four_quantiles_from_both_models():
    reference = arena_rows(*REFERENCE, 0, 100)
    entry = arena_rows("gert", "m", 0, 50)
    # Remove P50 on one reference hour and P99 on a different entry hour.
    board = arena.leaderboard(reference[1:] + entry[:-1], "24-48h")
    assert {r["issuer"]: r["common_targets"] for r in board} == {"gert-baseline": 23, "gert": 22}


def test_published_leaderboard_follows_spec_and_first_observation(tmp_path):
    ledger = Ledger(tmp_path / "ledger")
    spec, _ = gates.load_spec()
    spec["skill_reference"] = {"issuer": "gert-baseline", "model_id": "test-reference"}
    spec_path = tmp_path / "test-spec.json"
    spec_path.write_text(json.dumps(spec))
    spec, digest = gates.load_spec(spec_path)
    targets = [T0 + timedelta(hours=h) for h in range(25, 49)]
    for issuer, model, load in (("gert-baseline", "test-reference", 50100), ("gert", "m", 50050)):
        q = {level: load for level in (0.5, 0.9, 0.95, 0.99)}
        ledger.append_forecasts([Forecast(issuer, model, "ERCOT_SYSTEM", T0, t, q) for t in targets], T0)
    for day, load in [(3, 50000), (4, 60000)]:
        ledger.append_observations([Observation("ERCOT_SYSTEM", t, load, "test") for t in targets],
                                   written_at=T0 + timedelta(days=day))
    public = tmp_path / "public"
    run.score_and_publish(ledger, public, spec, digest, T0 + timedelta(days=5))
    published = json.loads((public / "leaderboard.json").read_text())
    assert published["skill_reference"] == spec["skill_reference"]
    assert published["minimum_paired_hours"] == 24
    row = published["buckets"]["24-48h"][0]
    assert row["issuer"] == "gert" and row["common_targets"] == 24
    assert row["skill_vs_reference"] == pytest.approx(0.5)
    assert row["top_quantile_coverage"] == 1.0
    assert not published["buckets"]["48-96h"]


# -- bulletin --------------------------------------------------------------
def test_bulletin_and_feed(tmp_path):
    adequacy_payload = {"window": {"p_any_below_eea_like_2500": 0.07, "p_any_shortfall": 0.004, "tightest_hour": iso(T0)},
                        "hours": [{"target_time": iso(T0), "margin_p50_mw": 9000, "margin_p01_mw": 1200}]}
    forecast_payload = {"hours": [{"target_time": iso(T0), "official_mw": 70000, "gert_q99": 74000}]}
    note = bulletin.compose(adequacy_payload, forecast_payload, "undecided", T0)
    assert note["level"] == "WATCH"
    bulletin.write(note, tmp_path)
    bulletin.write(note, tmp_path)
    assert len(json.loads((tmp_path / "bulletin-history.json").read_text())) == 1
    assert "<rss" in (tmp_path / "feed.xml").read_text()


def test_bulletin_unavailable_without_margin_hours(tmp_path):
    empty = adequacy.simulate([])
    forecast_payload = {"hours": [{"target_time": iso(T0), "official_mw": 70000}]}
    note = bulletin.compose({"window": empty.window, "hours": empty.hours}, forecast_payload, "undecided", T0)
    assert note["level"] == "UNAVAILABLE"
    assert note["p_any_below_2500"] is None
    assert note["p_any_shortfall"] is None
    assert "could not be computed" in note["text"][1]
    assert "<0.1%" not in " ".join(note["text"])
    bulletin.write(note, tmp_path)
    assert json.loads((tmp_path / "bulletin-history.json").read_text())[-1]["p_any_shortfall"] is None
    assert "<title>UNAVAILABLE" in (tmp_path / "feed.xml").read_text()


# -- full cycle ------------------------------------------------------------
class AdequacyReportDown(FakeFetcher):
    def ercot_latest(self, report):
        if report == ercot_mis.SYSTEM_ADEQUACY:
            raise RuntimeError("system adequacy report unavailable")
        return super().ercot_latest(report)


def _assert_unavailable_published(public: Path) -> None:
    note = json.loads((public / "bulletin.json").read_text())
    assert note["level"] == "UNAVAILABLE"
    assert note["p_any_below_2500"] is None and note["p_any_shortfall"] is None
    assert note["tightest_hour"] is None
    history = json.loads((public / "bulletin-history.json").read_text())
    assert history[-1]["level"] == "UNAVAILABLE" and history[-1]["p_any_shortfall"] is None
    assert "<title>UNAVAILABLE" in (public / "feed.xml").read_text()
    assert "could not be computed" in (public / "bulletin.md").read_text()


def test_cycle_publishes_unavailable_when_adequacy_report_raises(tmp_path):
    data, public = tmp_path / "data", tmp_path / "public"
    trained_layer(data)
    status = run.cycle(data, public, AdequacyReportDown(T0), now=T0, arena_inbox=tmp_path / "none")
    assert any("snapshot adequacy" in line for line in status["this_cycle"]["log"])
    assert status["this_cycle"]["forecasts_written"] > 0
    _assert_unavailable_published(public)


def test_cycle_publishes_unavailable_without_trained_layer(tmp_path):
    data, public = tmp_path / "data", tmp_path / "public"
    status = run.cycle(data, public, FakeFetcher(T0), now=T0, arena_inbox=tmp_path / "none")
    assert status["model"]["trained"] is False
    assert status["this_cycle"]["forecasts_written"] > 0
    _assert_unavailable_published(public)


def run_cli_cycle(tmp_path, monkeypatch, fetcher):
    monkeypatch.setattr(run, "LiveFetcher", lambda: fetcher)
    monkeypatch.setattr(run, "utc_now", lambda: fetcher.now)
    public = tmp_path / "public"
    code = run.main(["cycle", "--data", str(tmp_path), "--public", str(public),
                     "--arena-inbox", str(tmp_path / "none")])
    return code, json.loads((public / "status.json").read_text())["this_cycle"]


def test_source_outage_is_recorded_before_failing_and_resets_on_recovery(tmp_path, monkeypatch):
    class Outage(FakeFetcher):
        def unavailable(self, *args):
            raise TimeoutError("simulated outage")

        ercot_latest = ercot_recent = ensemble = unavailable

    sources = {"official", "actual", "adequacy", "wind", "solar", "weather"}
    for i, expected in enumerate([0, 3, 3]):
        code, result = run_cli_cycle(tmp_path, monkeypatch, Outage(T0 + timedelta(hours=6 * i)))
        assert code == expected
        assert result["source_health"] == {
            name: {"status": "failed", "failing_since": iso(T0), "consecutive_failures": i + 1}
            for name in sources
        }
        records = list(Ledger(tmp_path / "ledger").records(kind="source_health"))
        assert len(records) == i + 1
        assert records[-1]["payload"] == result["source_health"]
        (tmp_path / "public" / "status.json").unlink()  # the ledger carries the streak

    code, result = run_cli_cycle(tmp_path, monkeypatch, FakeFetcher(T0 + timedelta(hours=18)))
    assert code == 0
    assert result["source_health"] == {
        name: {"status": "ok", "failing_since": None, "consecutive_failures": 0}
        for name in sources
    }
    later = T0 + timedelta(days=1)
    code, result = run_cli_cycle(tmp_path, monkeypatch, Outage(later))
    assert code == 0
    assert result["source_health"]["actual"]["failing_since"] == iso(later)
    assert run.main(["verify", "--data", str(tmp_path)]) == 0


@pytest.mark.parametrize("missing", ["official", "actual", "weather"])
def test_empty_source_counts_even_when_bytes_arrived(tmp_path, monkeypatch, missing):
    class EmptyReport(FakeFetcher):
        def ercot_latest(self, report):
            if missing == "official" and report == ercot_mis.LOAD_FORECAST:
                return self._doc(report), zipped(forecast_csv(self.now, 0))
            return super().ercot_latest(report)

        def ercot_recent(self, report, count):
            if missing == "actual":
                return [(self._doc(report), zipped("OperDay,HourEnding,TOTAL,DSTFlag\n"))]
            return super().ercot_recent(report, count)

        def ensemble(self):
            if missing == "weather":
                raw = json.dumps({"hourly": {"time": [iso(self.now)]}}).encode()
                return [open_meteo.RawWeather(raw, {"point": "NORTH"})]
            return super().ensemble()

    for i in range(2):
        code, result = run_cli_cycle(tmp_path, monkeypatch, EmptyReport(T0 + timedelta(hours=6 * i)))
        assert result["snapshots"][missing] > 0
        assert [k for k, v in result["source_health"].items() if v["status"] == "failed"] == [missing]
        assert code == (3 if i and missing != "weather" else 0)


def test_cycle_end_to_end(tmp_path):
    data, public = tmp_path / "data", tmp_path / "public"
    trained_layer(data)
    first = run.cycle(data, public, FakeFetcher(T0), now=T0, arena_inbox=tmp_path / "none")
    assert first["this_cycle"]["forecasts_written"] > 0
    assert first["ledger"]["records_by_kind"]["gate_spec"] == 1
    issuers = {(r["issuer"], r["model_id"]) for r in Ledger(data / "ledger").forecasts()}
    assert run.OFFICIAL in issuers and run.GERT in issuers and run.STATIC in issuers
    for name in ("status.json", "forecast.json", "adequacy.json", "scores.json", "gates.json", "leaderboard.json", "bulletin.json", "feed.xml"):
        assert (public / name).exists(), name

    later = T0 + timedelta(hours=30)
    second = run.cycle(data, public, FakeFetcher(later), now=later, arena_inbox=tmp_path / "none")
    assert second["this_cycle"]["observations_written"] > 0
    assert second["this_cycle"]["tracker_updates"] > 0
    scores = json.loads((public / "scores.json").read_text())["rows"]
    assert any(r["issuer"] == "gert" and r["n"] > 0 for r in scores)
    gate = json.loads((public / "gates.json").read_text())["results"][0]
    assert any(d["n_hours"] == 0 and d["estimate"] is None for d in gate["decisions"])
    for path in public.rglob("*.json"):
        json.loads(path.read_text(), parse_constant=lambda name, path=path: pytest.fail(f"{name} in {path.name}"))
    assert gate["overall"] == "undecided"  # one day of data decides nothing
    assert second["snapshot_integrity_errors"] == []
    assert run.main(["verify", "--data", str(data)]) == 0


def test_published_json_has_null_for_values_that_do_not_exist(tmp_path):
    path = tmp_path / "gates.json"
    run._write(path, {"a": float("nan"), "b": [np.float64("nan"), np.float64(0.5), np.int64(3)], "c": {"d": (float("inf"), 1.5, "NaN")}})
    assert json.loads(path.read_text()) == {"a": None, "b": [None, 0.5, 3], "c": {"d": [None, 1.5, "NaN"]}}


def test_late_scheduled_run_issues_once_per_slot(tmp_path):
    data, public = tmp_path / "data", tmp_path / "public"
    trained_layer(data)
    late = T0 + timedelta(hours=1, minutes=35)  # the 00:00 slot, running late
    first = run.cycle(data, public, FakeFetcher(late), now=late, arena_inbox=tmp_path / "none")
    assert first["this_cycle"]["forecasts_written"] > 0
    records = Ledger(data / "ledger").forecasts()
    assert all(r["issued_at"] == iso(T0 + timedelta(hours=1)) for r in records)
    assert all(r["target_time"] > r["written_at"] for r in records)
    again = T0 + timedelta(hours=3)
    second = run.cycle(data, public, FakeFetcher(again), now=again, arena_inbox=tmp_path / "none")
    assert second["this_cycle"]["forecasts_written"] == 0
    assert run.issue_slot(T0 + timedelta(hours=7)) == T0 + timedelta(hours=6)
