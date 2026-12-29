from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.database import Base, engine
from app.models import portfolio as _portfolio_models  # noqa: F401
from app.routers import analytics, market, portfolio, recommendations


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Aman's India Stock Portfolio Manager",
    description="Indian (NSE/BSE) stock portfolio manager with holdings CRUD, transactions, risk analytics, stock suggestions, and rebalancing.",
    version="0.3.0",
    lifespan=lifespan,
)

app.include_router(portfolio.router)
app.include_router(market.router)
app.include_router(analytics.router)
app.include_router(recommendations.router)


@app.get("/")
def read_root():
    return {"message": "Hello, users!"}
