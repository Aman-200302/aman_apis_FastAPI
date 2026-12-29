import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.schemas.portfolio import MarketQuote
from app.services import market_service
from main import app


@pytest.fixture
def client():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_engine)


def _make_series(values: list[float], name: str) -> pd.Series:
    dates = pd.date_range("2026-01-01", periods=len(values), freq="B")
    return pd.Series(values, index=dates, name=name, dtype=float)


def test_analytics_summary_concentration_alerts(client, monkeypatch):
    # Heavily concentrated in TCS.NS / Technology (>20% stock and >35% sector)
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 10, "avg_buy_price": 3800.0, "sector": "Technology"},
    )
    client.post(
        "/portfolio/holdings",
        json={"symbol": "HDFCBANK.NS", "quantity": 5, "avg_buy_price": 1500.0, "sector": "Financials"},
    )

    mock_quotes = {
        "TCS.NS": MarketQuote(symbol="TCS.NS", price=4000.0, sector="Technology"),
        "HDFCBANK.NS": MarketQuote(symbol="HDFCBANK.NS", price=1600.0, sector="Financials"),
    }
    monkeypatch.setattr(market_service, "fetch_stock_quote", lambda s: mock_quotes[s])

    resp = client.get("/analytics/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_holdings"] == 2
    assert data["total_current_value"] == 48000.0
    assert data["holding_weights"][0]["symbol"] == "TCS.NS"
    assert data["holding_weights"][0]["weight_pct"] == pytest.approx(83.33, abs=0.01)

    alert_targets = {a["target"] for a in data["concentration_alerts"]}
    assert "TCS.NS" in alert_targets
    assert "Technology" in alert_targets


def test_risk_metrics_empty_portfolio_returns_400(client):
    resp = client.get("/analytics/risk")
    assert resp.status_code == 400
    assert "no holdings" in resp.json()["detail"].lower()


def test_risk_metrics_invalid_period_returns_400(client):
    resp = client.get("/analytics/risk?period=10y")
    assert resp.status_code == 400
    assert "invalid period" in resp.json()["detail"].lower()


def test_risk_metrics_computation(client, monkeypatch):
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 10, "avg_buy_price": 100.0, "sector": "Technology"},
    )
    client.post(
        "/portfolio/holdings",
        json={"symbol": "SUNPHARMA.NS", "quantity": 10, "avg_buy_price": 100.0, "sector": "Healthcare"},
    )

    # Opposing daily moves create low/negative correlation and smooth portfolio volatility
    tcs_vals = [100.0]
    sun_vals = [100.0]
    moves = [0.01, -0.008, 0.012, -0.005, 0.009, -0.007, 0.011, -0.004] * 10
    for m in moves:
        tcs_vals.append(tcs_vals[-1] * (1.0 + m))
        sun_vals.append(sun_vals[-1] * (1.0 - m * 0.5 + 0.002))

    histories = {
        "TCS.NS": _make_series(tcs_vals, "TCS.NS"),
        "SUNPHARMA.NS": _make_series(sun_vals, "SUNPHARMA.NS"),
    }
    monkeypatch.setattr(market_service, "fetch_price_history", lambda s, _p: histories[s])

    resp = client.get("/analytics/risk?period=1y")
    assert resp.status_code == 200
    data = resp.json()

    assert data["period"] == "1y"
    assert data["observations"] == len(moves)
    assert data["risk_free_rate_pct"] == pytest.approx(6.8, abs=0.01)
    assert data["annualized_volatility_pct"] > 0
    assert data["sharpe_ratio"] is not None
    assert data["max_drawdown_pct"] <= 0
    assert 0 <= data["diversification_score"] <= 100
    assert data["risk_level"] in {"low", "medium", "high"}
    assert data["correlation_matrix"]["TCS.NS"]["TCS.NS"] == pytest.approx(1.0, abs=0.001)
    assert data["correlation_matrix"]["TCS.NS"]["SUNPHARMA.NS"] < 0
    assert "not sebi" in data["disclaimer"].lower()


def test_risk_metrics_single_stock_portfolio(client, monkeypatch):
    client.post(
        "/portfolio/holdings",
        json={"symbol": "INFY.NS", "quantity": 5, "avg_buy_price": 1500.0, "sector": "Technology"},
    )
    vals = [100.0, 102.0, 99.0, 103.0, 101.0, 104.0, 105.0]
    monkeypatch.setattr(
        market_service,
        "fetch_price_history",
        lambda s, _p: _make_series(vals, s),
    )

    resp = client.get("/analytics/risk?period=6mo")
    assert resp.status_code == 200
    data = resp.json()
    assert data["diversification_score"] == 0.0
    assert data["correlation_matrix"] == {"INFY.NS": {"INFY.NS": 1.0}}
    assert len(data["concentration_alerts"]) == 1
    assert "Single-stock portfolio" in data["concentration_alerts"][0]["message"]
    assert np.isfinite(data["annualized_return_pct"])
