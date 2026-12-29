from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class HoldingCreate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30, examples=["TCS.NS", "RELIANCE"])
    quantity: float = Field(..., gt=0, examples=[10])
    avg_buy_price: float = Field(..., gt=0, examples=[3800.5])
    sector: Optional[str] = Field(None, max_length=100, examples=["Technology"])


class HoldingUpdate(BaseModel):
    quantity: Optional[float] = Field(None, gt=0)
    avg_buy_price: Optional[float] = Field(None, gt=0)
    sector: Optional[str] = Field(None, max_length=100)


class HoldingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    portfolio_id: int
    symbol: str
    sector: Optional[str] = None
    quantity: float
    avg_buy_price: float
    updated_at: datetime


class HoldingWithMarket(HoldingResponse):
    invested_value: float
    current_price: Optional[float] = None
    current_value: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    unrealized_pnl_pct: Optional[float] = None


class TransactionCreate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30, examples=["INFY.NS"])
    type: Literal["BUY", "SELL"]
    quantity: float = Field(..., gt=0, examples=[5])
    price: float = Field(..., gt=0, examples=[1600.0])
    sector: Optional[str] = Field(None, max_length=100, examples=["Technology"])


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    portfolio_id: int
    symbol: str
    type: str
    quantity: float
    price: float
    executed_at: datetime


class MarketQuote(BaseModel):
    symbol: str
    name: Optional[str] = None
    currency: str = "INR"
    price: float
    previous_close: Optional[float] = None
    day_change: Optional[float] = None
    day_change_pct: Optional[float] = None
    fifty_two_week_high: Optional[float] = None
    fifty_two_week_low: Optional[float] = None
    sector: Optional[str] = None


class PortfolioSummary(BaseModel):
    portfolio_name: str
    currency: str
    total_holdings: int
    total_invested: float
    total_current_value: Optional[float] = None
    total_unrealized_pnl: Optional[float] = None
    total_unrealized_pnl_pct: Optional[float] = None
    sector_allocation: dict[str, float]
    holdings: list[HoldingWithMarket]
    disclaimer: str
