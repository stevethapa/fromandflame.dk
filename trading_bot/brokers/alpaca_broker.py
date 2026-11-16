"""
alpaca_broker.py - Alpaca REST API (https://docs.alpaca.markets).

Keys in .env:  ALPACA_API_KEY, ALPACA_SECRET_KEY
Paper URL: https://paper-api.alpaca.markets   Live URL: https://api.alpaca.markets

Fractional shares: allowed, but Alpaca only accepts plain DAY market orders for
them - so stop-loss/take-profit is attached at the broker (bracket order) only
when the quantity is a whole number. Otherwise the bot itself watches the stop
every cycle (see coordinator.check_exits).
"""
import os

import requests

from brokers.base import Broker


class AlpacaBroker(Broker):
    name = "alpaca"

    def __init__(self, live: bool):
        self.base = "https://api.alpaca.markets" if live else "https://paper-api.alpaca.markets"
        key, secret = os.getenv("ALPACA_API_KEY"), os.getenv("ALPACA_SECRET_KEY")
        if not key or not secret:
            raise SystemExit("ALPACA_API_KEY / ALPACA_SECRET_KEY missing in .env")
        self.s = requests.Session()
        self.s.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})

    def _req(self, method, path, **kw):
        r = self.s.request(method, self.base + path, timeout=20, **kw)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json() if r.content else None

    def is_market_open(self) -> bool:
        return bool(self._req("GET", "/v2/clock")["is_open"])  # knows US holidays too

    def get_cash(self) -> float:
        return float(self._req("GET", "/v2/account")["cash"])

    def get_positions(self) -> dict:
        return {p["symbol"]: {"qty": float(p["qty"]), "avg_entry": float(p["avg_entry_price"]),
                              "price": float(p["current_price"])}
                for p in self._req("GET", "/v2/positions")}

    def submit_order(self, symbol, side, qty, client_order_id, stop_loss=None, take_profit=None):
        whole = float(qty).is_integer()
        body = {"symbol": symbol, "side": side, "type": "market", "client_order_id": client_order_id,
                "qty": str(int(qty)) if whole else f"{qty:.6f}",
                "time_in_force": "gtc" if whole else "day"}
        if side == "buy" and whole and stop_loss and take_profit:
            body.update(order_class="bracket",
                        stop_loss={"stop_price": f"{stop_loss:.2f}"},
                        take_profit={"limit_price": f"{take_profit:.2f}"})
        o = self._req("POST", "/v2/orders", json=body)
        return self._normalize(o)

    def get_order(self, client_order_id):
        o = self._req("GET", "/v2/orders:by_client_order_id", params={"client_order_id": client_order_id})
        return self._normalize(o) if o else None

    @staticmethod
    def _normalize(o):
        return {"order_id": o["id"], "client_order_id": o["client_order_id"], "symbol": o["symbol"],
                "side": o["side"], "qty": float(o.get("qty") or 0), "status": o["status"],
                "filled_qty": float(o.get("filled_qty") or 0),
                "filled_avg_price": float(o["filled_avg_price"]) if o.get("filled_avg_price") else None}

    def cancel_all_orders(self):
        self._req("DELETE", "/v2/orders")

    def close_all_positions(self):
        self._req("DELETE", "/v2/positions", params={"cancel_orders": "true"})
