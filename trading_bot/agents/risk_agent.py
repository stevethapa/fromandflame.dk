"""
risk_agent.py - RISK AGENT (the gatekeeper).

Step A: HARD-CODED Python checks. Always run first. AI can't override them.
Step B: Claude reviews the trades that passed step A and may APPROVE,
        REJECT or REDUCE (never increase) the size.
Only trades approved by BOTH steps are sent to the broker.

Test the hard checks alone (free):   python -m pytest tests/test_risk.py -v
"""
import math
from typing import Literal

from pydantic import BaseModel

import config
from llm import ask_claude


# =========================================================== A) hard checks ==
def hard_check(p: dict, ctx: dict, accepted: list) -> list:
    """Return a list of reasons to reject (empty list = passes).

    ctx keys: prices, positions, cash_usd, equity_usd, day_start_equity_usd, start_capital_usd
    accepted: proposals already approved earlier in this same cycle
    """
    reasons = []
    sym, qty = p["symbol"], p["quantity"]
    price = ctx["prices"].get(sym)
    positions = ctx["positions"]

    if sym not in config.WATCHLIST:
        reasons.append(f"{sym} is not on the watchlist (stocks only, no options)")
    if p["action"] not in ("buy", "sell"):
        reasons.append("action must be buy or sell")
    if not isinstance(qty, (int, float)) or not math.isfinite(qty) or qty <= 0:
        reasons.append("quantity must be a positive number")
    if not price or price <= 0:
        reasons.append("no valid current price")
    if reasons:
        return reasons

    if p["action"] == "sell":
        held = positions.get(sym, {}).get("qty", 0)
        if qty > held + 1e-9:
            reasons.append(f"cannot sell {qty} {sym}: only {held} held (no shorting)")
        return reasons

    # ---- buys only below ----
    max_capital = ctx["start_capital_usd"]
    if ctx["equity_usd"] <= ctx["day_start_equity_usd"] * (1 - config.DAILY_LOSS_STOP_PCT / 100):
        reasons.append(f"daily loss limit -{config.DAILY_LOSS_STOP_PCT}% reached: no new buys today")
    sl, tp = p.get("stop_loss"), p.get("take_profit")
    if sl is None or not 0 < sl < price:
        reasons.append("stop-loss is required and must be below the current price")
    if tp is not None and tp <= price:
        reasons.append("take-profit must be above the current price")
    if sym in positions or any(a["symbol"] == sym for a in accepted):
        reasons.append(f"already holding/buying {sym}")
    open_count = len(positions) + sum(1 for a in accepted if a["action"] == "buy")
    if open_count >= config.MAX_OPEN_POSITIONS:
        reasons.append(f"max {config.MAX_OPEN_POSITIONS} open positions")
    if sl is not None and 0 < sl < price:
        risk = qty * (price - sl)
        max_risk = max_capital * config.RISK_PER_TRADE_PCT / 100
        if risk > max_risk + 1e-6:
            reasons.append(f"risk ${risk:.2f} > {config.RISK_PER_TRADE_PCT}% of capital (${max_risk:.2f})")
    cost = qty * price
    invested = sum(x["qty"] * x["avg_entry"] for x in positions.values())
    invested += sum(a["quantity"] * ctx["prices"][a["symbol"]] for a in accepted if a["action"] == "buy")
    if invested + cost > max_capital + 1e-6:
        reasons.append(f"would use ${invested + cost:.2f} > MAX_CAPITAL ${max_capital:.2f}")
    if cost > ctx["cash_usd"] + 1e-6:
        reasons.append("not enough cash (no leverage allowed)")
    return reasons


# ======================================================== B) Claude review ==
SYSTEM = """You are the Risk Agent in a cautious, long-only US stock trading system.
The trades below already passed hard-coded limits. Review the Trader Agent's reasoning
and decide for each trade (by its index):
- APPROVE: reasoning is sound and consistent with indicators and news
- REDUCE: idea is OK but confidence or evidence is weak -> size_multiplier between 0.1 and 0.9
- REJECT: factual mistakes (numbers that don't match the data), conflicts with the news
  (e.g. buying into strongly negative news or right before earnings), overconfidence
  (high confidence with thin evidence), or anything you are unsure about.
When in doubt, REJECT - missing a trade costs nothing, a bad trade costs money.
Sells that close an existing position should normally be approved.
List concrete concerns. size_multiplier is 1.0 for APPROVE and 0.0 for REJECT."""


class Review(BaseModel):
    index: int
    decision: Literal["APPROVE", "REJECT", "REDUCE"]
    size_multiplier: float
    reasoning: str
    concerns: list[str]


class RiskReviews(BaseModel):
    reviews: list[Review]


def review(proposals: list, ctx: dict, news: dict, market: dict, cycle_id: str = "", client=None) -> list:
    """Run A then B. Returns one decision dict per proposal:
    {"proposal", "client_order_id", "decision": APPROVE/REJECT/REDUCE, "final_qty", "reasons"}"""
    decisions, accepted = [], []
    for p in proposals:
        reasons = hard_check(p, ctx, accepted)
        d = {"proposal": p, "client_order_id": p["client_order_id"], "final_qty": 0.0,
             "decision": "REJECT" if reasons else "PENDING", "reasons": ["HARD: " + r for r in reasons]}
        if not reasons:
            accepted.append(p)
        decisions.append(d)

    pending = [d for d in decisions if d["decision"] == "PENDING"]
    if not pending:
        return decisions

    payload = {
        "trades": [{"index": i, **d["proposal"], "current_price": ctx["prices"][d["proposal"]["symbol"]]}
                   for i, d in enumerate(pending)],
        "market": {d["proposal"]["symbol"]: market.get(d["proposal"]["symbol"]) for d in pending},
        "news": {d["proposal"]["symbol"]: news.get(d["proposal"]["symbol"]) for d in pending},
    }
    result = ask_claude("risk", SYSTEM, payload, RiskReviews, cycle_id, client)
    by_index = {r.index: r for r in result.reviews} if result else {}

    for i, d in enumerate(pending):
        r = by_index.get(i)
        if r is None:  # fail safe: no valid review -> reject
            d.update(decision="REJECT", reasons=d["reasons"] + ["AI: no valid risk review"])
            continue
        mult = 1.0 if r.decision == "APPROVE" else min(max(r.size_multiplier, 0.0), 1.0)
        qty = round(d["proposal"]["quantity"] * mult, 4) if r.decision != "REJECT" else 0.0
        decision = r.decision if qty > 0 else "REJECT"
        d.update(decision=decision, final_qty=qty,
                 reasons=d["reasons"] + [f"AI: {r.reasoning}"] + [f"AI concern: {c}" for c in r.concerns])
    return decisions
