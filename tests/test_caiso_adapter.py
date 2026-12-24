"""CAISO has no live feed: history is unsupported and current load is labelled an estimate."""
import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from api.app import app
from data.caiso import CAISOAdapter

client = TestClient(app)


def test_historical_load_is_reported_as_not_implemented() -> None:
    end = datetime(2026, 1, 2)
    with pytest.raises(NotImplementedError, match="CAISO historical load"):
        asyncio.run(CAISOAdapter().fetch_historical_load("CAISO", end - timedelta(days=1), end))


def test_current_load_endpoint_labels_the_caiso_estimate() -> None:
    response = client.get("/load/current", params={"region": "CAISO"})

    assert response.status_code == 200
    assert response.json()["data_source"] == "estimated_fallback"


def test_prediction_labels_the_caiso_estimate() -> None:
    response = client.post(
        "/predict",
        json={
            "region": "CAISO",
            "date": datetime.now().isoformat(),
            "weather_features": {
                "temperature": 30.0,
                "wind_speed": 10.0,
                "solar_irradiance": 800.0,
            },
        },
    )

    assert response.status_code == 200
    diagnostics = response.json()["diagnostics"]
    assert "real_load_mw" in diagnostics
    assert diagnostics["load_data_source"] == "estimated_fallback"
