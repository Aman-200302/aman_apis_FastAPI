import math
from typing import Callable, Optional

import numpy as np
import pandas as pd
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import DISCLAIMER, RISK_FREE_RATE
from app.schemas.recommendations import (
    RebalanceAllocation,
    RebalanceRequest,
    RebalanceResponse,
    RecommendationsResponse,
    StockSuggestion,
)
from app.services import market_service, portfolio_service
from app.services.risk_engine import ALLOWED_PERIODS, TRADING_DAYS_PER_YEAR

# Curated liquid NSE universe spanning diverse sectors + defensive ETFs
INDIAN_CANDIDATE_UNIVERSE: list[dict[str, str]] = [
    {"symbol": "TCS.NS", "name": "Tata Consultancy Services", "sector": "Technology"},
    {"symbol": "INFY.NS", "name": "Infosys", "sector": "Technology"},
    {"symbol": "HDFCBANK.NS", "name": "HDFC Bank", "sector": "Financials"},
    {"symbol": "ICICIBANK.NS", "name": "ICICI Bank", "sector": "Financials"},
    {"symbol": "SUNPHARMA.NS", "name": "Sun Pharma", "sector": "Healthcare"},
    {"symbol": "CIPLA.NS", "name": "Cipla", "sector": "Healthcare"},
    {"symbol": "HINDUNILVR.NS", "name": "Hindustan Unilever", "sector": "FMCG"},
    {"symbol": "ITC.NS", "name": "ITC", "sector": "FMCG"},
    {"symbol": "RELIANCE.NS", "name": "Reliance Industries", "sector": "Energy"},
    {"symbol": "NTPC.NS", "name": "NTPC", "sector": "Utilities"},
    {"symbol": "MARUTI.NS", "name": "Maruti Suzuki", "sector": "Auto"},
    {"symbol": "GOLDBEES.NS", "name": "Nippon India Gold ETF", "sector": "Commodity ETF"},
    {"symbol": "LIQUIDBEES.NS", "name": "Nippon India Liquid ETF", "sector": "Cash/Liquid ETF"},
]

RISK_PROFILE_MAX_VOL_PCT: dict[str, float] = {
    "low": 22.0,
    "medium": 30.0,
    "high": 45.0,
}


def _portfolio_stats(
    weights: np.ndarray,
    mean_annual_returns: np.ndarray,
    annual_cov: np.ndarray,
) -> tuple[float, float, Optional[float]]:
    ret = float(weights @ mean_annual_returns)
    var = float(weights.T @ annual_cov @ weights)
    vol = math.sqrt(max(0.0, var))
    sharpe = round((ret - RISK_FREE_RATE) / vol, 3) if vol > 0 else None
    return ret, vol, sharpe


