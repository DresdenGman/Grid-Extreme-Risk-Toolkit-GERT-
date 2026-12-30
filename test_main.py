import asyncio
import pytest
import os
from fastapi.testclient import TestClient
from datetime import datetime
from api.app import app
from api.schemas import WeatherFeatures, PredictRequest
from domain.types import RiskLevel
from features.weather import WeatherFeatureBuilder
from models.factory import get_model_service
from models.quantiles import enforce_quantile_monotonicity
from models.stub import QuantileModelStub
from risk.scoring import RiskScorer
from bulletin.context import build_bulletin_context
from services.scenario_service import ScenarioComparator
from services.region import get_region_capacity

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_ercot_shared_token():
    """Drop any cached ERCOT token before and after each test.

    The cache is process-wide. Leaving it set would let one test's token
    satisfy the next test, and a failed assertion could print that value.
    """
    from data.ercot import ERCOTAdapter

    ERCOTAdapter._shared_id_token = None
    ERCOTAdapter._shared_token_expires_at = None
    yield
    ERCOTAdapter._shared_id_token = None
    ERCOTAdapter._shared_token_expires_at = None

# ==========================
# Unit Tests: Model Logic
# ==========================

def test_stub_monotonicity():
    """Ensure stub maintains q99 >= q95 >= q90 >= q50"""
    model = QuantileModelStub()
    features = WeatherFeatures(temperature=35, wind_speed=20, solar_irradiance=500)
    res = model.predict(features)
    assert res["q99"] >= res["q95"] >= res["q90"] >= res["q50"]


def test_risk_logic():
    """Test the decision rule engine boundaries (business rule)"""
    scorer = RiskScorer()

    # Safe scenario (large margin -> LOW and 0)
    res = scorer.score(p99_load_mw=40000, capacity_mw=50000)
    assert res.level == RiskLevel.LOW
    assert res.score == 0.0

    # Dangerous scenario (margin <= 0 -> EXTREME and 100)
    res_danger = scorer.score(p99_load_mw=51000, capacity_mw=50000)
    assert res_danger.level == RiskLevel.EXTREME
    assert res_danger.score == 100.0

    # Boundary checks
    # score = 90 -> EXTREME
    res90 = scorer.score(p99_load_mw=49500, capacity_mw=50000)  # margin=500 => 90
    assert res90.level == RiskLevel.EXTREME
    # score = 75 -> HIGH
    res75 = scorer.score(p99_load_mw=48750, capacity_mw=50000)  # margin=1250 => 75
    assert res75.level == RiskLevel.HIGH
    # score = 40 -> MODERATE
    res40 = scorer.score(p99_load_mw=47000, capacity_mw=50000)  # margin=3000 => 40
    assert res40.level == RiskLevel.MODERATE

# ==========================
# Unit Tests: Feature & Quantile utilities
# ==========================

def test_feature_engineering_extreme_temp_amplifies_base_load():
    builder = WeatherFeatureBuilder()
    mild = WeatherFeatures(temperature=20, wind_speed=5, solar_irradiance=500)
    extreme = WeatherFeatures(temperature=35, wind_speed=5, solar_irradiance=500)
    mild_f = builder.build(mild)
    extreme_f = builder.build(extreme)
    assert extreme_f.base_load_mw > mild_f.base_load_mw


def test_quantile_monotonicity_enforcement():
    fixed = enforce_quantile_monotonicity({"q50": 10, "q90": 5, "q95": 9, "q99": 7})
    assert fixed["q99"] >= fixed["q95"] >= fixed["q90"] >= fixed["q50"]


