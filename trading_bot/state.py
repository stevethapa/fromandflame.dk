"""
state.py - the bot's memory between runs (saved in logs/state.json).

Tracks:
  * start_capital_usd   MAX_CAPITAL_DKK converted to USD on the very first run
  * baseline_account_usd  broker account value on the first run. The bot's own
                          equity = start_capital + (account value now - baseline).
                          -> Don't deposit/withdraw while the bot runs (or reset state).
  * day / day_start_equity_usd   for the -3% daily stop
  * stops               stop-loss / take-profit per open position
  * lots                DKK cost basis per position (average-cost method, for tax)
  * halted              True after the kill switch or the -15% limit
"""
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import config


def today() -> str:
    return datetime.now(ZoneInfo(config.MARKET_TZ)).date().isoformat()


def load() -> dict:
    if os.path.exists(config.STATE_FILE):
        with open(config.STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save(state: dict):
    os.makedirs(os.path.dirname(config.STATE_FILE), exist_ok=True)
    tmp = config.STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, config.STATE_FILE)  # atomic: never leaves a half-written file


def account_value(cash: float, positions: dict) -> float:
    return cash + sum(p["qty"] * p["price"] for p in positions.values())


def init(usd_dkk: float, cash: float, positions: dict) -> dict:
    """Load state, creating it on the first run."""
    state = load()
    if not state:
        state = {
            "start_capital_usd": round(config.MAX_CAPITAL_DKK / usd_dkk, 2),
            "baseline_account_usd": account_value(cash, positions),
            "day": None,
            "day_start_equity_usd": None,
            "stops": {},
            "lots": {},
            "halted": False,
            "halt_reason": "",
            "last_report_day": None,
        }
        save(state)
    return state


def equity_usd(state: dict, cash: float, positions: dict) -> float:
    return state["start_capital_usd"] + account_value(cash, positions) - state["baseline_account_usd"]


def roll_day(state: dict, equity: float) -> bool:
    """Start a new trading day if the date changed. Returns True if it did."""
    if state.get("day") != today():
        state["day"] = today()
        state["day_start_equity_usd"] = equity
        save(state)
        return True
    return False


def halt(state: dict, reason: str):
    state["halted"] = True
    state["halt_reason"] = reason
    save(state)
