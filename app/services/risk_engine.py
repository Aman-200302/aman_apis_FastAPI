import math
from typing import Callable

import numpy as np
import pandas as pd
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import DISCLAIMER, RISK_FREE_RATE
from app.schemas.analytics import (
    AnalyticsSummaryResponse,
    ConcentrationAlert,
    HoldingWeight,
    RiskMetricsResponse,
)
from app.schemas.portfolio import MarketQuote
from app.services import market_service, portfolio_service

TRADING_DAYS_PER_YEAR = 252
MAX_STOCK_WEIGHT_PCT = 20.0
MAX_SECTOR_WEIGHT_PCT = 35.0
ALLOWED_PERIODS = {"3mo", "6mo", "1y", "2y"}


def _compute_concentration_alerts(
    holding_weights: list[HoldingWeight],
    sector_allocation: dict[str, float],
) -> list[ConcentrationAlert]:
    alerts: list[ConcentrationAlert] = []
    if len(holding_weights) == 1:
        only = holding_weights[0]
        alerts.append(
            ConcentrationAlert(
                level="warning",
                category="stock",
                target=only.symbol,
                weight_pct=only.weight_pct,
                message=(
                    f"Single-stock portfolio ({only.symbol} = {only.weight_pct}%). "
                    "Add uncorrelated stocks or ETFs to reduce concentration risk."
                ),
            )
        )
        return alerts

    for hw in holding_weights:
        if hw.weight_pct > MAX_STOCK_WEIGHT_PCT:
            alerts.append(
                ConcentrationAlert(
                    level="warning",
                    category="stock",
                    target=hw.symbol,
                    weight_pct=hw.weight_pct,
                    message=(
                        f"{hw.symbol} is {hw.weight_pct}% of the portfolio "
                        f"(recommended max: {MAX_STOCK_WEIGHT_PCT:.0f}%)."
                    ),
                )
            )

    for sector, weight_pct in sector_allocation.items():
        if weight_pct > MAX_SECTOR_WEIGHT_PCT:
            alerts.append(
                ConcentrationAlert(
                    level="warning",
                    category="sector",
                    target=sector,
                    weight_pct=weight_pct,
                    message=(
                        f"Sector '{sector}' is {weight_pct}% of the portfolio "
                        f"(recommended max: {MAX_SECTOR_WEIGHT_PCT:.0f}%)."
                    ),
                )
            )

    return alerts


def _compute_diversification_score(
    weights: np.ndarray,
    corr_matrix: pd.DataFrame,
) -> float:
    """Score portfolio diversification from 0 (single stock / identical) to 100 (well diversified)."""
    n = len(weights)
    if n <= 1:
        return 0.0

    # HHI component: 1/n (best) to 1 (worst)
    hhi = float(np.sum(weights ** 2))
    normalized_hhi = (hhi - (1.0 / n)) / (1.0 - (1.0 / n))
    weight_spread_score = max(0.0, min(1.0, 1.0 - normalized_hhi))

    # Average pairwise off-diagonal correlation: -1 (best) to +1 (worst)
    corr_vals = corr_matrix.to_numpy(dtype=float)
    off_diag = corr_vals[~np.eye(n, dtype=bool)]
    avg_corr = float(np.nanmean(off_diag)) if off_diag.size > 0 else 1.0
    corr_score = max(0.0, min(1.0, (1.0 - avg_corr) / 2.0))

    # Blend weight spread (60%) and low correlation (40%)
    return round((0.6 * weight_spread_score + 0.4 * corr_score) * 100.0, 2)


def _classify_risk_level(annualized_vol_pct: float) -> str:
    if annualized_vol_pct < 15.0:
        return "low"
    if annualized_vol_pct <= 25.0:
        return "medium"
    return "high"


def build_analytics_summary(
    db: Session,
    quote_fetcher: Callable[[str], MarketQuote] = market_service.fetch_stock_quote,
) -> AnalyticsSummaryResponse:
    summary = portfolio_service.build_portfolio_summary(db, quote_fetcher=quote_fetcher)

    holding_weights: list[HoldingWeight] = []
    values = [
        h.current_value if h.current_value is not None else h.invested_value
        for h in summary.holdings
    ]
    total_value = sum(values)

    for h, val in zip(summary.holdings, values):
        weight_pct = round((val / total_value) * 100.0, 2) if total_value > 0 else 0.0
        holding_weights.append(
            HoldingWeight(
                symbol=h.symbol,
                sector=h.sector or "Unknown",
                value=round(val, 2),
                weight_pct=weight_pct,
            )
        )

    holding_weights.sort(key=lambda x: x.weight_pct, reverse=True)
    alerts = _compute_concentration_alerts(holding_weights, summary.sector_allocation)

    return AnalyticsSummaryResponse(
        portfolio_name=summary.portfolio_name,
        currency=summary.currency,
        total_holdings=summary.total_holdings,
        total_invested=summary.total_invested,
        total_current_value=summary.total_current_value,
        total_unrealized_pnl=summary.total_unrealized_pnl,
        total_unrealized_pnl_pct=summary.total_unrealized_pnl_pct,
        holding_weights=holding_weights,
        sector_allocation=summary.sector_allocation,
        concentration_alerts=alerts,
        disclaimer=DISCLAIMER,
    )


