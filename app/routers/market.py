from fastapi import APIRouter

from app.schemas.portfolio import MarketQuote
from app.services import market_service

router = APIRouter(prefix="/market", tags=["Market Data"])


@router.get("/quote/{symbol}", response_model=MarketQuote)
def get_stock_quote(symbol: str):
    return market_service.fetch_stock_quote(symbol)
