import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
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


def _series_from_returns(returns: list[float], name: str, start: float = 100.0) -> pd.Series:
    values = [start]
    for r in returns:
        values.append(values[-1] * (1.0 + r))
    dates = pd.date_range("2026-01-01", periods=len(values), freq="B")
    return pd.Series(values, index=dates, name=name, dtype=float)


def test_recommendations_ranks_diversifying_candidates(client, monkeypatch):
    # User holds only Technology (TCS.NS)
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 10, "avg_buy_price": 100.0, "sector": "Technology"},
    )

    base_moves = [0.012, -0.009, 0.014, -0.007, 0.010, -0.008, 0.011, -0.006] * 12
    # INFY moves identically to TCS (same sector, correlation ~1)
    # SUNPHARMA moves inversely with positive drift (new sector, negative corr, strong Sharpe)
    # LIQUIDBEES is ultra low volatility steady return
    histories = {
        "TCS.NS": _series_from_returns(base_moves, "TCS.NS"),
        "INFY.NS": _series_from_returns(base_moves, "INFY.NS"),
        "SUNPHARMA.NS": _series_from_returns([-m * 0.6 + 0.0012 for m in base_moves], "SUNPHARMA.NS"),
        "LIQUIDBEES.NS": _series_from_returns([0.00027] * len(base_moves), "LIQUIDBEES.NS"),
        "GOLDBEES.NS": _series_from_returns([m * 0.1 + 0.0005 for m in base_moves], "GOLDBEES.NS"),
    }

    def mock_history(sym: str, _period: str):
        if sym in histories:
            return histories[sym]
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Not in mock")

    monkeypatch.setattr(market_service, "fetch_price_history", mock_history)

    resp = client.get("/recommendations?period=1y&limit=3&risk_profile=medium")
    assert resp.status_code == 200
    data = resp.json()

    assert data["risk_profile"] == "medium"
    symbols = [s["symbol"] for s in data["suggestions"]]
    # Already-held TCS.NS must not be suggested
    assert "TCS.NS" not in symbols
    assert len(symbols) == 3
    # SUNPHARMA.NS should rank above correlated same-sector INFY.NS
    assert symbols[0] == "SUNPHARMA.NS"
    assert any("new sector" in r.lower() for r in data["suggestions"][0]["reasons"])
    assert "not sebi" in data["disclaimer"].lower()


def test_recommendations_validation_errors(client):
    assert client.get("/recommendations?period=5y").status_code == 400
    assert client.get("/recommendations?risk_profile=extreme").status_code == 400


def test_rebalance_requires_two_holdings(client):
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 10, "avg_buy_price": 100.0, "sector": "Technology"},
    )
    resp = client.post("/recommendations/rebalance", json={"strategy": "min_variance"})
    assert resp.status_code == 400
    assert "at least 2 holdings" in resp.json()["detail"].lower()


def test_rebalance_min_variance_and_max_sharpe(client, monkeypatch):
    # Heavily overweight volatile stock (TCS.NS)
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 90, "avg_buy_price": 100.0, "sector": "Technology"},
    )
    client.post(
        "/portfolio/holdings",
        json={"symbol": "SUNPHARMA.NS", "quantity": 10, "avg_buy_price": 100.0, "sector": "Healthcare"},
    )

    moves = [0.025, -0.020, 0.030, -0.018, 0.022, -0.019, 0.028, -0.015] * 12
    histories = {
        "TCS.NS": _series_from_returns(moves, "TCS.NS"),
        "SUNPHARMA.NS": _series_from_returns([-m * 0.25 + 0.001 for m in moves], "SUNPHARMA.NS"),
    }
    monkeypatch.setattr(market_service, "fetch_price_history", lambda s, _p: histories[s])

    min_var_resp = client.post(
        "/recommendations/rebalance",
        json={"strategy": "min_variance", "period": "1y", "max_weight_pct": 80.0},
    )
    assert min_var_resp.status_code == 200
    mv = min_var_resp.json()
    assert mv["projected_annualized_volatility_pct"] <= mv["current_annualized_volatility_pct"]
    assert sum(a["target_weight_pct"] for a in mv["allocations"]) == pytest.approx(100.0, abs=0.2)
    actions = {a["symbol"]: a["action"] for a in mv["allocations"]}
    assert actions["TCS.NS"] == "SELL"
    assert actions["SUNPHARMA.NS"] == "BUY"

    sharpe_resp = client.post(
        "/recommendations/rebalance",
        json={"strategy": "max_sharpe", "period": "1y", "max_weight_pct": 80.0},
    )
    assert sharpe_resp.status_code == 200
    ms = sharpe_resp.json()
    assert ms["projected_sharpe_ratio"] >= ms["current_sharpe_ratio"]
    assert sum(a["target_weight_pct"] for a in ms["allocations"]) == pytest.approx(100.0, abs=0.2)
