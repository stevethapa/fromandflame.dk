"""
market_data.py - prices, FX rate, market hours and news (all free sources).

  * Prices + USD/DKK: Yahoo Finance via the `yfinance` package (no key needed).
  * News + earnings:  Finnhub free tier (needs FINNHUB_API_KEY in .env).
"""
import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

import config

FINNHUB_URL = "https://finnhub.io/api/v1"


# ----------------------------------------------------------------- prices ----
def get_history(symbol: str, days: int = 150) -> pd.DataFrame:
    """Daily OHLC prices for the last `days` calendar days."""
    df = yf.download(symbol, period=f"{days}d", interval="1d", auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df[["Open", "High", "Low", "Close"]].dropna()


def get_price(symbol: str) -> float:
    """Latest traded price (may be ~15 min delayed on free data)."""
    df = yf.download(symbol, period="1d", interval="1m", progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if df.empty:
        df = get_history(symbol, 7)
    return float(df["Close"].dropna().iloc[-1])


def usd_dkk() -> float:
    """How many DKK one USD costs. Falls back to config value if the download fails."""
    try:
        return round(get_price("DKK=X"), 4)
    except Exception:
        return config.FALLBACK_USD_DKK


# ----------------------------------------------------------- market hours ----
def is_market_open(now: datetime | None = None) -> bool:
    """Simple check: Mon-Fri, 09:30-16:00 New York time. (Holidays are NOT
    known here - the Alpaca/IBKR brokers ask the broker instead.)"""
    now = (now or datetime.now(ZoneInfo(config.MARKET_TZ))).astimezone(ZoneInfo(config.MARKET_TZ))
    return now.weekday() < 5 and time(9, 30) <= now.time() < time(16, 0)


# ------------------------------------------------------------------- news ----
def _finnhub(path: str, **params):
    key = os.getenv("FINNHUB_API_KEY")
    if not key:
        raise RuntimeError("FINNHUB_API_KEY missing in .env")
    r = requests.get(f"{FINNHUB_URL}/{path}", params={**params, "token": key}, timeout=20)
    r.raise_for_status()
    return r.json()


def get_news_bundle(symbols: list, max_headlines: int = 8) -> dict:
    """Collect recent headlines per symbol, upcoming earnings and general market news.
    Kept short on purpose (fewer tokens = cheaper Claude calls)."""
    today = date.today()
    frm = (today - timedelta(days=2)).isoformat()
    bundle = {"symbols": {}, "market_news": [], "earnings_next_14d": []}
    for sym in symbols:
        items = _finnhub("company-news", symbol=sym, **{"from": frm, "to": today.isoformat()})
        bundle["symbols"][sym] = [
            {"headline": n.get("headline", "")[:200], "summary": n.get("summary", "")[:300],
             "source": n.get("source"), "url": n.get("url"),
             "time": datetime.fromtimestamp(n.get("datetime", 0)).isoformat(timespec="minutes")}
            for n in items[:max_headlines]
        ]
    general = _finnhub("news", category="general")
    bundle["market_news"] = [{"headline": n.get("headline", "")[:200], "source": n.get("source"),
                              "url": n.get("url")} for n in general[:10]]
    cal = _finnhub("calendar/earnings", **{"from": today.isoformat(),
                                           "to": (today + timedelta(days=14)).isoformat()})
    bundle["earnings_next_14d"] = [e for e in cal.get("earningsCalendar", []) if e.get("symbol") in symbols]
    return bundle
