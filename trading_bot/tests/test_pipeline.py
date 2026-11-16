"""End-to-end test: the full coordinator cycle with the simulator broker and a
fake Claude. News -> Trader -> Risk -> Broker -> Auditor, plus safety stops."""
from conftest import FakeClaude, uptrend_history

import config
import coordinator
import csv_log
import state as S
from agents.news_agent import NewsReport, SymbolNews
from agents.risk_agent import Review, RiskReviews
from agents.trader_agent import Proposal, TradePlan
from brokers.sim_broker import SimBroker

FX = 7.0
PRICES = {"AAPL": 100.0, "MSFT": 100.0, "NVDA": 100.0, "AMZN": 100.0}


def news_fn(symbols):
    return {"symbols": {s: [{"headline": f"{s} news"}] for s in symbols}, "market_news": [], "earnings_next_14d": []}


def fake_claude(proposals, reviews):
    return FakeClaude({
        "NewsReport": NewsReport(market_summary="ok", symbols=[
            SymbolNews(symbol=s, sentiment=0.2, key_events=[], confidence=0.5, sources=[]) for s in PRICES]),
        "TradePlan": TradePlan(market_view="up", proposals=proposals),
        "RiskReviews": RiskReviews(reviews=reviews),
    })


def setup(tmp_path):
    broker = SimBroker(2000 / FX, price_fn=lambda s: PRICES[s], path=str(tmp_path / "sim.json"))
    st = S.init(FX, broker.get_cash(), broker.get_positions())
    return broker, st


def run(broker, st, client):
    return coordinator.run_cycle(broker, st, client, news_fn=news_fn,
                                 history_fn=lambda s: uptrend_history(PRICES[s]), fx=FX)


def test_full_cycle_buys_and_logs(tmp_path):
    broker, st = setup(tmp_path)
    good = Proposal(symbol="AAPL", action="buy", quantity=0.5, stop_loss=95, take_profit=110,
                    reasoning="uptrend", confidence=0.6)
    no_stop = Proposal(symbol="MSFT", action="buy", quantity=0.5, stop_loss=None, take_profit=110,
                       reasoning="yolo", confidence=0.99)
    client = fake_claude([good, no_stop], [Review(index=0, decision="APPROVE", size_multiplier=1,
                                                  reasoning="fine", concerns=[])])
    result = run(broker, st, client)
    assert "1 sent" in result and "0 audit flags" in result
    assert broker.get_positions()["AAPL"]["qty"] == 0.5
    assert "MSFT" not in broker.get_positions()          # hard check blocked it
    order = csv_log.read_csv("orders.csv")[-1]
    assert order["symbol"] == "AAPL" and order["value_dkk"] == "350.0"  # 0.5*100*7
    agents_called = {r["agent"] for r in csv_log.read_csv("agent_log.csv")}
    assert {"news", "trader", "risk", "auditor"} <= agents_called


def test_invalid_trader_output_skips_trading(tmp_path):
    broker, st = setup(tmp_path)
    client = fake_claude([], [])
    client.answers["TradePlan"] = ValueError("invalid json")
    assert run(broker, st, client) == "skip: trader agent failed"
    assert broker.get_positions() == {}


def test_stop_loss_exit_runs_without_ai(tmp_path):
    broker, st = setup(tmp_path)
    broker.submit_order("AAPL", "buy", 0.5, "manual")
    st["stops"]["AAPL"] = {"stop_loss": 95.0, "take_profit": 110.0}
    st["lots"]["AAPL"] = {"qty": 0.5, "cost_dkk": 350.0}
    PRICES["AAPL"] = 94.0
    try:
        client = fake_claude([], [])
        client.answers["NewsReport"] = RuntimeError("API down")  # AI broken -> exits must still work
        run(broker, st, client)
        assert "AAPL" not in broker.get_positions()
        sell = csv_log.read_csv("orders.csv")[-1]
        assert sell["side"] == "sell" and "stop-loss" in sell["note"]
        assert float(sell["realized_pnl_dkk"]) == round(0.5 * 94 * FX - 350.0, 2)
    finally:
        PRICES["AAPL"] = 100.0


def test_total_loss_kill_switch(tmp_path):
    broker, st = setup(tmp_path)
    broker.submit_order("AAPL", "buy", 2.5, "manual")   # $250 of ~$286
    st["stops"]["AAPL"] = {"stop_loss": 1.0, "take_profit": 1000.0}  # don't let the stop fire first
    PRICES["AAPL"] = 80.0  # -$50 = about -17%
    try:
        assert run(broker, st, fake_claude([], [])) == "killed"
        assert broker.get_positions() == {}
        assert S.load()["halted"] is True
        assert run(broker, S.load(), fake_claude([], [])) == "halted"
    finally:
        PRICES["AAPL"] = 100.0


def test_budget_reached_skips(tmp_path, monkeypatch):
    broker, st = setup(tmp_path)
    monkeypatch.setattr(config, "DAILY_API_BUDGET_USD", 0.0)
    assert run(broker, st, fake_claude([], [])) == "skip: budget reached"


def test_daily_report(tmp_path):
    broker, st = setup(tmp_path)
    from agents.auditor_agent import DailyReport
    client = FakeClaude({"DailyReport": DailyReport(headline="Quiet day", trades_explained="none",
                                                    mistakes=[], lessons=["patience"])})
    S.roll_day(st, 285.0)
    from agents import auditor_agent
    text = auditor_agent.daily_report(st, S.equity_usd(st, broker.get_cash(), {}), FX, client)
    assert "Quiet day" in text and "Claude API cost" in text