def generate_recommendations(
    db: Session,
    period: str = "1y",
    limit: int = 5,
    risk_profile: Optional[str] = None,
    history_fetcher: Callable[[str, str], pd.Series] = market_service.fetch_price_history,
    universe: Optional[list[dict[str, str]]] = None,
) -> RecommendationsResponse:
    if period not in ALLOWED_PERIODS:
        allowed_str = ", ".join(sorted(ALLOWED_PERIODS))
        raise HTTPException(
            status_code=400,
            detail=f"Invalid period '{period}'. Allowed values: {allowed_str}",
        )

    portfolio = portfolio_service.get_or_create_default_portfolio(db)
    selected_profile = (risk_profile or portfolio.risk_profile or "medium").lower()
    if selected_profile not in RISK_PROFILE_MAX_VOL_PCT:
        raise HTTPException(
            status_code=400,
            detail="Invalid risk_profile. Allowed values: low, medium, high",
        )
    max_vol_pct = RISK_PROFILE_MAX_VOL_PCT[selected_profile]

    holdings = portfolio_service.list_holdings(db)
    held_symbols = {h.symbol for h in holdings}
    candidates = [
        c for c in (universe or INDIAN_CANDIDATE_UNIVERSE)
        if c["symbol"] not in held_symbols
    ]

    # Build current portfolio daily return stream and sector weights
    current_sectors: dict[str, float] = {}
    portfolio_returns: Optional[pd.Series] = None

    if holdings:
        price_map: dict[str, pd.Series] = {}
        for h in holdings:
            try:
                price_map[h.symbol] = history_fetcher(h.symbol, period)
            except HTTPException:
                continue

        if price_map:
            prices_df = pd.DataFrame(price_map).sort_index().dropna()
            if len(prices_df) >= 2:
                latest = prices_df.iloc[-1]
                pos_vals = {
                    h.symbol: float(h.quantity * latest[h.symbol])
                    for h in holdings
                    if h.symbol in prices_df.columns
                }
                total_val = sum(pos_vals.values())
                if total_val > 0:
                    cols = list(pos_vals.keys())
                    weights = np.array([pos_vals[s] / total_val for s in cols], dtype=float)
                    rets_df = prices_df[cols].pct_change().dropna()
                    if not rets_df.empty:
                        portfolio_returns = pd.Series(
                            rets_df.to_numpy(dtype=float) @ weights,
                            index=rets_df.index,
                            name="PORTFOLIO",
                        )
                    sector_totals: dict[str, float] = {}
                    for h in holdings:
                        if h.symbol in pos_vals:
                            sec = h.sector or "Unknown"
                            sector_totals[sec] = sector_totals.get(sec, 0.0) + pos_vals[h.symbol]
                    current_sectors = {
                        k: round((v / total_val) * 100.0, 2)
                        for k, v in sorted(sector_totals.items())
                    }

    scored: list[StockSuggestion] = []
    for item in candidates:
        sym = item["symbol"]
        try:
            series = history_fetcher(sym, period)
        except HTTPException:
            continue

        cand_rets = series.pct_change().dropna()
        if len(cand_rets) < 2:
            continue

        ann_ret = float(cand_rets.mean() * TRADING_DAYS_PER_YEAR)
        ann_vol = float(cand_rets.std(ddof=1) * math.sqrt(TRADING_DAYS_PER_YEAR))
        ann_ret_pct = round(ann_ret * 100.0, 2)
        ann_vol_pct = round(ann_vol * 100.0, 2)

        if ann_vol_pct > max_vol_pct:
            continue

        sharpe = round((ann_ret - RISK_FREE_RATE) / ann_vol, 3) if ann_vol > 0 else None

        corr_val: Optional[float] = None
        if portfolio_returns is not None:
            aligned = pd.concat([portfolio_returns, cand_rets.rename(sym)], axis=1).dropna()
            if len(aligned) >= 5 and aligned.iloc[:, 0].std() > 0 and aligned.iloc[:, 1].std() > 0:
                corr_val = round(float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1])), 3)

        # Component scores in [0, 1]
        corr_score = (1.0 - corr_val) / 2.0 if corr_val is not None else 0.5
        sector_weight = current_sectors.get(item["sector"], 0.0)
        if sector_weight == 0.0:
            sector_score = 1.0
        elif sector_weight < 10.0:
            sector_score = 0.7
        elif sector_weight < 25.0:
            sector_score = 0.4
        else:
            sector_score = 0.1

        sharpe_for_score = sharpe if sharpe is not None else 0.0
        sharpe_score = max(0.0, min(1.0, (sharpe_for_score + 0.5) / 2.5))
        vol_score = max(0.0, min(1.0, 1.0 - (ann_vol_pct / max_vol_pct)))

        composite = (
            0.35 * corr_score
            + 0.25 * sector_score
            + 0.25 * sharpe_score
            + 0.15 * vol_score
        ) * 100.0

        reasons: list[str] = []
        if sector_weight == 0.0:
            reasons.append(f"Adds new sector exposure: {item['sector']}.")
        elif sector_weight < 10.0:
            reasons.append(f"Strengthens under-represented sector: {item['sector']} ({sector_weight}%).")
        if corr_val is not None and corr_val <= 0.2:
            reasons.append(f"Low correlation ({corr_val}) with your current portfolio improves diversification.")
        if sharpe is not None and sharpe > 0:
            reasons.append(f"Positive risk-adjusted return (Sharpe {sharpe} vs {round(RISK_FREE_RATE * 100, 1)}% risk-free).")
        if ann_vol_pct <= 15.0:
            reasons.append(f"Lower volatility ({ann_vol_pct}%) helps stabilize returns.")
        if not reasons:
            reasons.append(f"Fits '{selected_profile}' risk profile (volatility {ann_vol_pct}% <= {max_vol_pct:.0f}%).")

        scored.append(
            StockSuggestion(
                symbol=sym,
                name=item["name"],
                sector=item["sector"],
                score=round(composite, 2),
                annualized_return_pct=ann_ret_pct,
                annualized_volatility_pct=ann_vol_pct,
                sharpe_ratio=sharpe,
                correlation_with_portfolio=corr_val,
                reasons=reasons,
            )
        )

    scored.sort(key=lambda s: s.score, reverse=True)
    top_suggestions = scored[:limit]

    benchmark_note = (
        f"Compared against India risk-free benchmark ({round(RISK_FREE_RATE * 100, 2)}% G-Sec/T-Bill). "
        "For capital preservation, pair equities with Liquid/G-Sec or Gold ETFs."
    )

    return RecommendationsResponse(
        portfolio_name=portfolio.name,
        risk_profile=selected_profile,  # type: ignore[arg-type]
        period=period,
        risk_free_rate_pct=round(RISK_FREE_RATE * 100.0, 2),
        current_sectors=current_sectors,
        suggestions=top_suggestions,
        benchmark_note=benchmark_note,
        disclaimer=DISCLAIMER,
    )


