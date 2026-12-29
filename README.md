# Aman's India Stock Portfolio Manager (`aman_apis_FastAPI`)

A FastAPI-based backend for managing **Indian (NSE/BSE)** stock portfolios using **SQLite**, analyzing portfolio risk, suggesting diversifying stocks/ETFs, and computing optimal rebalancing weights.

> **Disclaimer:** Educational and analytical tool only. Not SEBI-registered investment or financial advice.

## Features

- **Portfolio Management (Phase 1)**
  - Holdings CRUD with automatic NSE symbol normalization (e.g., `TCS` → `TCS.NS`)
  - `BUY` / `SELL` transaction logging with weighted average buy price calculation and oversell protection
  - Live portfolio valuation, unrealized P&L, and sector allocation via `yfinance`
- **Risk Analytics (Phase 2)**
  - Concentration alerts (single stock > 20%, single sector > 35%)
  - Annualized return, volatility, Sharpe ratio (India 10Y G-Sec benchmark `6.8%`), and max drawdown
  - Pairwise correlation matrix, diversification score (`0–100`), and risk level (`low` / `medium` / `high`)
- **Smart Suggestions & Rebalancing (Phase 3)**
  - Diversifying stock/ETF recommendations across curated Indian NSE sectors (`GOLDBEES.NS`, `LIQUIDBEES.NS`, Blue-chip equities)
  - Risk-profile volatility filtering (`low`, `medium`, `high`) with explainable `reasons`
  - `scipy` SLSQP portfolio rebalancing (`min_variance` and `max_sharpe`) with `BUY` / `SELL` / `HOLD` actions
- **CI Workflow**
  - GitHub Actions (`.github/workflows/ci.yml`) runs `pytest` on every push and PR to `main`

## API Endpoints

| Group | Method & Path | Description |
|---|---|---|
| Health | `GET /` | Welcome / health check |
| Portfolio | `GET /portfolio/holdings` | List all holdings |
| Portfolio | `POST /portfolio/holdings` | Add a new holding |
| Portfolio | `PUT /portfolio/holdings/{symbol}` | Update a holding |
| Portfolio | `DELETE /portfolio/holdings/{symbol}` | Delete a holding |
| Portfolio | `GET /portfolio/transactions` | List transaction history |
| Portfolio | `POST /portfolio/transactions` | Log `BUY` or `SELL` transaction |
| Portfolio | `GET /portfolio/summary` | Live value, P&L, sector allocation |
| Market | `GET /market/quote/{symbol}` | Latest quote for an NSE/BSE symbol |
| Analytics | `GET /analytics/summary` | Weights, sector allocation, concentration alerts |
| Analytics | `GET /analytics/risk?period=1y` | Volatility, Sharpe, drawdown, correlation matrix |
| Suggestions | `GET /recommendations?period=1y&limit=5` | Diversifying Indian stock/ETF suggestions |
| Rebalance | `POST /recommendations/rebalance` | Optimal target weights (`min_variance` / `max_sharpe`) |

## Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload
```

Interactive Swagger docs: `http://127.0.0.1:8000/docs`

## Running Tests

```bash
pip install pytest httpx
python -m pytest -v
```

## Docker

```bash
docker build -t aman-portfolio-api .
docker run -p 8000:8000 aman-portfolio-api
```

## Configuration (Optional Environment Variables)

- `DATABASE_URL` — Default: `sqlite:///./portfolio.db`
- `RISK_FREE_RATE` — Default: `0.068` (6.8% India 10Y G-Sec / T-Bill benchmark)