def test_scenario_comparator_delta_and_shortfall():
    comp = ScenarioComparator()
    capacity = get_region_capacity("ERCOT_NORTH")
    baseline = {
        "timestamp": datetime.now().isoformat(),
        "q50_load_mw": 40000,
        "q90_load_mw": 42000,
        "q95_load_mw": 43000,
        "q99_load_mw": 44000,
        "risk_level": "LOW",
        "risk_score": 10.0,
        "financial": None,
        "diagnostics": {"capacity_used": capacity},
    }
    scenario = dict(baseline)
    scenario["risk_score"] = 55.5
    scenario["q99_load_mw"] = capacity + 1000

    from api.schemas import PredictionOut
    b = PredictionOut(**baseline)
    s = PredictionOut(**scenario)
    out = comp.compare(b, s, capacity_mw=capacity)
    assert out.risk_delta == round(55.5 - 10.0, 1)
    assert out.reserve_shortfall_mw == 1000.0


def test_bulletin_context_has_required_fields():
    ctx = build_bulletin_context()
    for k in ["issued_at", "hours", "p50", "p99", "capacity", "risk_level", "max_risk_score", "risk_color", "templates"]:
        assert k in ctx

# ==========================
# Integration Tests: Backend Switching
# ==========================

def test_factory_default_stub(monkeypatch):
    """Test that unset MODEL_BACKEND returns Stub."""
    monkeypatch.delenv("MODEL_BACKEND", raising=False)
    service = get_model_service()
    assert isinstance(service, QuantileModelStub)


def test_factory_stub_explicit(monkeypatch):
    """Test that MODEL_BACKEND=stub returns Stub."""
    monkeypatch.setenv("MODEL_BACKEND", "stub")
    service = get_model_service()
    assert isinstance(service, QuantileModelStub)


def test_factory_real_missing_dir_raises(monkeypatch):
    """Test that MODEL_BACKEND=real without MODEL_ARTIFACT_DIR raises explicit error."""
    monkeypatch.setenv("MODEL_BACKEND", "real")
    monkeypatch.delenv("MODEL_ARTIFACT_DIR", raising=False)
    with pytest.raises(RuntimeError) as exc_info:
        get_model_service()
    assert "MODEL_ARTIFACT_DIR" in str(exc_info.value)


def test_factory_unknown_raises(monkeypatch):
    """Test that unknown backend raises configuration error."""
    monkeypatch.setenv("MODEL_BACKEND", "typo_backend")
    with pytest.raises(RuntimeError) as exc_info:
        get_model_service()
    assert "Unsupported" in str(exc_info.value)

# ==========================
# API Integration Tests
# ==========================

