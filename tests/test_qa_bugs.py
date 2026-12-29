"""QA bug-reproduction tests generated using the fastapi-qa-bug-hunter skill."""

import math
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


def test_bug_floating_point_full_sell_leaves_no_zombie_holding(client):
    """BUG #1: Buying 0.1 + 0.2 and selling 0.3 must cleanly remove the holding (no IEEE-754 zombie)."""
    client.post(
        "/portfolio/transactions",
        json={"symbol": "TCS.NS", "type": "BUY", "quantity": 0.1, "price": 3800.0},
    )
    client.post(
        "/portfolio/transactions",
        json={"symbol": "TCS.NS", "type": "BUY", "quantity": 0.2, "price": 3800.0},
    )
    sell_resp = client.post(
        "/portfolio/transactions",
        json={"symbol": "TCS.NS", "type": "SELL", "quantity": 0.3, "price": 3900.0},
    )
    assert sell_resp.status_code == 201
    # Buggy code leaves a zombie holding with quantity ~5.55e-17 instead of []
    assert client.get("/portfolio/holdings").json() == []


def test_bug_sector_casing_and_whitespace_normalization(client, monkeypatch):
    """BUG #2: ' technology ' and 'Technology' should merge into one normalized sector."""
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 1, "avg_buy_price": 100.0, "sector": "  technology  "},
    )
    client.post(
        "/portfolio/holdings",
        json={"symbol": "INFY.NS", "quantity": 1, "avg_buy_price": 100.0, "sector": "Technology"},
    )
    mock_quotes = {
        "TCS.NS": MarketQuote(symbol="TCS.NS", price=100.0, sector="Technology"),
        "INFY.NS": MarketQuote(symbol="INFY.NS", price=100.0, sector="Technology"),
    }
    monkeypatch.setattr(market_service, "fetch_stock_quote", lambda s: mock_quotes[s])

    summary = client.get("/portfolio/summary").json()
    assert list(summary["sector_allocation"].keys()) == ["Technology"]
    assert summary["sector_allocation"]["Technology"] == pytest.approx(100.0, abs=0.01)


def test_bug_risk_metrics_handles_zero_price_without_inf(client, monkeypatch):
    """BUG #3: Zero close price in history must not produce inf/NaN JSON crash in risk metrics."""
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 10, "avg_buy_price": 100.0, "sector": "Technology"},
    )
    dates = pd.date_range("2026-01-01", periods=5, freq="B")
    # Contains a 0.0 price which triggers pct_change -> inf
    bad_series = pd.Series([100.0, 0.0, 50.0, 55.0, 60.0], index=dates, name="TCS.NS")
    monkeypatch.setattr(market_service, "fetch_price_history", lambda s, _p: bad_series)

    resp = client.get("/analytics/risk?period=1y")
    assert resp.status_code in (200, 400)
    if resp.status_code == 200:
        data = resp.json()
        assert math.isfinite(data["annualized_return_pct"])
        assert math.isfinite(data["annualized_volatility_pct"])
        assert math.isfinite(data["max_drawdown_pct"])


def test_bug_cors_headers_present(client):
    """BUG #4: Frontend requests require CORS headers on API responses."""
    resp = client.options(
        "/portfolio/holdings",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.status_code == 200
    assert "access-control-allow-origin" in resp.headers


def test_bug_recommendations_limit_validation_and_empty_portfolio(client, monkeypatch):
    """Edge case: empty portfolio recommendations must still work cleanly and honor limit."""
    dates = pd.date_range("2026-01-01", periods=10, freq="B")
    series = pd.Series([100, 101, 100.5, 102, 103, 102.5, 104, 105, 104.5, 106], index=dates, dtype=float)
    monkeypatch.setattr(market_service, "fetch_price_history", lambda s, _p: series.rename(s))

    resp = client.get("/recommendations?limit=2")
    assert resp.status_code == 200
    assert len(resp.json()["suggestions"]) <= 2

    # Out-of-range limit must return 422
    assert client.get("/recommendations?limit=0").status_code == 422
    assert client.get("/recommendations?limit=99").status_code == 422


def test_frontend_ui_served_at_ui(client):
    resp = client.get("/ui/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "Aman's Portfolio" in resp.text
    assert client.get("/ui/styles.css").status_code == 200
    assert client.get("/ui/app.js").status_code == 200

