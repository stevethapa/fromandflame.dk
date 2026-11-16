"""
ibkr_broker.py - Interactive Brokers via the `ib_async` package.

Setup (see README):
  1. Install TWS or IB Gateway on your PC and log in (paper or live).
  2. In TWS: Settings > API > enable "ActiveX and Socket Clients".
  3. pip install ib_async   (inside the project's .venv)
Ports: TWS paper 7497, TWS live 7496 (IB Gateway: 4002 paper / 4001 live).

NOTE: this module could not be tested in the build environment (it needs your
running TWS). Test it in PAPER mode first. It trades WHOLE shares only, and
after a buy it places a GTC stop-loss order at IBKR so the stop works even if
the bot is switched off.
"""
import math
import os

from brokers.base import Broker


class IBKRBroker(Broker):
    name = "ibkr"

    def __init__(self, live: bool):
        from ib_async import IB  # imported here so other brokers work without it
        self.ib = IB()
        port = int(os.getenv("IBKR_PORT", "7496" if live else "7497"))
        self.ib.connect(os.getenv("IBKR_HOST", "127.0.0.1"), port, clientId=int(os.getenv("IBKR_CLIENT_ID", "7")))

    def _stock(self, symbol):
        from ib_async import Stock
        c = Stock(symbol, "SMART", "USD")
        self.ib.qualifyContracts(c)
        return c

    def is_market_open(self) -> bool:
        import market_data
        return market_data.is_market_open()

    def get_cash(self) -> float:
        for v in self.ib.accountSummary():
            if v.tag == "TotalCashValue" and v.currency in ("USD", "BASE"):
                return float(v.value)
        return 0.0

    def get_positions(self) -> dict:
        import market_data
        out = {}
        for p in self.ib.positions():
            if p.position:
                sym = p.contract.symbol
                out[sym] = {"qty": float(p.position), "avg_entry": float(p.avgCost),
                            "price": market_data.get_price(sym)}
        return out

    def submit_order(self, symbol, side, qty, client_order_id, stop_loss=None, take_profit=None):
        from ib_async import MarketOrder, StopOrder
        qty = math.floor(qty)  # whole shares only
        result = {"order_id": None, "client_order_id": client_order_id, "symbol": symbol, "side": side,
                  "qty": qty, "status": "rejected", "filled_qty": 0.0, "filled_avg_price": None}
        if qty < 1:
            result["status"] = "rejected: less than 1 whole share"
            return result
        contract = self._stock(symbol)
        order = MarketOrder("BUY" if side == "buy" else "SELL", qty)
        order.orderRef = client_order_id
        trade = self.ib.placeOrder(contract, order)
        for _ in range(30):  # wait up to ~30 s for the fill
            self.ib.sleep(1)
            if trade.isDone():
                break
        st = trade.orderStatus
        result.update(order_id=str(trade.order.orderId), status=st.status.lower(),
                      filled_qty=float(st.filled), filled_avg_price=float(st.avgFillPrice) or None)
        if side == "buy" and stop_loss and st.filled:
            stop = StopOrder("SELL", st.filled, round(stop_loss, 2), tif="GTC")
            stop.orderRef = client_order_id + "-stop"
            self.ib.placeOrder(contract, stop)
        if side == "sell":  # remove the old protective stop for this symbol
            for t in self.ib.openTrades():
                if t.contract.symbol == symbol and t.order.orderType == "STP":
                    self.ib.cancelOrder(t.order)
        return result

    def get_order(self, client_order_id):
        for t in self.ib.trades():
            if t.order.orderRef == client_order_id:
                st = t.orderStatus
                return {"order_id": str(t.order.orderId), "client_order_id": client_order_id,
                        "symbol": t.contract.symbol, "side": t.order.action.lower(),
                        "qty": float(t.order.totalQuantity), "status": st.status.lower(),
                        "filled_qty": float(st.filled), "filled_avg_price": float(st.avgFillPrice) or None}
        return None

    def cancel_all_orders(self):
        self.ib.reqGlobalCancel()

    def close_all_positions(self):
        from ib_async import MarketOrder
        self.cancel_all_orders()
        for p in self.ib.positions():
            if p.position > 0:
                self.ib.placeOrder(self._stock(p.contract.symbol), MarketOrder("SELL", p.position))
        self.ib.sleep(5)
