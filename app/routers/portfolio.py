from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.portfolio import (
    HoldingCreate,
    HoldingResponse,
    HoldingUpdate,
    PortfolioSummary,
    TransactionCreate,
    TransactionResponse,
)
from app.services import market_service, portfolio_service

router = APIRouter(prefix="/portfolio", tags=["Portfolio"])


@router.get("/holdings", response_model=list[HoldingResponse])
def get_holdings(db: Session = Depends(get_db)):
    return portfolio_service.list_holdings(db)


@router.post("/holdings", response_model=HoldingResponse, status_code=status.HTTP_201_CREATED)
def create_holding(payload: HoldingCreate, db: Session = Depends(get_db)):
    return portfolio_service.add_holding(db, payload)


@router.put("/holdings/{symbol}", response_model=HoldingResponse)
def update_holding(symbol: str, payload: HoldingUpdate, db: Session = Depends(get_db)):
    return portfolio_service.update_holding(db, symbol, payload)


@router.delete("/holdings/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
def delete_holding(symbol: str, db: Session = Depends(get_db)):
    portfolio_service.delete_holding(db, symbol)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/transactions", response_model=list[TransactionResponse])
def get_transactions(db: Session = Depends(get_db)):
    return portfolio_service.list_transactions(db)


@router.post("/transactions", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_transaction(payload: TransactionCreate, db: Session = Depends(get_db)):
    return portfolio_service.record_transaction(db, payload)


@router.get("/summary", response_model=PortfolioSummary)
def get_summary(db: Session = Depends(get_db)):
    return portfolio_service.build_portfolio_summary(db, quote_fetcher=market_service.fetch_stock_quote)
