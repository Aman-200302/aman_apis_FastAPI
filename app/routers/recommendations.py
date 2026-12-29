from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.recommendations import (
    RebalanceRequest,
    RebalanceResponse,
    RecommendationsResponse,
)
from app.services import market_service, recommendation_engine

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


@router.get("", response_model=RecommendationsResponse)
def get_recommendations(
    period: str = Query("1y", description="Lookback period: 3mo, 6mo, 1y, or 2y"),
    limit: int = Query(5, ge=1, le=10, description="Max number of stock suggestions"),
    risk_profile: Optional[str] = Query(None, description="Override risk profile: low, medium, or high"),
    db: Session = Depends(get_db),
):
    return recommendation_engine.generate_recommendations(
        db,
        period=period,
        limit=limit,
        risk_profile=risk_profile,
        history_fetcher=market_service.fetch_price_history,
    )


@router.post("/rebalance", response_model=RebalanceResponse)
def rebalance_portfolio(payload: RebalanceRequest, db: Session = Depends(get_db)):
    return recommendation_engine.rebalance_portfolio(
        db,
        payload=payload,
        history_fetcher=market_service.fetch_price_history,
    )
