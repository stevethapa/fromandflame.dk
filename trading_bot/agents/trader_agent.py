"""
trader_agent.py - TRADER AGENT. Looks at prices, indicators and news and
PROPOSES trades as JSON. It cannot place orders - the Risk agent decides.

Test it alone with made-up data (costs a fraction of a cent):
    python -m agents.trader_agent
"""
from typing import Literal

from pydantic import BaseModel

import config
from llm import ask_claude

SYSTEM = f"""You are the Trader Agent in a cautious, long-only US stock trading system.
You PROPOSE trades; a separate Risk Agent and hard-coded limits decide what is executed.

Strategy baseline (each symbol's 'rule_signal' already applies it):
  buy  when MA20 > MA50, close > MA20 and RSI14 < {config.RSI_MAX_ENTRY}
  sell when MA20 < MA50 or RSI14 > {config.RSI_EXIT}
You may skip a rule signal if the news is clearly against it (e.g. negative sentiment
with high confidence, or earnings within 2 days). Do not trade against the rules
just because of news. Proposing nothing is a perfectly good answer.

Hard limits (proposals breaking them are rejected automatically):
- long only: 'sell' only closes a position listed in open_positions (quantity <= held)
- 'buy' only for symbols NOT already held, at most {config.MAX_OPEN_POSITIONS} positions in total
- every buy needs stop_loss below the current price (default {config.STOP_LOSS_PCT}% below)
  and take_profit above it (default {config.TAKE_PROFIT_PCT}% above)
- quantity * (price - stop_loss) must be <= max_risk_per_trade_usd
- quantity * price must be <= max_position_usd
Fractional quantities are allowed (round to 4 decimals).

For each proposal give: symbol, action, quantity, stop_loss, take_profit, a short
reasoning that mentions the indicators AND the news, and confidence 0.0-1.0.
For 'sell' proposals set stop_loss and take_profit to null."""


class Proposal(BaseModel):
    symbol: str
    action: Literal["buy", "sell"]
    quantity: float
    stop_loss: float | None
    take_profit: float | None
    reasoning: str
    confidence: float


class TradePlan(BaseModel):
    proposals: list[Proposal]
    market_view: str


def run(context: dict, cycle_id: str = "", client=None) -> list | None:
    """context = market snapshot, news, open positions and limits (built by the coordinator).
    Returns a list of proposal dicts, [] for 'no trades', or None on failure."""
    plan = ask_claude("trader", SYSTEM, context, TradePlan, cycle_id, client)
    if plan is None:
        return None
    return [p.model_dump() for p in plan.proposals]


if __name__ == "__main__":
    import json
    from dotenv import load_dotenv
    load_dotenv()
    demo = {
        "market": {"AAPL": {"close": 230.0, "ma20": 225.0, "ma50": 218.0, "rsi14": 58.0,
                            "rule_signal": "buy", "change_5d_pct": 1.2}},
        "news": {"AAPL": {"sentiment": 0.3, "key_events": ["New product launch"], "confidence": 0.6}},
        "open_positions": {}, "cash_usd": 290.0,
        "max_risk_per_trade_usd": 5.8, "max_position_usd": 96.0,
    }
    print(json.dumps(run(demo, "manual-test"), indent=2))
