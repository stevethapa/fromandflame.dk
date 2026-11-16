"""Tests for the News, Trader and Auditor agents and the Claude helper (llm.py)."""
import anthropic
import httpx2
import pytest
from conftest import FakeClaude

import config
import csv_log
import llm
from agents import auditor_agent, news_agent, trader_agent
from agents.news_agent import NewsReport, SymbolNews
from agents.trader_agent import Proposal, TradePlan
from brokers.sim_broker import SimBroker

BUNDLE = {"symbols": {"AAPL": [{"headline": "Apple beats"}], "MSFT": []},
          "market_news": [], "earnings_next_14d": []}


def news_report(sent=0.4):
    return NewsReport(market_summary="calm", symbols=[
        SymbolNews(symbol="AAPL", sentiment=sent, key_events=["beat"], confidence=0.7, sources=["x"]),
        SymbolNews(symbol="MSFT", sentiment=0.0, key_events=[], confidence=0.2, sources=[])])


# ---------------------------------------------------------------- news ----
def test_news_ok_and_logged():
    out = news_agent.run(BUNDLE, "t", FakeClaude({"NewsReport": news_report()}))
    assert out["symbols"]["AAPL"]["sentiment"] == 0.4
    rows = csv_log.read_csv("agent_log.csv")
    assert rows[-1]["agent"] == "news" and rows[-1]["status"] == "ok" and "Apple beats" in rows[-1]["input_json"]


def test_news_out_of_range_is_rejected():
    assert news_agent.run(BUNDLE, "t", FakeClaude({"NewsReport": news_report(sent=3.0)})) is None


def test_news_missing_symbol_is_rejected():
    r = news_report()
    r.symbols = r.symbols[:1]
    assert news_agent.run(BUNDLE, "t", FakeClaude({"NewsReport": r})) is None


# --------------------------------------------------------------- trader ---
def test_trader_returns_proposals():
    plan = TradePlan(market_view="up", proposals=[Proposal(
        symbol="AAPL", action="buy", quantity=0.1, stop_loss=95, take_profit=110, reasoning="r", confidence=0.6)])
    out = trader_agent.run({"market": {}}, "t", FakeClaude({"TradePlan": plan}))
    assert out[0]["symbol"] == "AAPL"


# ------------------------------------------------------- llm fail-safes ---
def test_api_error_returns_none():
    err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))
    assert trader_agent.run({}, "t", FakeClaude({"TradePlan": err})) is None
    assert "error" in csv_log.read_csv("agent_log.csv")[-1]["status"]


def test_invalid_json_returns_none():
    assert trader_agent.run({}, "t", FakeClaude({"TradePlan": ValueError("bad json")})) is None


def test_refusal_or_truncation_returns_none():
    assert trader_agent.run({}, "t", FakeClaude({"TradePlan": None}, stop_reason="refusal")) is None
    assert trader_agent.run({}, "t", FakeClaude({"TradePlan": None}, stop_reason="max_tokens")) is None


def test_cost_is_tracked():
    news_agent.run(BUNDLE, "t", FakeClaude({"NewsReport": news_report()}))
    # 2000 in * $0.10/M + 300 out * $0.50/M = $0.00035
    assert abs(csv_log.spent_today_usd() - 0.00035) < 1e-9


def test_budget_stops_calls(monkeypatch):
    monkeypatch.setattr(config, "DAILY_API_BUDGET_USD", 0.0001)
    fake = FakeClaude({"NewsReport": news_report()})
    with pytest.raises(llm.BudgetExceeded):
        news_agent.run(BUNDLE, "t", fake)
    assert fake.calls == []  # Claude was never called


# -------------------------------------------------------------- auditor ---
def test_auditor_flags_mismatches(tmp_path):
    b = SimBroker(1000, price_fn=lambda s: 100.0, path=str(tmp_path / "sim.json"))
    p = {"symbol": "AAPL", "action": "buy"}
    approved = {"proposal": p, "client_order_id": "c1", "decision": "APPROVE", "final_qty": 1.0}
    rejected = {"proposal": {"symbol": "MSFT", "action": "buy"}, "client_order_id": "c2",
                "decision": "REJECT", "final_qty": 0}
    # nothing executed -> approved trade missing
    assert any("no order found" in x for x in auditor_agent.cycle_audit([approved, rejected], {}, b))
    # wrong quantity filled + rejected trade sent anyway
    o1 = b.submit_order("AAPL", "buy", 0.5, "c1")
    o2 = b.submit_order("MSFT", "buy", 1.0, "c2")
    problems = auditor_agent.cycle_audit([approved, rejected], {"c1": o1, "c2": o2}, b)
    assert any("filled 0.5" in x for x in problems)
    assert any("REJECTED trade was sent" in x for x in problems)
    assert any("without approval" in x for x in problems)
