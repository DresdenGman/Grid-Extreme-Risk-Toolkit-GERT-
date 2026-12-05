"""The serving gate must re-check stored metrics, not trust the status label."""

import json
import pickle
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.routes as routes
from api.app import app
from api.config import config
from models.promotion_gate import coverage_gate_failure
from models.real_adapter import RealModelAdapter

client = TestClient(app)

METADATA = {
    "artifact_schema_version": "1.0",
    "model_name": "gate_test_model",
    "model_version": "0.0.1-gate-test",
    "model_type": "sklearn_quantile_bundle",
    "created_at": "2026-07-27T00:00:00Z",
    "training_period": {"start": "2026-01-01", "end": "2026-06-30"},
    "forecast_contract": {
        "forecast_origin": "request_time",
        "target_horizon_hours": 1,
        "target_variable": "grid_load_mw",
    },
    "feature_names": ["temperature", "wind_speed", "solar_irradiance"],
    "feature_units": {
        "temperature": "degC", "wind_speed": "m/s", "solar_irradiance": "W/m2",
    },
    "quantiles": [0.5, 0.9, 0.95, 0.99],
    "supported_regions": ["ERCOT_NORTH"],
    "training_data": {"source": "TEST", "provenance": "TEST"},
    "runtime": {"python_version": "3.11", "scikit_learn_version": "1.7"},
    "validation_status": "validated_production",
}

PASSING_COVERAGE = {"q50": 0.52, "q90": 0.88, "q95": 0.93, "q99": 0.98}
# Same coverage values as the published v1.4 frozen-window evaluation.
FAILING_COVERAGE = {"q50": 0.520833, "q90": 0.864583, "q95": 0.90625, "q99": 0.958333}


class _Bundle:
    def predict_quantiles(self, X):
        return {"q50": 1.0, "q90": 2.0, "q95": 3.0, "q99": 4.0}


def _write_artifact(path: Path, coverage, status="validated_production") -> Path:
    metadata = {**METADATA, "validation_status": status}
    metrics = {
        "evaluation_period": {"start": "2026-08-21", "end": "2026-08-24"},
        "sample_count": 96,
        "pinball_loss": {"q50": 10, "q90": 20, "q95": 30, "q99": 40},
        "empirical_coverage": coverage,
        "wis": None,
        "quantile_crossing_rate": 0.0,
    }
    (path / "metadata.json").write_text(json.dumps(metadata))
    (path / "metrics.json").write_text(json.dumps(metrics))
    (path / "model.joblib").write_bytes(pickle.dumps(_Bundle()))
    return path


def _write_backtest_evidence(path: Path, coverage) -> None:
    (path / "backtest_sample.json").write_text(
        json.dumps([{"hour": 0, "actual_load": 1.0, "baseline_p99": 2.0, "gert_p99": 3.0}])
    )
    block = {
        "empirical_coverage": coverage,
        "pinball_loss": {"q50": 1.0, "q90": 1.0, "q95": 1.0, "q99": 1.0},
    }
    (path / "evaluation_report.json").write_text(
        json.dumps({"model": block, "baseline": block})
    )


def test_gate_function_thresholds() -> None:
    assert coverage_gate_failure(PASSING_COVERAGE, 96) is None
    reason = coverage_gate_failure(FAILING_COVERAGE, 96)
    assert reason is not None
    assert "q90" in reason and "q95" in reason and "q99" in reason
    assert "q50" not in reason
    assert coverage_gate_failure({}, 96) is not None
    assert coverage_gate_failure({**PASSING_COVERAGE, "q99": None}, 96) is not None
    assert coverage_gate_failure(PASSING_COVERAGE, 0) is not None
    # Exactly at the tolerance passes.
    assert coverage_gate_failure({**PASSING_COVERAGE, "q90": 0.87}, 96) is None


def test_label_only_artifact_with_failing_metrics_is_refused(tmp_path, monkeypatch) -> None:
    _write_artifact(tmp_path, FAILING_COVERAGE)
    _write_backtest_evidence(tmp_path, FAILING_COVERAGE)
    adapter = RealModelAdapter(artifact_dir=str(tmp_path))
    assert adapter.validation_status == "validated_production"
    assert adapter.production_gate_failure() is not None

    monkeypatch.setattr(routes, "model_service", adapter)
    monkeypatch.setattr(config, "_app_env", "production")

    backtest = client.get("/backtest")
    assert backtest.status_code == 503
    assert "calibration gate" in backtest.json()["detail"]

    predict = client.post(
        "/predict",
        json={
            "region": "ERCOT_NORTH",
            "date": "2026-08-30T12:00:00Z",
            "weather_features": {
                "temperature": 31.0, "wind_speed": 8.0, "solar_irradiance": 650.0,
            },
        },
    )
    assert predict.status_code == 503
    assert "calibration gate" in predict.json()["detail"]

    status = client.get("/status").json()
    assert status["model_status"] == "provisional_candidate"
    assert status["capabilities"]["probabilistic_prediction"] is False


def test_label_with_missing_metrics_is_refused(tmp_path, monkeypatch) -> None:
    # The loader requires the keys but allows null values.
    _write_artifact(tmp_path, {"q50": None, "q90": None, "q95": None, "q99": None})
    adapter = RealModelAdapter(artifact_dir=str(tmp_path))
    monkeypatch.setattr(routes, "model_service", adapter)

    response = client.get("/backtest")
    assert response.status_code == 503
    assert "empirical coverage" in response.json()["detail"]


def test_passing_metrics_without_label_is_refused(tmp_path, monkeypatch) -> None:
    _write_artifact(tmp_path, PASSING_COVERAGE, status="provisional_candidate")
    _write_backtest_evidence(tmp_path, PASSING_COVERAGE)
    adapter = RealModelAdapter(artifact_dir=str(tmp_path))
    monkeypatch.setattr(routes, "model_service", adapter)

    response = client.get("/backtest")
    assert response.status_code == 503
    assert "provisional_candidate" in response.json()["detail"]


def test_label_with_passing_metrics_is_served(tmp_path, monkeypatch) -> None:
    _write_artifact(tmp_path, PASSING_COVERAGE)
    _write_backtest_evidence(tmp_path, PASSING_COVERAGE)
    adapter = RealModelAdapter(artifact_dir=str(tmp_path))
    assert adapter.production_gate_failure() is None

    monkeypatch.setattr(routes, "model_service", adapter)
    monkeypatch.setattr(config, "_app_env", "production")

    response = client.get("/backtest")
    assert response.status_code == 200
    assert len(response.json()["calibration_curve"]) == 4

    status = client.get("/status").json()
    assert status["model_status"] == "validated_production"
    assert status["capabilities"]["probabilistic_prediction"] is True
