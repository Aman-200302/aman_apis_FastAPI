import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./portfolio.db")
DEFAULT_CURRENCY = "INR"
DEFAULT_EXCHANGE_SUFFIX = ".NS"  # Default to NSE for Indian stocks
RISK_FREE_RATE = float(os.getenv("RISK_FREE_RATE", "0.068"))  # India 10Y G-Sec / T-Bill benchmark
DISCLAIMER = (
    "Educational and analytical tool only. "
    "Not SEBI-registered investment or financial advice."
)
