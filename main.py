from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.database import Base, engine
from app.models import portfolio as _portfolio_models  # noqa: F401
from app.routers import market, portfolio


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Aman's India Stock Portfolio Manager",
    description="Phase 1 MVP for managing Indian (NSE/BSE) stock holdings, transactions, and live portfolio summaries.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(portfolio.router)
app.include_router(market.router)


@app.get("/")
def read_root():
    return {"message": "Hello, users!"}
