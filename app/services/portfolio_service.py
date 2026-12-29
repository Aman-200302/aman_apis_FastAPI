from typing import Callable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import DEFAULT_CURRENCY, DISCLAIMER
from app.models.portfolio import Holding, Portfolio, Transaction
from app.schemas.portfolio import (
    HoldingCreate,
    HoldingUpdate,
    HoldingWithMarket,
    MarketQuote,
    PortfolioSummary,
    TransactionCreate,
)
from app.services.market_service import fetch_stock_quote, normalize_indian_symbol


QTY_TOLERANCE = 1e-9


def _normalize_sector(sector: Optional[str]) -> Optional[str]:
    if sector is None:
        return None
    cleaned = sector.strip()
    if not cleaned:
        return None
    # Preserve common uppercase acronyms (e.g., FMCG, ETF) while title-casing normal words
    return " ".join(w if w.isupper() and len(w) <= 5 else w.capitalize() for w in cleaned.split())


def get_or_create_default_portfolio(db: Session) -> Portfolio:
    portfolio = db.query(Portfolio).order_by(Portfolio.id.asc()).first()
    if portfolio is None:
        portfolio = Portfolio(
            name="My India Portfolio",
            currency=DEFAULT_CURRENCY,
            cash_balance=0.0,
            risk_profile="medium",
        )
        db.add(portfolio)
        db.commit()
        db.refresh(portfolio)
    return portfolio


def add_holding(db: Session, payload: HoldingCreate) -> Holding:
    portfolio = get_or_create_default_portfolio(db)
    symbol = normalize_indian_symbol(payload.symbol)

    existing = (
        db.query(Holding)
        .filter(Holding.portfolio_id == portfolio.id, Holding.symbol == symbol)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Holding '{symbol}' already exists. Use PUT to update or log a BUY transaction.",
        )

    holding = Holding(
        portfolio_id=portfolio.id,
        symbol=symbol,
        sector=_normalize_sector(payload.sector),
        quantity=payload.quantity,
        avg_buy_price=payload.avg_buy_price,
    )
    db.add(holding)
    db.commit()
    db.refresh(holding)
    return holding


def list_holdings(db: Session) -> list[Holding]:
    portfolio = get_or_create_default_portfolio(db)
    return (
        db.query(Holding)
        .filter(Holding.portfolio_id == portfolio.id)
        .order_by(Holding.symbol.asc())
        .all()
    )


def update_holding(db: Session, symbol: str, payload: HoldingUpdate) -> Holding:
    portfolio = get_or_create_default_portfolio(db)
    normalized = normalize_indian_symbol(symbol)

    holding = (
        db.query(Holding)
        .filter(Holding.portfolio_id == portfolio.id, Holding.symbol == normalized)
        .first()
    )
    if not holding:
        raise HTTPException(status_code=404, detail=f"Holding '{normalized}' not found")

    if payload.quantity is not None:
        holding.quantity = payload.quantity
    if payload.avg_buy_price is not None:
        holding.avg_buy_price = payload.avg_buy_price
    if payload.sector is not None:
        holding.sector = _normalize_sector(payload.sector)

    db.commit()
    db.refresh(holding)
    return holding


def delete_holding(db: Session, symbol: str) -> None:
    portfolio = get_or_create_default_portfolio(db)
    normalized = normalize_indian_symbol(symbol)

    holding = (
        db.query(Holding)
        .filter(Holding.portfolio_id == portfolio.id, Holding.symbol == normalized)
        .first()
    )
    if not holding:
        raise HTTPException(status_code=404, detail=f"Holding '{normalized}' not found")

    db.delete(holding)
    db.commit()


