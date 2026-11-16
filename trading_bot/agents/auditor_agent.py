"""
auditor_agent.py - AUDITOR AGENT.

1) After every cycle (plain Python, no AI needed - it's pure bookkeeping):
   proposed vs approved vs actually executed at the broker. Any mismatch is flagged.
2) End of day: Python calculates the numbers (P&L, trades, API cost), then Claude
   writes the explanation (reasons, mistakes, lessons). The report is sent to you.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel

import config
import csv_log
from llm import BudgetExceeded, ask_claude


# ============================================================ 1) per cycle ==
def cycle_audit(decisions: list, executions: dict, broker) -> list:
    """decisions: from risk_agent.review. executions: {client_order_id: order dict}.
    Returns a list of human-readable mismatch messages (empty = all good)."""
    problems = []
    for d in decisions:
        cid, p = d["client_order_id"], d["proposal"]
        at_broker = broker.get_order(cid)
        if d["decision"] in ("APPROVE", "REDUCE"):
            if at_broker is None:
                problems.append(f"{p['symbol']}: approved but no order found at broker ({cid})")
                continue
            if at_broker["symbol"] != p["symbol"] or at_broker["side"] != p["action"]:
                problems.append(f"{p['symbol']}: broker order symbol/side differs from approval ({cid})")
            if at_broker["status"] != "filled":
                problems.append(f"{p['symbol']}: order status is '{at_broker['status']}', not filled ({cid})")
            elif abs(at_broker["filled_qty"] - d["final_qty"]) > 1e-4:
                problems.append(f"{p['symbol']}: approved qty {d['final_qty']} but filled "
                                f"{at_broker['filled_qty']} ({cid})")
        elif at_broker is not None:
            problems.append(f"{p['symbol']}: REJECTED trade was sent to the broker anyway! ({cid})")
    approved_ids = {d["client_order_id"] for d in decisions if d["decision"] in ("APPROVE", "REDUCE")}
    for cid in executions:
        if cid not in approved_ids and not cid.startswith("exit-"):
            problems.append(f"order {cid} executed without approval")
    return problems


# ============================================================ 2) end of day ==
SYSTEM = """You are the Auditor Agent of a small automated stock trading bot.
Write today's end-of-day review for the owner, a beginner. The numbers in 'facts'
are calculated by code and are correct - do not change or recompute them.
Explain in plain language: what was traded and why (from the agents' reasoning),
mistakes or warning signs (rejected trades, mismatches, errors, rule-breaking ideas,
overconfidence), and 1-3 lessons. Be honest and brief."""


class DailyReport(BaseModel):
    headline: str
    trades_explained: str
    mistakes: list[str]
    lessons: list[str]


def daily_facts(state: dict, equity_usd: float, usd_dkk: float, day: str) -> dict:
    """Collect today's numbers from the CSV logs (pure Python)."""
    orders = [o for o in csv_log.read_csv("orders.csv") if o["time_local"].startswith(day)]
    agent_rows = [r for r in csv_log.read_csv("agent_log.csv") if r["time_local"].startswith(day)]
    api_cost = sum(float(r["cost_usd"]) for r in csv_log.read_csv("api_cost.csv") if r["time_utc"].startswith(day))
    day_pnl = equity_usd - (state.get("day_start_equity_usd") or equity_usd)
    total_pnl = equity_usd - state["start_capital_usd"]
    return {
        "date": day,
        "equity_usd": round(equity_usd, 2),
        "equity_dkk": round(equity_usd * usd_dkk, 2),
        "day_pnl_usd": round(day_pnl, 2),
        "day_pnl_dkk": round(day_pnl * usd_dkk, 2),
        "total_pnl_usd": round(total_pnl, 2),
        "total_pnl_pct": round(total_pnl / state["start_capital_usd"] * 100, 2),
        "orders": [{k: o[k] for k in ("time_local", "symbol", "side", "qty", "status", "fill_price_usd",
                                      "value_dkk", "realized_pnl_dkk", "note")} for o in orders],
        "errors_or_invalid_agent_calls": sum(1 for r in agent_rows if r["status"] != "ok"),
        "audit_flags": [r["output_json"] for r in agent_rows if r["agent"] == "auditor" and r["status"] != "ok"],
        "claude_api_cost_usd": round(api_cost, 4),
        "halted": state.get("halted"), "halt_reason": state.get("halt_reason"),
    }


def daily_report(state: dict, equity_usd: float, usd_dkk: float, client=None) -> str:
    day = datetime.now(ZoneInfo(config.LOCAL_TZ)).date().isoformat()
    facts = daily_facts(state, equity_usd, usd_dkk, day)
    # Give Claude the risk decisions (with reasoning) so it can explain them.
    decisions = [r["output_json"][:1500] for r in csv_log.read_csv("agent_log.csv")
                 if r["time_local"].startswith(day) and r["agent"] in ("trader", "risk") and r["status"] == "ok"]
    try:
        ai = ask_claude("auditor", SYSTEM, {"facts": facts, "agent_outputs": decisions[-20:]}, DailyReport, "eod", client)
    except BudgetExceeded:
        ai = None

    lines = [f"Trading bot daily report {day} (mode: {config.MODE}, broker: {config.BROKER})",
             f"Equity: {facts['equity_dkk']:.0f} DKK (${facts['equity_usd']:.2f})",
             f"Today: {facts['day_pnl_dkk']:+.0f} DKK   Total: {facts['total_pnl_pct']:+.2f}%",
             f"Orders today: {len(facts['orders'])}   Agent errors: {facts['errors_or_invalid_agent_calls']}"
             f"   Audit flags: {len(facts['audit_flags'])}",
             f"Claude API cost today: ${facts['claude_api_cost_usd']:.4f}"]
    for o in facts["orders"]:
        lines.append(f"  {o['time_local'][11:16]} {o['side']} {o['qty']} {o['symbol']} @ {o['fill_price_usd']} "
                     f"[{o['status']}] {o['note']}")
    if facts["halted"]:
        lines.append(f"!! BOT HALTED: {facts['halt_reason']}")
    if ai:
        lines += ["", ai.headline, ai.trades_explained, "Mistakes / warnings:"]
        lines += [f"  - {m}" for m in ai.mistakes] or ["  - none"]
        lines += ["Lessons:"] + [f"  - {l}" for l in ai.lessons]
    else:
        lines.append("(AI commentary unavailable today - numbers above are still correct)")
    return "\n".join(lines)
