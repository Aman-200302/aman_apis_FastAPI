from typing import Literal, Optional

from pydantic import BaseModel, Field


class StockSuggestion(BaseModel):
    symbol: str
    name: str
    sector: str
    score: float = Field(..., description="Composite diversification + risk-adjusted score (0-100)")
    annualized_return_pct: float
    annualized_volatility_pct: float
    sharpe_ratio: Optional[float] = None
    correlation_with_portfolio: Optional[float] = None
    reasons: list[str]


class RecommendationsResponse(BaseModel):
    portfolio_name: str
    risk_profile: Literal["low", "medium", "high"]
    period: str
    risk_free_rate_pct: float
    current_sectors: dict[str, float]
    suggestions: list[StockSuggestion]
    benchmark_note: str
    disclaimer: str


class RebalanceRequest(BaseModel):
    strategy: Literal["min_variance", "max_sharpe"] = "max_sharpe"
    period: Literal["3mo", "6mo", "1y", "2y"] = "1y"
    max_weight_pct: float = Field(40.0, ge=10.0, le=100.0)


class RebalanceAllocation(BaseModel):
    symbol: str
    sector: str
    current_weight_pct: float
    target_weight_pct: float
    delta_pct: float
    action: Literal["BUY", "SELL", "HOLD"]


class RebalanceResponse(BaseModel):
    portfolio_name: str
    strategy: Literal["min_variance", "max_sharpe"]
    period: str
    risk_free_rate_pct: float
    current_annualized_return_pct: float
    current_annualized_volatility_pct: float
    current_sharpe_ratio: Optional[float] = None
    projected_annualized_return_pct: float
    projected_annualized_volatility_pct: float
    projected_sharpe_ratio: Optional[float] = None
    allocations: list[RebalanceAllocation]
    disclaimer: str
