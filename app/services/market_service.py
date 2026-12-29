from typing import Optional

from fastapi import HTTPException

from app.core.config import DEFAULT_EXCHANGE_SUFFIX
from app.schemas.portfolio import MarketQuote


def normalize_indian_symbol(symbol: str) -> str:
    """Normalize an Indian stock ticker, defaulting to NSE (.NS) when no suffix is given."""
    cleaned = symbol.strip().upper()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Stock symbol cannot be empty")
    if "." not in cleaned:
        cleaned = f"{cleaned}{DEFAULT_EXCHANGE_SUFFIX}"
    return cleaned


def fetch_stock_quote(symbol: str) -> MarketQuote:
    """Fetch latest quote for an Indian stock using yfinance."""
    import yfinance as yf

    normalized = normalize_indian_symbol(symbol)
    try:
        ticker = yf.Ticker(normalized)
        info = ticker.info or {}
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch market data for {normalized}: {exc}",
        ) from exc

    price = info.get("currentPrice") or info.get("regularMarketPrice")
    if price is None:
        # Fallback to fast_info when info is sparse
        try:
            price = getattr(ticker.fast_info, "last_price", None)
        except Exception:
            price = None

    if price is None:
        raise HTTPException(
            status_code=404,
            detail=f"Price data not found for symbol '{normalized}'",
        )

    previous_close: Optional[float] = info.get("previousClose") or info.get("regularMarketPreviousClose")
    day_change = round(price - previous_close, 2) if previous_close else None
    day_change_pct = (
        round(((price - previous_close) / previous_close) * 100, 2)
        if previous_close
        else None
    )

    return MarketQuote(
        symbol=normalized,
        name=info.get("shortName") or info.get("longName"),
        currency=info.get("currency", "INR"),
        price=round(float(price), 2),
        previous_close=round(float(previous_close), 2) if previous_close else None,
        day_change=day_change,
        day_change_pct=day_change_pct,
        fifty_two_week_high=info.get("fiftyTwoWeekHigh"),
        fifty_two_week_low=info.get("fiftyTwoWeekLow"),
        sector=info.get("sector"),
    )


def fetch_price_history(symbol: str, period: str = "1y"):
    """Fetch historical closing prices as a pandas Series indexed by date."""
    import pandas as pd
    import yfinance as yf

    normalized = normalize_indian_symbol(symbol)
    try:
        ticker = yf.Ticker(normalized)
        hist = ticker.history(period=period)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch historical data for {normalized}: {exc}",
        ) from exc

    if hist is None or hist.empty or "Close" not in hist:
        raise HTTPException(
            status_code=404,
            detail=f"Historical price data not found for symbol '{normalized}'",
        )

    closes = hist["Close"].dropna().astype(float)
    if len(closes) < 2:
        raise HTTPException(
            status_code=404,
            detail=f"Insufficient historical data for symbol '{normalized}'",
        )

    # Normalize index to timezone-naive dates so symbols align cleanly
    if isinstance(closes.index, pd.DatetimeIndex):
        closes.index = closes.index.tz_localize(None).normalize()
    closes.name = normalized
    return closes

