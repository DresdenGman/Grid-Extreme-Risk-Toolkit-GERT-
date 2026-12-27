import asyncio
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from alerts.config import AlertConfig
from alerts.manager import AlertManager
from domain.types import RiskLevel


class FakeChannel:
    async def send(self, **kwargs):
        return True


@pytest.fixture
def manager():
    manager = AlertManager(AlertConfig())
    manager.channels = [FakeChannel()]
    return manager


def send(manager, level, score, region="ERCOT_SYSTEM"):
    return asyncio.run(manager.send_alert(level, score, region, 66000, 65000, -1000))


@pytest.mark.parametrize("level, score", [
    (RiskLevel.MODERATE, 40),
    (RiskLevel.HIGH, 75),
    (RiskLevel.EXTREME, 90),
])
def test_default_alert_thresholds(manager, monkeypatch, level, score):
    monkeypatch.delenv(f"ALERT_{level.value}_THRESHOLD", raising=False)
    assert send(manager, RiskLevel.LOW, 39) == {}
    assert send(manager, level, score) == {"FakeChannel": True}
    assert AlertConfig.from_env().should_alert(level, score)
    monkeypatch.setenv(f"ALERT_{level.value}_THRESHOLD", str(score + 1))
    assert not AlertConfig.from_env().should_alert(level, score)


def test_alert_interval_is_per_region(manager):
    assert send(manager, RiskLevel.EXTREME, 100) == {"FakeChannel": True}
    assert send(manager, RiskLevel.EXTREME, 100, "PJM") == {"FakeChannel": True}
    assert send(manager, RiskLevel.EXTREME, 100) == {}


def test_escalation_bypasses_interval(manager):
    manager.config.high_threshold = 75
    assert send(manager, RiskLevel.HIGH, 80) == {"FakeChannel": True}
    assert send(manager, RiskLevel.EXTREME, 100) == {"FakeChannel": True}
    assert send(manager, RiskLevel.HIGH, 80) == {}


def test_repeat_at_configured_interval(manager):
    manager.config.min_alert_interval_minutes = 20
    start = datetime(2026, 1, 1)
    with patch("alerts.manager.datetime") as clock:
        clock.now.return_value = start
        assert send(manager, RiskLevel.EXTREME, 100) == {"FakeChannel": True}
        clock.now.return_value = start + timedelta(minutes=19)
        assert send(manager, RiskLevel.EXTREME, 100) == {}
        clock.now.return_value = start + timedelta(minutes=20)
        assert send(manager, RiskLevel.EXTREME, 100) == {"FakeChannel": True}
