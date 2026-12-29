from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.analytics import AnalyticsSummaryResponse, RiskMetricsResponse
from app.services import market_service, risk_engine

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/summary", response_model=AnalyticsSummaryResponse)
def get_analytics_summary(db: Session = Depends(get_db)):
    return risk_engine.build_analytics_summary(db, quote_fetcher=market_service.fetch_stock_quote)


@router.get("/risk", response_model=RiskMetricsResponse)
def get_risk_metrics(
    period: str = Query("1y", description="Lookback period: 3mo, 6mo, 1y, or 2y"),
    db: Session = Depends(get_db),
):
    return risk_engine.build_risk_metrics(
        db,
        period=period,
        history_fetcher=market_service.fetch_price_history,
    )