def test_api_predict_flow():
    """Test the full API flow with valid region."""
    payload = {
        "region": "ERCOT_NORTH",
        "date": datetime.now().isoformat(),
        "weather_features": {
            "temperature": 30.0,
            "wind_speed": 10.0,
            "solar_irradiance": 800.0
        }
    }
    response = client.post("/predict", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "q99_load_mw" in data
    assert "risk_score" in data
    assert data["diagnostics"]["backend_type"] == "stub"
    assert data["diagnostics"]["load_data_source"] in {
        "official_live",
        "live_load_unavailable",
    }
    if data["diagnostics"]["load_data_source"] != "official_live":
        assert "real_load_mw" not in data["diagnostics"]


def test_health_reports_app_env():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["env"] in {"development", "test", "production"}


def test_ercot_load_parser_accepts_field_value_rows():
    """NP6-346-CD field/value report rows must normalize to system MW."""
    from data.ercot import ERCOTAdapter

    payload = {
        "fields": [{"name": "operatingDay"}, {"name": "total"}],
        "data": [["2026-08-02", "71234.5"]],
    }
    assert ERCOTAdapter._latest_total_mw(payload) == 71234.5


def test_ercot_load_parser_picks_newest_hour_regardless_of_row_order():
    """The load must come from the newest operating hour, not the first row."""
    from data.ercot import ERCOTAdapter

    rows = [
        {"operatingDay": "2026-12-22", "hourEnding": f"{hour:02d}:00", "total": 40000 + 1000 * hour}
        for hour in range(1, 25)
    ]
    assert ERCOTAdapter._latest_total_mw({"data": rows}) == 64000.0
    assert ERCOTAdapter._latest_total_mw({"data": list(reversed(rows))}) == 64000.0


def test_ercot_load_parser_reads_us_dates_and_shuffled_rows():
    """ERCOT's MM/DD/YYYY days and a shuffled order must pick the same newest hour."""
    import random
    from datetime import date

    from data.ercot import ERCOTAdapter

    rows = []
    for day in (21, 22):
        for hour in range(1, 25):
            rows.append(
                {
                    "operatingDay": f"12/{day}/2026",
                    "hourEnding": f"{hour:02d}:00",
                    "total": 30000 + 100 * day + 10 * hour,
                }
            )
    shuffled = list(rows)
    random.Random(7).shuffle(shuffled)
    for ordered in (rows, list(reversed(rows)), shuffled):
        total, key = ERCOTAdapter._latest_total_observation({"data": ordered})
        assert total == 30000 + 100 * 22 + 240
        assert key == (date(2026, 12, 22), 24, 0)


def test_ercot_load_parser_orders_november_repeated_hour():
    """On fall-back day the dstFlag N pass is the later hour and ends at CST."""
    from datetime import datetime, timezone

    from data.ercot import ERCOTAdapter

    rows = [
        {"operatingDay": "11/01/2026", "hourEnding": "01:00", "dstFlag": "Y", "total": 50000},
        {"operatingDay": "11/01/2026", "hourEnding": "01:00", "dstFlag": "N", "total": 49000},
        {"operatingDay": "11/01/2026", "hourEnding": "02:00", "dstFlag": "N", "total": 48000},
    ]
    for ordered in (rows, list(reversed(rows))):
        total, key = ERCOTAdapter._latest_total_observation({"data": ordered})
        assert total == 48000
        assert ERCOTAdapter._hour_ending_utc(key) == datetime(2026, 11, 1, 8, tzinfo=timezone.utc)
    repeated = ERCOTAdapter._latest_total_observation({"data": rows[:2]})
    assert repeated[0] == 49000
    assert ERCOTAdapter._hour_ending_utc(repeated[1]) == datetime(
        2026, 11, 1, 7, tzinfo=timezone.utc
    )


def test_ercot_load_timestamp_is_the_operating_hour_end():
    from datetime import datetime, timezone

    from data.ercot import ERCOTAdapter

    total, key = ERCOTAdapter._latest_total_observation(
        {"data": [{"operatingDay": "12/22/2026", "hourEnding": "24:00", "total": 61000}]}
    )
    assert total == 61000
    assert ERCOTAdapter._hour_ending_utc(key) == datetime(2026, 12, 23, 6, tzinfo=timezone.utc)


def test_ercot_load_parser_prefers_keyed_rows_over_unkeyed_rows():
    from data.ercot import ERCOTAdapter

    mixed = {
        "data": [
            {"total": 1000},
            {"operatingDay": "2026-12-22", "hourEnding": "01:00", "total": 5000},
        ]
    }
    assert ERCOTAdapter._latest_total_mw(mixed) == 5000
    assert ERCOTAdapter._latest_total_mw({"data": [{"total": 1000}, {"total": 2000}]}) == 1000


def test_ercot_capacity_uses_the_load_hour_only():
    from datetime import date

    from data.ercot import ERCOTAdapter

    payload = {
        "data": [
            {"deliveryDate": "12/22/2026", "hourEnding": "23:00", "availCapGen": 90000},
            {"deliveryDate": "12/22/2026", "hourEnding": "24:00", "availCapGen": 84321},
        ]
    }
    hour = (date(2026, 12, 22), 24)
    assert ERCOTAdapter._latest_available_generation_mw(payload, hour) == 84321.0
    try:
        ERCOTAdapter._latest_available_generation_mw(payload, (date(2026, 12, 21), 24))
    except ValueError:
        pass
    else:
        raise AssertionError("capacity from a different hour was used")


def test_ercot_load_parser_rejects_missing_total():
    from data.ercot import ERCOTAdapter

    with pytest.raises(ValueError, match="positive total"):
        ERCOTAdapter._latest_total_mw({"data": [{"north": 1000}]})


def test_ercot_adequacy_parser_reads_available_generation_capacity():
    from data.ercot import ERCOTAdapter

    payload = {"data": [{"availCapGen": "84321.0", "capREGUP": "1000"}]}
    assert ERCOTAdapter._latest_available_generation_mw(payload) == 84321.0


def test_ercot_token_is_cached(monkeypatch):
    """A valid ERCOT token should not trigger repeated authentication requests."""
    from data.ercot import ERCOTAdapter

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"id_token": "test-token", "expires_in": 3600}

    class FakeClient:
        def __init__(self):
            self.calls = 0

        async def post(self, *args, **kwargs):
            self.calls += 1
            return FakeResponse()

    monkeypatch.setenv("ERCOT_API_USERNAME", "test@example.com")
    monkeypatch.setenv("ERCOT_API_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("ERCOT_API_SUBSCRIPTION_KEY", "not-a-real-key")
    adapter = ERCOTAdapter()
    client = FakeClient()

    async def fetch_twice():
        return await adapter._get_id_token(client), await adapter._get_id_token(client)

    assert asyncio.run(fetch_twice()) == ("test-token", "test-token")
    assert client.calls == 1


def test_ercot_missing_credentials_returns_503(monkeypatch):
    for key in ("ERCOT_API_USERNAME", "ERCOT_API_PASSWORD", "ERCOT_API_SUBSCRIPTION_KEY"):
        monkeypatch.delenv(key, raising=False)
    response = client.get("/load/current", params={"region": "ERCOT_NORTH"})
    assert response.status_code == 503
    body = response.json()
    assert body["error"] == "live_load_unavailable"
    assert "unavailable" in body["detail"].lower()
    assert "current_load_mw" not in body


class _StubLoadAdapter:
    def __init__(self, load):
        self._load = load

    async def fetch_current_load(self, region):
        return self._load


def _stub_load_response(monkeypatch, capacity_source, capacity_mw):
    from datetime import timezone

    import api.routes as routes
    from data.base import GridLoadData

    hour_end = datetime(2026, 11, 10, 16, 0, tzinfo=timezone.utc)
    load = GridLoadData(
        current_load_mw=41000.0,
        capacity_mw=capacity_mw,
        timestamp=hour_end,
        region="ERCOT_NORTH",
        source="official_live",
        capacity_source=capacity_source,
        capacity_basis="test capacity basis",
    )
    monkeypatch.setattr(routes, "get_data_adapter", lambda region: _StubLoadAdapter(load))
    response = client.get("/load/current", params={"region": "ERCOT_NORTH"})
    assert response.status_code == 200
    return response.json(), hour_end.isoformat()


def test_load_route_withholds_utilization_without_same_hour_capacity(monkeypatch):
    body, hour_end = _stub_load_response(monkeypatch, "configured_reference", 65000.0)
    assert body["utilization_percent"] is None
    assert body["capacity_source"] == "configured_reference"
    assert body["operating_hour_end"] == hour_end
    assert body["capacity_operating_hour_end"] is None


def test_load_route_reports_utilization_and_capacity_hour_for_official_capacity(monkeypatch):
    body, hour_end = _stub_load_response(monkeypatch, "official_adequacy", 65000.0)
    assert body["utilization_percent"] == pytest.approx(41000.0 / 65000.0 * 100)
    assert body["operating_hour_end"] == hour_end
    assert body["capacity_operating_hour_end"] == hour_end


def test_api_predict_rejects_invalid_region():
    """Test that invalid region returns 422 with supported regions listed."""
    payload = {
        "region": "TEST_REGION",
        "date": datetime.now().isoformat(),
        "weather_features": {
            "temperature": 30.0,
            "wind_speed": 10.0,
            "solar_irradiance": 800.0
        }
    }
    response = client.post("/predict", json=payload)
    assert response.status_code == 422
    data = response.json()
    assert "TEST_REGION" in str(data)
    assert "ERCOT_NORTH" in str(data)
