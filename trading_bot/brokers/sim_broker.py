"""
sim_broker.py - a tiny paper broker that runs on your own computer.

No account needed. Orders fill instantly at the latest Yahoo price.
Everything is saved in logs/sim_broker.json so it survives restarts.
Great for testing the whole bot before connecting a real broker.
"""
import json
import os
import uuid

import config
import market_data
from brokers.base import Broker

SIM_FILE = os.path.join(config.LOG_DIR, "sim_broker.json")


class SimBroker(Broker):
    name = "sim"

    def __init__(self, start_cash_usd: float, price_fn=None, path: str = SIM_FILE):
        self.price_fn = price_fn or market_data.get_price
        self.path = path
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.book = json.load(f)
        else:
            self.book = {"cash": start_cash_usd, "positions": {}, "orders": []}
            self._save()

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.book, f, indent=2)

    def is_market_open(self) -> bool:
        return market_data.is_market_open()

    def get_cash(self) -> float:
        return self.book["cash"]

    def get_positions(self) -> dict:
        out = {}
        for sym, p in self.book["positions"].items():
            out[sym] = {"qty": p["qty"], "avg_entry": p["avg_entry"], "price": self.price_fn(sym)}
        return out

    def submit_order(self, symbol, side, qty, client_order_id, stop_loss=None, take_profit=None):
        price = self.price_fn(symbol)
        order = {"order_id": str(uuid.uuid4()), "client_order_id": client_order_id, "symbol": symbol,
                 "side": side, "qty": qty, "status": "rejected", "filled_qty": 0.0, "filled_avg_price": None}
        pos = self.book["positions"].get(symbol)
        if side == "buy" and qty * price <= self.book["cash"] + 1e-9:
            old_qty = pos["qty"] if pos else 0.0
            old_cost = old_qty * pos["avg_entry"] if pos else 0.0
            new_qty = old_qty + qty
            self.book["positions"][symbol] = {"qty": new_qty, "avg_entry": (old_cost + qty * price) / new_qty}
            self.book["cash"] -= qty * price
            order.update(status="filled", filled_qty=qty, filled_avg_price=price)
        elif side == "sell" and pos and qty <= pos["qty"] + 1e-9:  # never sell more than we own
            pos["qty"] -= qty
            if pos["qty"] <= 1e-9:
                del self.book["positions"][symbol]
            self.book["cash"] += qty * price
            order.update(status="filled", filled_qty=qty, filled_avg_price=price)
        self.book["orders"].append(order)
        self._save()
        return order

    def get_order(self, client_order_id):
        for o in reversed(self.book["orders"]):
            if o["client_order_id"] == client_order_id:
                return o
        return None

    def cancel_all_orders(self):
        pass  # sim orders fill instantly, nothing is ever left open

    def close_all_positions(self):
        for sym, p in list(self.book["positions"].items()):
            self.submit_order(sym, "sell", p["qty"], f"kill-{uuid.uuid4().hex[:8]}")
