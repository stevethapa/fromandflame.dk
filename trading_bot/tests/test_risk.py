"""Tests for the RISK agent: hard-coded checks and the Claude review step."""
from conftest import FakeClaude

from agents import risk_agent
from agents.risk_agent import Review, RiskReviews, hard_check

CTX = {"prices": {"AAPL": 100.0, "MSFT": 100.0, "NVDA": 100.0, "AMZN": 100.0},
       "positions": {}, "cash_usd": 300.0, "equity_usd": 300.0,
       "day_start_equity_usd": 300.0, "start_capital_usd": 300.0}
# 2% of 300 = $6 max risk. 1 share with stop 95 = $5 risk -> OK.


def buy(sym="AAPL", qty=1.0, sl=95.0, tp=110.0):
    return {"symbol": sym, "action": "buy", "quantity": qty, "stop_loss": sl, "take_profit": tp,
            "reasoning": "test", "confidence": 0.5, "client_order_id": f"c-{sym}"}


def test_good_trade_passes():
    assert hard_check(buy(), CTX, []) == []


def test_stop_loss_required():
    assert any("stop-loss" in r for r in hard_check(buy(sl=None), CTX, []))
    assert any("stop-loss" in r for r in hard_check(buy(sl=101), CTX, []))


def test_max_2pct_risk():
    # 2 shares * $5 = $10 risk > $6
    assert any("risk" in r for r in hard_check(buy(qty=2.0), CTX, []))


def test_max_capital_and_no_leverage():
    ctx = {**CTX, "cash_usd": 50.0}
    assert any("cash" in r for r in hard_check(buy(qty=1.0, sl=99.0), ctx, []))
    ctx = {**CTX, "positions": {"MSFT": {"qty": 2.5, "avg_entry": 100.0, "price": 100.0}}}
    assert any("MAX_CAPITAL" in r for r in hard_check(buy(qty=1.0, sl=99.0), ctx, []))


def test_max_three_positions():
    held = {s: {"qty": 0.1, "avg_entry": 100.0, "price": 100.0} for s in ("MSFT", "NVDA", "AMZN")}
    assert any("max 3" in r for r in hard_check(buy(), {**CTX, "positions": held}, []))


def test_no_shorting():
    sell = {**buy(), "action": "sell", "stop_loss": None, "take_profit": None}
    assert any("no shorting" in r for r in hard_check(sell, CTX, []))
    ctx = {**CTX, "positions": {"AAPL": {"qty": 1.0, "avg_entry": 90.0, "price": 100.0}}}
    assert hard_check(sell, ctx, []) == []


def test_daily_loss_blocks_buys_not_sells():
    ctx = {**CTX, "equity_usd": 290.0, "positions": {"AAPL": {"qty": 1.0, "avg_entry": 90, "price": 100}}}
    assert any("daily loss" in r for r in hard_check(buy("MSFT"), ctx, []))
    sell = {**buy(), "action": "sell"}
    assert hard_check(sell, ctx, []) == []


def test_not_on_watchlist():
    assert any("watchlist" in r for r in hard_check(buy("TSLA"), {**CTX, "prices": {"TSLA": 100}}, []))


def test_claude_reduce_and_reject():
    fake = FakeClaude({"RiskReviews": RiskReviews(reviews=[
        Review(index=0, decision="REDUCE", size_multiplier=0.5, reasoning="weak", concerns=["thin news"]),
        Review(index=1, decision="REJECT", size_multiplier=0.0, reasoning="bad", concerns=[]),
    ])})
    d = risk_agent.review([buy("AAPL"), buy("MSFT")], CTX, {}, {}, "t", fake)
    assert d[0]["decision"] == "REDUCE" and d[0]["final_qty"] == 0.5
    assert d[1]["decision"] == "REJECT" and d[1]["final_qty"] == 0


def test_claude_cannot_increase_size():
    fake = FakeClaude({"RiskReviews": RiskReviews(reviews=[
        Review(index=0, decision="REDUCE", size_multiplier=5.0, reasoning="x", concerns=[])])})
    d = risk_agent.review([buy()], CTX, {}, {}, "t", fake)
    assert d[0]["final_qty"] == 1.0


def test_fail_safe_when_claude_fails():
    fake = FakeClaude({"RiskReviews": None}, stop_reason="refusal")
    d = risk_agent.review([buy()], CTX, {}, {}, "t", fake)
    assert d[0]["decision"] == "REJECT"


def test_hard_reject_never_reaches_claude():
    fake = FakeClaude({})
    d = risk_agent.review([buy(sl=None)], CTX, {}, {}, "t", fake)
    assert d[0]["decision"] == "REJECT" and fake.calls == []
