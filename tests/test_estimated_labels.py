"""Estimated data stays labelled on /predictions/history and on the CAISO /weather/live fallback."""
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api import routes
from api.app import app
from db.connection import Base, get_db
from services.cache import SimpleCache

client = TestClient(app)


@pytest.fixture
def memory_db(monkeypatch):
    # StaticPool keeps one shared in-memory database, which TestClient's worker thread also uses.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    # Keep the module-level caches from serving values cached by another test.
    monkeypatch.setattr(routes, "weather_cache", SimpleCache())
    monkeypatch.setattr(routes, "predict_cache", SimpleCache())
    yield session_factory
    app.dependency_overrides.pop(get_db, None)


def test_estimated_load_label_survives_predict_and_history(memory_db) -> None:
    # CAISO load is an estimate and no weather fetch is made because features are supplied,
    # so /predict runs predict_risk and writes the row exactly as production does.
    response = client.post(
        "/predict",
        json={
            "region": "CAISO",
            "date": datetime(2026, 1, 2, 12, 0).isoformat(),
            "weather_features": {
                "temperature": 30.0,
                "wind_speed": 10.0,
                "solar_irradiance": 800.0,
            },
        },
    )
    assert response.status_code == 200
    assert response.json()["diagnostics"]["load_data_source"] == "estimated_fallback"

    history = client.get("/predictions/history", params={"region": "CAISO"})
    assert history.status_code == 200
    assert history.json()["predictions"][0]["data_source"] == "estimated_fallback"


def test_caiso_weather_fallback_is_labelled_estimated(memory_db, monkeypatch) -> None:
    # Make the real CAISO adapter hit its Open-Meteo failure path instead of mocking the adapter.
    async def unreachable_open_meteo(self, url, **kwargs):
        raise httpx.ConnectError("open-meteo unreachable")

    monkeypatch.setattr(httpx.AsyncClient, "get", unreachable_open_meteo)

    weather = client.get("/weather/live", params={"region": "CAISO"})
    assert weather.status_code == 200
    assert weather.json().get("data_source") == "estimated_fallback"
