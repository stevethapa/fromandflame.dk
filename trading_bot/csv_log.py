"""
csv_log.py - append-only CSV logs.

  logs/agent_log.csv  every agent input + output (+ tokens and cost)
  logs/orders.csv     every order sent to the broker, with DKK values
  logs/api_cost.csv   one row per Claude call (used for the daily budget)

Keep logs/ for your Danish tax return: orders.csv has date, quantity, price in
USD, the USD/DKK rate used and the value in DKK for every buy and sell.
"""
import csv
import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import config

AGENT_FIELDS = ["time_utc", "time_local", "cycle_id", "agent", "model", "status",
                "input_json", "output_json", "input_tokens", "output_tokens", "cost_usd"]
ORDER_FIELDS = ["time_utc", "time_local", "cycle_id", "mode", "broker", "symbol", "side",
                "qty", "status", "fill_qty", "fill_price_usd", "value_usd", "usd_dkk",
                "value_dkk", "realized_pnl_usd", "realized_pnl_dkk", "stop_loss",
                "take_profit", "broker_order_id", "client_order_id", "note"]
COST_FIELDS = ["time_utc", "date_utc", "agent", "model", "input_tokens", "output_tokens", "cost_usd"]


def now_stamps():
    """Current time as (UTC iso string, local Copenhagen iso string)."""
    utc = datetime.now(timezone.utc)
    return utc.isoformat(timespec="seconds"), utc.astimezone(ZoneInfo(config.LOCAL_TZ)).isoformat(timespec="seconds")


def _append(filename: str, fields: list, row: dict):
    os.makedirs(config.LOG_DIR, exist_ok=True)
    path = os.path.join(config.LOG_DIR, filename)
    new_file = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new_file:
            writer.writeheader()
        writer.writerow(row)


def _to_json(obj) -> str:
    try:
        return json.dumps(obj, default=str, ensure_ascii=False)
    except Exception:
        return str(obj)


def log_agent(cycle_id, agent, model, status, input_obj, output_obj,
              input_tokens=0, output_tokens=0, cost_usd=0.0):
    utc, local = now_stamps()
    _append("agent_log.csv", AGENT_FIELDS, dict(
        time_utc=utc, time_local=local, cycle_id=cycle_id, agent=agent, model=model,
        status=status, input_json=_to_json(input_obj), output_json=_to_json(output_obj),
        input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=f"{cost_usd:.6f}"))


def log_order(**row):
    row["time_utc"], row["time_local"] = now_stamps()
    _append("orders.csv", ORDER_FIELDS, row)


def log_cost(agent, model, input_tokens, output_tokens, cost_usd):
    utc, _ = now_stamps()
    _append("api_cost.csv", COST_FIELDS, dict(
        time_utc=utc, date_utc=utc[:10], agent=agent, model=model,
        input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=f"{cost_usd:.6f}"))


def read_csv(filename: str) -> list:
    path = os.path.join(config.LOG_DIR, filename)
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def spent_today_usd() -> float:
    today = datetime.now(timezone.utc).date().isoformat()
    return sum(float(r["cost_usd"]) for r in read_csv("api_cost.csv") if r["date_utc"] == today)
