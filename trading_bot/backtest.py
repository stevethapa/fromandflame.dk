"""
backtest.py - test the RULES ONLY (no AI) on historical daily prices.

How it works (simple and honest):
  * Signals are calculated on each day's CLOSE.
  * Orders are filled at the NEXT day's OPEN  (no peeking into the future).
  * Stop-loss / take-profit are checked against each day's low/high.
    If both are hit on the same day we assume the stop hit first (pessimistic).
  * Same risk rules as the live bot: 2% risk per trade, max 3 positions,
    no leverage, plus fees on every order.
  * Compared with simply buying SPY on day one and holding.

Run:  python backtest.py                 (uses MAX_CAPITAL_DKK from config)
      python backtest.py --capital-usd 10000 --start 2021-01-01
"""
import argparse
import os

import pandas as pd
import yfinance as yf

import config
from strategy import add_indicators, signal

DATA_DIR = "data"


def load_prices(symbols, start, end) -> dict:
    """Download daily OHLC prices (cached in data/ so re-runs work offline)."""
    os.makedirs(DATA_DIR, exist_ok=True)
    out = {}
    for sym in symbols:
        path = os.path.join(DATA_DIR, f"{sym}_{start}_{end}.csv")
        if os.path.exists(path):
            df = pd.read_csv(path, index_col=0, parse_dates=True)
        else:
            df = yf.download(sym, start=start, end=end, auto_adjust=True, progress=False)
            if isinstance(df.columns, pd.MultiIndex):  # yfinance sometimes nests columns
                df.columns = df.columns.get_level_values(0)
            df = df[["Open", "High", "Low", "Close"]].dropna()
            df.to_csv(path)
        out[sym] = df
    return out


def fee(value_usd: float) -> float:
    """Cost of one order: minimum commission + percentage slippage."""
    return config.FEE_MIN_USD + abs(value_usd) * config.FEE_PCT / 100


def max_drawdown(equity: pd.Series) -> float:
    """Largest drop from a previous peak, in % (a negative number)."""
    return float(((equity / equity.cummax()) - 1).min() * 100)