def rebalance_portfolio(
    db: Session,
    payload: RebalanceRequest,
    history_fetcher: Callable[[str, str], pd.Series] = market_service.fetch_price_history,
) -> RebalanceResponse:
    from scipy.optimize import minimize

    portfolio = portfolio_service.get_or_create_default_portfolio(db)
    holdings = portfolio_service.list_holdings(db)
    if len(holdings) < 2:
        raise HTTPException(
            status_code=400,
            detail="Portfolio needs at least 2 holdings to run rebalancing optimization.",
        )

    price_series = {h.symbol: history_fetcher(h.symbol, payload.period) for h in holdings}
    prices_df = pd.DataFrame(price_series).sort_index().dropna()
    if len(prices_df) < 5:
        raise HTTPException(
            status_code=400,
            detail="Insufficient overlapping historical price data to optimize weights.",
        )

    symbols = [h.symbol for h in holdings]
    n = len(symbols)
    latest_prices = prices_df.iloc[-1]
    pos_values = np.array([float(h.quantity * latest_prices[h.symbol]) for h in holdings], dtype=float)
    total_value = float(np.sum(pos_values))
    if total_value <= 0:
        raise HTTPException(status_code=400, detail="Portfolio value must be greater than zero.")

    current_weights = pos_values / total_value
    max_w = max(payload.max_weight_pct / 100.0, 1.0 / n)

    returns_df = prices_df[symbols].pct_change().dropna()
    mean_annual = returns_df.mean().to_numpy(dtype=float) * TRADING_DAYS_PER_YEAR
    annual_cov = returns_df.cov().to_numpy(dtype=float) * TRADING_DAYS_PER_YEAR

    cur_ret, cur_vol, cur_sharpe = _portfolio_stats(current_weights, mean_annual, annual_cov)

    def objective(w: np.ndarray) -> float:
        ret, vol, _ = _portfolio_stats(w, mean_annual, annual_cov)
        if payload.strategy == "min_variance":
            return float(w.T @ annual_cov @ w)
        # max_sharpe -> minimize negative Sharpe ratio
        if vol <= 1e-12:
            return 1e6
        return -((ret - RISK_FREE_RATE) / vol)

    bounds = tuple((0.0, max_w) for _ in range(n))
    constraints = ({"type": "eq", "fun": lambda w: float(np.sum(w) - 1.0)},)
    initial = np.full(n, 1.0 / n, dtype=float)

    result = minimize(
        objective,
        initial,
        method="SLSQP",
        bounds=bounds,
        constraints=constraints,
        options={"ftol": 1e-9, "maxiter": 500},
    )

    if not result.success:
        opt_weights = current_weights
    else:
        opt_weights = np.clip(result.x, 0.0, 1.0)
        opt_weights = opt_weights / float(np.sum(opt_weights))

    proj_ret, proj_vol, proj_sharpe = _portfolio_stats(opt_weights, mean_annual, annual_cov)

    allocations: list[RebalanceAllocation] = []
    for h, cur_w, tgt_w in zip(holdings, current_weights, opt_weights):
        cur_pct = round(float(cur_w) * 100.0, 2)
        tgt_pct = round(float(tgt_w) * 100.0, 2)
        delta_pct = round(tgt_pct - cur_pct, 2)
        if delta_pct > 1.0:
            action = "BUY"
        elif delta_pct < -1.0:
            action = "SELL"
        else:
            action = "HOLD"

        allocations.append(
            RebalanceAllocation(
                symbol=h.symbol,
                sector=h.sector or "Unknown",
                current_weight_pct=cur_pct,
                target_weight_pct=tgt_pct,
                delta_pct=delta_pct,
                action=action,
            )
        )

    allocations.sort(key=lambda a: a.target_weight_pct, reverse=True)

    return RebalanceResponse(
        portfolio_name=portfolio.name,
        strategy=payload.strategy,
        period=payload.period,
        risk_free_rate_pct=round(RISK_FREE_RATE * 100.0, 2),
        current_annualized_return_pct=round(cur_ret * 100.0, 2),
        current_annualized_volatility_pct=round(cur_vol * 100.0, 2),
        current_sharpe_ratio=cur_sharpe,
        projected_annualized_return_pct=round(proj_ret * 100.0, 2),
        projected_annualized_volatility_pct=round(proj_vol * 100.0, 2),
        projected_sharpe_ratio=proj_sharpe,
        allocations=allocations,
        disclaimer=DISCLAIMER,
    )
