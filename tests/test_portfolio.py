import pytest
from fastapi import HTTPException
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


def test_normalize_indian_symbol():
    assert market_service.normalize_indian_symbol("tcs") == "TCS.NS"
    assert market_service.normalize_indian_symbol(" RELIANCE.NS ") == "RELIANCE.NS"
    assert market_service.normalize_indian_symbol("infy.bo") == "INFY.BO"
    with pytest.raises(HTTPException) as exc_info:
        market_service.normalize_indian_symbol("   ")
    assert exc_info.value.status_code == 400


def test_holdings_crud(client):
    # Create holding without suffix -> auto-normalized to .NS
    create_resp = client.post(
        "/portfolio/holdings",
        json={"symbol": "tcs", "quantity": 10, "avg_buy_price": 3800.0, "sector": "Technology"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["symbol"] == "TCS.NS"
    assert created["quantity"] == 10

    # Duplicate holding should return 409
    dup_resp = client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 2, "avg_buy_price": 3900.0},
    )
    assert dup_resp.status_code == 409

    # List holdings
    list_resp = client.get("/portfolio/holdings")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    # Update holding
    update_resp = client.put(
        "/portfolio/holdings/tcs",
        json={"quantity": 15, "avg_buy_price": 3850.0},
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["quantity"] == 15
    assert update_resp.json()["avg_buy_price"] == 3850.0

    # Delete holding
    del_resp = client.delete("/portfolio/holdings/TCS.NS")
    assert del_resp.status_code == 204
    assert client.get("/portfolio/holdings").json() == []

    # Deleting missing holding returns 404
    assert client.delete("/portfolio/holdings/TCS.NS").status_code == 404


def test_transactions_weighted_average_and_sell(client):
    # First BUY creates holding
    r1 = client.post(
        "/portfolio/transactions",
        json={"symbol": "infy", "type": "BUY", "quantity": 10, "price": 1500.0, "sector": "Technology"},
    )
    assert r1.status_code == 201

    # Second BUY updates weighted average price: (10*1500 + 10*1700) / 20 = 1600
    r2 = client.post(
        "/portfolio/transactions",
        json={"symbol": "INFY.NS", "type": "BUY", "quantity": 10, "price": 1700.0},
    )
    assert r2.status_code == 201

    holdings = client.get("/portfolio/holdings").json()
    assert len(holdings) == 1
    assert holdings[0]["quantity"] == 20
    assert holdings[0]["avg_buy_price"] == 1600.0

    # Selling more than available fails
    bad_sell = client.post(
        "/portfolio/transactions",
        json={"symbol": "INFY.NS", "type": "SELL", "quantity": 25, "price": 1800.0},
    )
    assert bad_sell.status_code == 400

    # Partial SELL reduces quantity
    r3 = client.post(
        "/portfolio/transactions",
        json={"symbol": "INFY.NS", "type": "SELL", "quantity": 5, "price": 1800.0},
    )
    assert r3.status_code == 201
    assert client.get("/portfolio/holdings").json()[0]["quantity"] == 15

    # Full SELL removes holding
    r4 = client.post(
        "/portfolio/transactions",
        json={"symbol": "INFY.NS", "type": "SELL", "quantity": 15, "price": 1850.0},
    )
    assert r4.status_code == 201
    assert client.get("/portfolio/holdings").json() == []

    # Transaction log keeps all 4 valid transactions
    assert len(client.get("/portfolio/transactions").json()) == 4


def test_portfolio_summary_and_market_quote(client, monkeypatch):
    client.post(
        "/portfolio/holdings",
        json={"symbol": "TCS.NS", "quantity": 10, "avg_buy_price": 3800.0, "sector": "Technology"},
    )
    client.post(
        "/portfolio/holdings",
        json={"symbol": "HDFCBANK.NS", "quantity": 20, "avg_buy_price": 1500.0, "sector": "Financials"},
    )

    mock_quotes = {
        "TCS.NS": MarketQuote(symbol="TCS.NS", name="TCS", price=4000.0, sector="Technology"),
        "HDFCBANK.NS": MarketQuote(symbol="HDFCBANK.NS", name="HDFC Bank", price=1600.0, sector="Financials"),
    }

    monkeypatch.setattr(market_service, "fetch_stock_quote", lambda s: mock_quotes[s])

    quote_resp = client.get("/market/quote/TCS.NS")
    assert quote_resp.status_code == 200
    assert quote_resp.json()["price"] == 4000.0

    summary_resp = client.get("/portfolio/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["currency"] == "INR"
    assert summary["total_holdings"] == 2
    assert summary["total_invested"] == 68000.0
    assert summary["total_current_value"] == 72000.0
    assert summary["total_unrealized_pnl"] == 4000.0
    assert summary["sector_allocation"]["Technology"] == pytest.approx(55.56, abs=0.01)
    assert summary["sector_allocation"]["Financials"] == pytest.approx(44.44, abs=0.01)
    assert "not sebi" in summary["disclaimer"].lower()
