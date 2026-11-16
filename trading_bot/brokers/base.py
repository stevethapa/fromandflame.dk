"""
base.py - the list of things every broker must be able to do.

Shapes used everywhere:
  positions: {"AAPL": {"qty": 0.25, "avg_entry": 300.0, "price": 310.0}, ...}
  order:     {"order_id": "...", "client_order_id": "...", "symbol": "AAPL",
              "side": "buy", "status": "filled", "filled_qty": 0.25,
              "filled_avg_price": 301.2}
"""


class Broker:
    name = "base"

    def is_market_open(self) -> bool: ...
    def get_cash(self) -> float: ...
    def get_positions(self) -> dict: ...

    def submit_order(self, symbol: str, side: str, qty: float, client_order_id: str,
                     stop_loss: float | None = None, take_profit: float | None = None) -> dict:
        """Market order. Long only: 'sell' may only close shares we own."""
        ...

    def get_order(self, client_order_id: str) -> dict | None: ...
    def cancel_all_orders(self): ...
    def close_all_positions(self): ...