def record_transaction(db: Session, payload: TransactionCreate) -> Transaction:
    portfolio = get_or_create_default_portfolio(db)
    symbol = normalize_indian_symbol(payload.symbol)
    normalized_sector = _normalize_sector(payload.sector)

    holding = (
        db.query(Holding)
        .filter(Holding.portfolio_id == portfolio.id, Holding.symbol == symbol)
        .first()
    )

    if payload.type == "BUY":
        if holding:
            total_qty = holding.quantity + payload.quantity
            weighted_cost = (
                holding.quantity * holding.avg_buy_price
                + payload.quantity * payload.price
            )
            holding.quantity = total_qty
            holding.avg_buy_price = round(weighted_cost / total_qty, 4)
            if normalized_sector and not holding.sector:
                holding.sector = normalized_sector
        else:
            holding = Holding(
                portfolio_id=portfolio.id,
                symbol=symbol,
                sector=normalized_sector,
                quantity=payload.quantity,
                avg_buy_price=payload.price,
            )
            db.add(holding)
    else:  # SELL
        if not holding or holding.quantity + QTY_TOLERANCE < payload.quantity:
            available = holding.quantity if holding else 0.0
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Insufficient quantity of '{symbol}' to sell. "
                    f"Available: {available}, requested: {payload.quantity}"
                ),
            )
        remaining = holding.quantity - payload.quantity
        if remaining <= QTY_TOLERANCE:
            db.delete(holding)
        else:
            holding.quantity = round(remaining, 8)

    tx = Transaction(
        portfolio_id=portfolio.id,
        symbol=symbol,
        type=payload.type,
        quantity=payload.quantity,
        price=payload.price,
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    return tx


def list_transactions(db: Session) -> list[Transaction]:
    portfolio = get_or_create_default_portfolio(db)
    return (
        db.query(Transaction)
        .filter(Transaction.portfolio_id == portfolio.id)
        .order_by(Transaction.executed_at.desc())
        .all()
    )


def build_portfolio_summary(
    db: Session,
    quote_fetcher: Callable[[str], MarketQuote] = fetch_stock_quote,
) -> PortfolioSummary:
    portfolio = get_or_create_default_portfolio(db)
    holdings = list_holdings(db)

    enriched: list[HoldingWithMarket] = []
    total_invested = 0.0
    total_current = 0.0
    all_prices_available = True
    sector_values: dict[str, float] = {}

    for h in holdings:
        invested = round(h.quantity * h.avg_buy_price, 2)
        total_invested += invested

        current_price: Optional[float] = None
        current_value: Optional[float] = None
        unrealized_pnl: Optional[float] = None
        unrealized_pnl_pct: Optional[float] = None
        sector = h.sector

        try:
            quote = quote_fetcher(h.symbol)
            current_price = quote.price
            current_value = round(h.quantity * current_price, 2)
            unrealized_pnl = round(current_value - invested, 2)
            unrealized_pnl_pct = round((unrealized_pnl / invested) * 100, 2) if invested > 0 else 0.0
            total_current += current_value
            if not sector and quote.sector:
                sector = quote.sector
        except HTTPException:
            all_prices_available = False

        sector_key = sector or "Unknown"
        weight_basis = current_value if current_value is not None else invested
        sector_values[sector_key] = sector_values.get(sector_key, 0.0) + weight_basis

        enriched.append(
            HoldingWithMarket(
                id=h.id,
                portfolio_id=h.portfolio_id,
                symbol=h.symbol,
                sector=sector,
                quantity=h.quantity,
                avg_buy_price=h.avg_buy_price,
                updated_at=h.updated_at,
                invested_value=invested,
                current_price=current_price,
                current_value=current_value,
                unrealized_pnl=unrealized_pnl,
                unrealized_pnl_pct=unrealized_pnl_pct,
            )
        )

    total_invested = round(total_invested, 2)
    allocation_base = sum(sector_values.values())
    sector_allocation = (
        {k: round((v / allocation_base) * 100, 2) for k, v in sorted(sector_values.items())}
        if allocation_base > 0
        else {}
    )

    if not holdings:
        total_current_value: Optional[float] = 0.0
        total_pnl: Optional[float] = 0.0
        total_pnl_pct: Optional[float] = 0.0
    elif all_prices_available:
        total_current_value = round(total_current, 2)
        total_pnl = round(total_current_value - total_invested, 2)
        total_pnl_pct = round((total_pnl / total_invested) * 100, 2) if total_invested > 0 else 0.0
    else:
        total_current_value = None
        total_pnl = None
        total_pnl_pct = None

    return PortfolioSummary(
        portfolio_name=portfolio.name,
        currency=portfolio.currency,
        total_holdings=len(holdings),
        total_invested=total_invested,
        total_current_value=total_current_value,
        total_unrealized_pnl=total_pnl,
        total_unrealized_pnl_pct=total_pnl_pct,
        sector_allocation=sector_allocation,
        holdings=enriched,
        disclaimer=DISCLAIMER,
    )
