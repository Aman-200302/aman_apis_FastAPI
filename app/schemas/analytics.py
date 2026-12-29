from typing import Literal, Optional

from pydantic import BaseModel


class ConcentrationAlert(BaseModel):
    level: Literal["warning", "info"]
    category: Literal["stock", "sector"]
    target: str
    weight_pct: float
    message: str


class HoldingWeight(BaseModel):
    symbol: str
    sector: str
    value: float
    weight_pct: float


class AnalyticsSummaryResponse(BaseModel):
    portfolio_name: str
    currency: str
    total_holdings: int
    total_invested: float
    total_current_value: Optional[float] = None
    total_unrealized_pnl: Optional[float] = None
    total_unrealized_pnl_pct: Optional[float] = None
    holding_weights: list[HoldingWeight]
    sector_allocation: dict[str, float]
    concentration_alerts: list[ConcentrationAlert]
    disclaimer: str


class RiskMetricsResponse(BaseModel):
    portfolio_name: str
    currency: str
    period: str
    observations: int
    risk_free_rate_pct: float
    annualized_return_pct: float
    annualized_volatility_pct: float
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: float
    diversification_score: float
    risk_level: Literal["low", "medium", "high"]
    holding_weights: list[HoldingWeight]
    sector_allocation: dict[str, float]
    correlation_matrix: dict[str, dict[str, float]]
    concentration_alerts: list[ConcentrationAlert]
    disclaimer: str