def build_risk_metrics(
    db: Session,
    period: str = "1y",
    history_fetcher: Callable[[str, str], pd.Series] = market_service.fetch_price_history,
) -> RiskMetricsResponse:
    if period not in ALLOWED_PERIODS:
        allowed_str = ", ".join(sorted(ALLOWED_PERIODS))
        raise HTTPException(
            status_code=400,
            detail=f"Invalid period '{period}'. Allowed values: {allowed_str}",
        )

    portfolio = portfolio_service.get_or_create_default_portfolio(db)
    holdings = portfolio_service.list_holdings(db)
    if not holdings:
        raise HTTPException(
            status_code=400,
            detail="Portfolio has no holdings. Add stocks before running risk analytics.",
        )

    price_series: dict[str, pd.Series] = {}
    for h in holdings:
        price_series[h.symbol] = history_fetcher(h.symbol, period)

    prices_df = pd.DataFrame(price_series).sort_index().dropna()
    if len(prices_df) < 2:
        raise HTTPException(
            status_code=400,
            detail="Insufficient overlapping historical price data across holdings.",
        )

    # Filter out non-positive or non-finite prices to prevent inf/NaN returns
    prices_df = prices_df.replace([np.inf, -np.inf], np.nan)
    prices_df = prices_df[(prices_df > 0).all(axis=1)].dropna()
    if len(prices_df) < 2:
        raise HTTPException(
            status_code=400,
            detail="Insufficient valid positive historical price data across holdings.",
        )

    # Compute weights using the latest close price from historical data
    latest_prices = prices_df.iloc[-1]
    position_values = {h.symbol: float(h.quantity * latest_prices[h.symbol]) for h in holdings}
    total_value = sum(position_values.values())
    if total_value <= 0:
        raise HTTPException(status_code=400, detail="Portfolio value must be greater than zero.")

    symbols = [h.symbol for h in holdings]
    weights = np.array([position_values[s] / total_value for s in symbols], dtype=float)

    holding_weights: list[HoldingWeight] = []
    sector_values: dict[str, float] = {}
    for h in holdings:
        val = position_values[h.symbol]
        sector = h.sector or "Unknown"
        sector_values[sector] = sector_values.get(sector, 0.0) + val
        holding_weights.append(
            HoldingWeight(
                symbol=h.symbol,
                sector=sector,
                value=round(val, 2),
                weight_pct=round((val / total_value) * 100.0, 2),
            )
        )
    holding_weights.sort(key=lambda x: x.weight_pct, reverse=True)
    sector_allocation = {
        k: round((v / total_value) * 100.0, 2) for k, v in sorted(sector_values.items())
    }
    alerts = _compute_concentration_alerts(holding_weights, sector_allocation)

    # Daily returns matrix
    returns_df = prices_df[symbols].pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    if returns_df.empty:
        raise HTTPException(status_code=400, detail="Not enough return observations to compute risk metrics.")

    daily_portfolio_returns = returns_df.to_numpy(dtype=float) @ weights
    annualized_return = float(np.mean(daily_portfolio_returns) * TRADING_DAYS_PER_YEAR)

    if len(symbols) == 1:
        annualized_vol = float(np.std(daily_portfolio_returns, ddof=1) * math.sqrt(TRADING_DAYS_PER_YEAR)) if len(daily_portfolio_returns) > 1 else 0.0
        corr_df = pd.DataFrame([[1.0]], index=symbols, columns=symbols)
    else:
        cov_matrix = returns_df.cov().to_numpy(dtype=float) * TRADING_DAYS_PER_YEAR
        variance = float(weights.T @ cov_matrix @ weights)
        annualized_vol = math.sqrt(max(0.0, variance))
        corr_df = returns_df.corr().fillna(0.0)

    sharpe_ratio = (
        round((annualized_return - RISK_FREE_RATE) / annualized_vol, 3)
        if annualized_vol > 0
        else None
    )

    # Max drawdown from cumulative wealth index
    cumulative = np.cumprod(1.0 + daily_portfolio_returns)
    running_max = np.maximum.accumulate(cumulative)
    drawdowns = (cumulative - running_max) / running_max
    max_drawdown_pct = round(float(np.min(drawdowns)) * 100.0, 2)

    diversification_score = _compute_diversification_score(weights, corr_df)
    annualized_return_pct = round(annualized_return * 100.0, 2)
    annualized_vol_pct = round(annualized_vol * 100.0, 2)

    correlation_matrix = {
        row: {col: round(float(corr_df.loc[row, col]), 3) for col in symbols}
        for row in symbols
    }

    return RiskMetricsResponse(
        portfolio_name=portfolio.name,
        currency=portfolio.currency,
        period=period,
        observations=int(len(returns_df)),
        risk_free_rate_pct=round(RISK_FREE_RATE * 100.0, 2),
        annualized_return_pct=annualized_return_pct,
        annualized_volatility_pct=annualized_vol_pct,
        sharpe_ratio=sharpe_ratio,
        max_drawdown_pct=max_drawdown_pct,
        diversification_score=diversification_score,
        risk_level=_classify_risk_level(annualized_vol_pct),
        holding_weights=holding_weights,
        sector_allocation=sector_allocation,
        correlation_matrix=correlation_matrix,
        concentration_alerts=alerts,
        disclaimer=DISCLAIMER,
    )