def run(capital_usd: float, start: str, end: str):
    prices = load_prices(config.WATCHLIST + ["SPY"], start, end)
    spy = prices.pop("SPY")
    data = {s: add_indicators(df) for s, df in prices.items()}
    dates = spy.index

    cash = capital_usd
    positions = {}  # symbol -> dict(qty, entry, stop, tp)
    pending = []    # orders to fill at next open: (symbol, "buy"/"sell")
    trades = []     # closed trades: pnl in USD
    total_fees = 0.0
    curve = []

    for i, day in enumerate(dates):
        # --- 1) Fill yesterday's orders at today's open -----------------------
        for sym, side in pending:
            bar = data[sym].loc[day] if day in data[sym].index else None
            if bar is None:
                continue
            px = float(bar["Open"])
            if side == "sell" and sym in positions:
                p = positions.pop(sym)
                f = fee(p["qty"] * px)
                cash += p["qty"] * px - f
                total_fees += f
                trades.append(p["qty"] * (px - p["entry"]) - f - p["entry_fee"])
            elif side == "buy" and sym not in positions and len(positions) < config.MAX_OPEN_POSITIONS:
                equity_now = cash + sum(q["qty"] * float(data[s].loc[day, "Open"]) for s, q in positions.items()
                                        if day in data[s].index)
                stop = px * (1 - config.STOP_LOSS_PCT / 100)
                # Size so a stop-out loses at most RISK_PER_TRADE_PCT of equity...
                qty = (equity_now * config.RISK_PER_TRADE_PCT / 100) / (px - stop)
                # ...but never more than an equal 1/3 slice, and never more than our cash (no leverage).
                qty = min(qty, equity_now / config.MAX_OPEN_POSITIONS / px)
                f = fee(qty * px)
                qty = min(qty, (cash - f) / px)
                if qty * px < 5:  # too small to bother
                    continue
                cash -= qty * px + f
                total_fees += f
                positions[sym] = dict(qty=qty, entry=px, stop=stop, entry_fee=f,
                                      tp=px * (1 + config.TAKE_PROFIT_PCT / 100))
        pending = []

        # --- 2) Stop-loss / take-profit during the day -----------------------
        for sym in list(positions):
            if day not in data[sym].index:
                continue
            bar = data[sym].loc[day]
            p = positions[sym]
            exit_px = None
            if bar["Low"] <= p["stop"]:
                exit_px = min(float(bar["Open"]), p["stop"])   # gap down = worse fill
            elif bar["High"] >= p["tp"]:
                exit_px = max(float(bar["Open"]), p["tp"])
            if exit_px is not None:
                f = fee(p["qty"] * exit_px)
                cash += p["qty"] * exit_px - f
                total_fees += f
                trades.append(p["qty"] * (exit_px - p["entry"]) - f - p["entry_fee"])
                del positions[sym]

        # --- 3) End of day: value the portfolio and create tomorrow's orders --
        equity = cash + sum(p["qty"] * float(data[s].loc[day, "Close"])
                            for s, p in positions.items() if day in data[s].index)
        curve.append((day, equity))
        if i == len(dates) - 1:
            break
        for sym, df in data.items():
            if day not in df.index:
                continue
            sig = signal(df.loc[day])
            if sig == "sell" and sym in positions:
                pending.append((sym, "sell"))
            elif sig == "buy" and sym not in positions:
                pending.append((sym, "buy"))
        # Sells first so cash/slots are free for buys.
        pending.sort(key=lambda o: o[1] != "sell")

    equity = pd.Series(dict(curve))
    spy_equity = capital_usd - fee(capital_usd)
    spy_curve = spy["Close"] / spy["Open"].iloc[0] * spy_equity
    years = (dates[-1] - dates[0]).days / 365.25

    def stats(series):
        total = (series.iloc[-1] / capital_usd - 1) * 100
        cagr = ((series.iloc[-1] / capital_usd) ** (1 / years) - 1) * 100
        return total, cagr, max_drawdown(series)

    s_tot, s_cagr, s_dd = stats(equity)
    b_tot, b_cagr, b_dd = stats(spy_curve)
    wins = [t for t in trades if t > 0]

    print(f"\nBacktest {dates[0].date()} -> {dates[-1].date()}  ({years:.1f} years)")
    print(f"Watchlist: {', '.join(config.WATCHLIST)}   Start capital: ${capital_usd:,.0f}")
    print("-" * 62)
    print(f"{'':28}{'Strategy':>16}{'Buy & hold SPY':>18}")
    print(f"{'Total return':28}{s_tot:>15.1f}%{b_tot:>17.1f}%")
    print(f"{'Yearly return (CAGR)':28}{s_cagr:>15.1f}%{b_cagr:>17.1f}%")
    print(f"{'Max drawdown':28}{s_dd:>15.1f}%{b_dd:>17.1f}%")
    print(f"{'Final value (USD)':28}{equity.iloc[-1]:>16,.0f}{spy_curve.iloc[-1]:>18,.0f}")
    print(f"{'Closed trades':28}{len(trades):>16}")
    print(f"{'Win rate':28}{(len(wins) / len(trades) * 100 if trades else 0):>15.1f}%")
    print(f"{'Fees paid (USD)':28}{total_fees:>16,.2f}")
    print("-" * 62)
    pd.DataFrame({"strategy": equity, "spy": spy_curve}).to_csv(os.path.join(DATA_DIR, "backtest_equity.csv"))
    return dict(strategy_total=s_tot, spy_total=b_tot, win_rate=len(wins) / max(len(trades), 1),
                max_dd=s_dd, trades=len(trades), fees=total_fees)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital-usd", type=float, default=config.MAX_CAPITAL_DKK / config.FALLBACK_USD_DKK)
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default="2026-11-14")
    a = ap.parse_args()
    run(a.capital_usd, a.start, a.end)
