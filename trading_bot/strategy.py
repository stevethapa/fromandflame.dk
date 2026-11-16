"""
strategy.py - indicators and the simple rule-based strategy.

The SAME rules are used by:
  * backtest.py   (to test them on historical data, no AI)
  * the Trader agent (it sees the rule signal as a starting point)

Rules (long only):
  BUY  when  MA20 > MA50  and  close > MA20  and  RSI < 70
  SELL when  MA20 < MA50  or   RSI > 80
  plus a 5% stop-loss and a 10% take-profit.
"""
import pandas as pd

import config


def rsi(close: pd.Series, period: int = config.RSI_PERIOD) -> pd.Series:
    """Relative Strength Index (Wilder's version). 0-100; >70 = 'overbought'."""
    change = close.diff()
    gain = change.clip(lower=0)
    loss = -change.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Take a price table with a 'Close' column and add ma_fast, ma_slow, rsi."""
    df = df.copy()
    df["ma_fast"] = df["Close"].rolling(config.MA_FAST).mean()
    df["ma_slow"] = df["Close"].rolling(config.MA_SLOW).mean()
    df["rsi"] = rsi(df["Close"])
    return df


def signal(row) -> str:
    """Return 'buy', 'sell' or 'hold' for one row that has indicators."""
    if pd.isna(row["ma_slow"]) or pd.isna(row["rsi"]):
        return "hold"  # not enough history yet
    if row["ma_fast"] > row["ma_slow"] and row["Close"] > row["ma_fast"] and row["rsi"] < config.RSI_MAX_ENTRY:
        return "buy"
    if row["ma_fast"] < row["ma_slow"] or row["rsi"] > config.RSI_EXIT:
        return "sell"
    return "hold"


def snapshot(df: pd.DataFrame) -> dict:
    """Latest indicator values as a small dict (what the Trader agent sees)."""
    df = add_indicators(df)
    last = df.iloc[-1]
    return {
        "close": round(float(last["Close"]), 2),
        "ma20": round(float(last["ma_fast"]), 2),
        "ma50": round(float(last["ma_slow"]), 2),
        "rsi14": round(float(last["rsi"]), 1),
        "rule_signal": signal(last),
        "change_5d_pct": round(float(df["Close"].pct_change(5).iloc[-1] * 100), 2),
    }
