"""
coordinator.py - the main loop. Plain Python, no AI.

Every 15 minutes while the US market is open:
    safety checks -> exits (stop-loss/take-profit) -> News -> Trader -> Risk
    -> Broker -> Auditor
After the close: the Auditor's end-of-day report is sent to you.

If ANY agent errors or returns invalid JSON, the cycle stops and no new
trades are made (fail safe). Stop-loss exits are plain Python and still run.

Usage:
    python coordinator.py            run forever (Ctrl+C to stop)
    python coordinator.py --once     run one cycle now
    python coordinator.py --once --force   one cycle even if the market is closed
    python coordinator.py --report   send the end-of-day report now
    python coordinator.py --resume   clear a halt (after the kill switch / -15%)
"""
import argparse
import sys
import time
import traceback
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

import config
import csv_log
import market_data
import notifier
import state as S
from agents import auditor_agent, news_agent, risk_agent, trader_agent
from brokers import make_broker
from llm import BudgetExceeded
from strategy import snapshot


# ------------------------------------------------------------ order helper --
def place_order(broker, st, symbol, side, qty, cid, cycle_id, fx, stop=None, tp=None, note=""):
    """Send one order, log it to orders.csv (with DKK values for tax) and update state."""
    held = broker.get_positions().get(symbol) if side == "sell" else None
    try:
        o = broker.submit_order(symbol, side, qty, cid, stop_loss=stop, take_profit=tp)
    except Exception as e:
        o = {"order_id": None, "status": f"error: {e}", "filled_qty": 0.0, "filled_avg_price": None}
    filled, px = o.get("filled_qty") or 0.0, o.get("filled_avg_price")
    value_usd = filled * px if px else 0.0
    pnl_usd = pnl_dkk = ""
    if filled and side == "buy":
        lot = st["lots"].get(symbol, {"qty": 0.0, "cost_dkk": 0.0})
        st["lots"][symbol] = {"qty": lot["qty"] + filled, "cost_dkk": lot["cost_dkk"] + value_usd * fx}
        if stop:
            st["stops"][symbol] = {"stop_loss": stop, "take_profit": tp}
    elif filled and side == "sell":
        if held:
            pnl_usd = round((px - held["avg_entry"]) * filled, 2)
        lot = st["lots"].get(symbol)
        if lot and lot["qty"] > 0:  # average-cost method in DKK
            cost_part = lot["cost_dkk"] * min(filled / lot["qty"], 1)
            pnl_dkk = round(value_usd * fx - cost_part, 2)
            lot["qty"] -= filled
            lot["cost_dkk"] -= cost_part
            if lot["qty"] <= 1e-9:
                st["lots"].pop(symbol, None)
                st["stops"].pop(symbol, None)
    S.save(st)
    csv_log.log_order(cycle_id=cycle_id, mode=config.MODE, broker=broker.name, symbol=symbol, side=side,
                      qty=qty, status=o.get("status"), fill_qty=filled, fill_price_usd=px,
                      value_usd=round(value_usd, 2), usd_dkk=fx, value_dkk=round(value_usd * fx, 2),
                      realized_pnl_usd=pnl_usd, realized_pnl_dkk=pnl_dkk, stop_loss=stop, take_profit=tp,
                      broker_order_id=o.get("order_id"), client_order_id=cid, note=note)
    return o


# -------------------------------------------------------------- safety ------
def kill_everything(broker, st, cycle_id, fx, reason):
    """Cancel all orders, sell all positions, halt the bot."""
    try:
        broker.cancel_all_orders()
    except Exception as e:
        print(f"cancel_all_orders failed: {e}")
    for sym, p in broker.get_positions().items():
        place_order(broker, st, sym, "sell", p["qty"], f"exit-kill-{cycle_id}-{sym}", cycle_id, fx, note=reason)
    try:
        broker.close_all_positions()  # backstop, in case a sell above failed
    except Exception as e:
        print(f"close_all_positions failed: {e}")
    S.halt(st, reason)
    notifier.send("TRADING BOT HALTED", f"{reason}\nAll orders cancelled and positions closed.\n"
                  "Run `python coordinator.py --resume` only after you've checked what happened.")


def check_exits(broker, st, positions, cycle_id, fx):
    """Rule-based stop-loss / take-profit, checked by Python every cycle (no AI)."""
    for sym, p in positions.items():
        lv = st["stops"].get(sym) or {
            "stop_loss": p["avg_entry"] * (1 - config.STOP_LOSS_PCT / 100),
            "take_profit": p["avg_entry"] * (1 + config.TAKE_PROFIT_PCT / 100)}
        if p["price"] <= lv["stop_loss"]:
            place_order(broker, st, sym, "sell", p["qty"], f"exit-sl-{cycle_id}-{sym}", cycle_id, fx,
                        note=f"stop-loss {lv['stop_loss']:.2f} hit")
        elif lv.get("take_profit") and p["price"] >= lv["take_profit"]:
            place_order(broker, st, sym, "sell", p["qty"], f"exit-tp-{cycle_id}-{sym}", cycle_id, fx,
                        note=f"take-profit {lv['take_profit']:.2f} hit")


# --------------------------------------------------------------- one cycle --
def run_cycle(broker, st, client=None, news_fn=market_data.get_news_bundle,
              history_fn=market_data.get_history, fx=None):
    cycle_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    fx = fx or market_data.usd_dkk()
    if st["halted"]:
        print(f"Bot is halted: {st['halt_reason']}")
        return "halted"

    # 1) Safety: equity and loss limits ------------------------------------
    positions = broker.get_positions()
    equity = S.equity_usd(st, broker.get_cash(), positions)
    S.roll_day(st, equity)
    if equity <= st["start_capital_usd"] * (1 - config.TOTAL_LOSS_KILL_PCT / 100):
        kill_everything(broker, st, cycle_id, fx, f"Total loss limit -{config.TOTAL_LOSS_KILL_PCT}% reached "
                        f"(equity ${equity:.2f} of ${st['start_capital_usd']:.2f})")
        return "killed"

    # 2) Exits by rules (always run, even if the AI fails) -----------------
    check_exits(broker, st, positions, cycle_id, fx)
    positions = broker.get_positions()
    cash = broker.get_cash()
    equity = S.equity_usd(st, cash, positions)

    # 3) Market data -------------------------------------------------------
    market = {}
    for sym in config.WATCHLIST:
        try:
            market[sym] = snapshot(history_fn(sym))
        except Exception as e:
            print(f"No price data for {sym}: {e}")
    if not market:
        return "no-data"
    prices = {s: m["close"] for s, m in market.items()}
    prices.update({s: p["price"] for s, p in positions.items()})

    try:
        # 4) News agent ----------------------------------------------------
        try:
            bundle = news_fn(list(market))
        except Exception as e:
            csv_log.log_agent(cycle_id, "news", config.MODELS["news"], f"error: news download: {e}", {}, None)
            return "skip: news download failed"
        news = news_agent.run(bundle, cycle_id, client)
        if news is None:
            return "skip: news agent failed"

        # 5) Trader agent --------------------------------------------------
        max_capital = st["start_capital_usd"]
        invested = sum(p["qty"] * p["avg_entry"] for p in positions.values())
        context = {
            "market": market,
            "news": news["symbols"], "market_summary": news["market_summary"],
            "open_positions": positions,
            "cash_usd": round(min(cash, max_capital - invested), 2),
            "max_risk_per_trade_usd": round(max_capital * config.RISK_PER_TRADE_PCT / 100, 2),
            "max_position_usd": round(max_capital / config.MAX_OPEN_POSITIONS, 2),
        }
        proposals = trader_agent.run(context, cycle_id, client)
        if proposals is None:
            return "skip: trader agent failed"
        if not proposals:
            return "no proposals"
        for i, p in enumerate(proposals):
            p["client_order_id"] = f"bot-{cycle_id}-{i}-{p['symbol']}"

        # 6) Risk agent ----------------------------------------------------
        ctx = {"prices": prices, "positions": positions, "cash_usd": cash, "equity_usd": equity,
               "day_start_equity_usd": st["day_start_equity_usd"], "start_capital_usd": max_capital}
        decisions = risk_agent.review(proposals, ctx, news["symbols"], market, cycle_id, client)
        csv_log.log_agent(cycle_id, "risk-decisions", "-", "ok", None, decisions)

        # 7) Broker: ONLY approved trades ----------------------------------
        executions = {}
        for d in decisions:
            if d["decision"] in ("APPROVE", "REDUCE"):
                p = d["proposal"]
                executions[d["client_order_id"]] = place_order(
                    broker, st, p["symbol"], p["action"], d["final_qty"], d["client_order_id"], cycle_id, fx,
                    stop=p.get("stop_loss"), tp=p.get("take_profit"), note=d["decision"])

        # 8) Auditor -------------------------------------------------------
        problems = auditor_agent.cycle_audit(decisions, executions, broker)
        csv_log.log_agent(cycle_id, "auditor", "python", "ok" if not problems else "MISMATCH",
                          {"decisions": len(decisions), "executions": list(executions)}, problems)
        if problems:
            notifier.send("Trading bot: audit mismatch", "\n".join(problems))
        return f"done: {len(proposals)} proposed, {len(executions)} sent, {len(problems)} audit flags"

    except BudgetExceeded as e:
        csv_log.log_agent(cycle_id, "budget", "-", "stopped", None, str(e))
        return "skip: budget reached"


def send_daily_report(broker, st, client=None):
    fx = market_data.usd_dkk()
    equity = S.equity_usd(st, broker.get_cash(), broker.get_positions())
    text = auditor_agent.daily_report(st, equity, fx, client)
    notifier.send(f"Trading bot report {S.today()}", text)
    st["last_report_day"] = S.today()
    S.save(st)


# -------------------------------------------------------------- start-up ----
def confirm_live_mode():
    if config.MODE != "live":
        print(f"Mode: PAPER (broker: {config.BROKER}) - no real money.")
        return
    print("\n" + "!" * 64 + "\n  LIVE MODE - REAL MONEY WILL BE TRADED.\n"
          f"  Broker: {config.BROKER}   Max capital: {config.MAX_CAPITAL_DKK} DKK\n" + "!" * 64)
    typed = input(f'Type exactly "{config.LIVE_CONFIRMATION_PHRASE}" to continue: ')
    if typed.strip() != config.LIVE_CONFIRMATION_PHRASE:
        sys.exit("Not confirmed. Exiting.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--force", action="store_true", help="ignore market hours")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    load_dotenv()
    confirm_live_mode()
    fx = market_data.usd_dkk()
    start_usd = config.MAX_CAPITAL_DKK / fx
    broker = make_broker(start_usd)
    st = S.init(fx, broker.get_cash(), broker.get_positions())

    if args.resume:
        st["halted"], st["halt_reason"] = False, ""
        S.save(st)
        print("Halt cleared.")
        return
    if args.report:
        send_daily_report(broker, st)
        return
    if args.once:
        if broker.is_market_open() or args.force:
            print(run_cycle(broker, st))
        else:
            print("Market is closed (use --force to run anyway).")
        return

    print(f"Running every {config.CYCLE_MINUTES} min during US market hours. Ctrl+C to stop.")
    while True:
        try:
            st = S.load()
            if broker.is_market_open():
                print(datetime.now(ZoneInfo(config.LOCAL_TZ)).strftime("%H:%M"), run_cycle(broker, st))
            else:
                ny = datetime.now(ZoneInfo(config.MARKET_TZ))
                if ny.weekday() < 5 and ny.hour >= 16 and st.get("last_report_day") != S.today():
                    send_daily_report(broker, st)
        except KeyboardInterrupt:
            raise
        except Exception:
            # Never crash silently: log, alert, and try again next cycle.
            err = traceback.format_exc()
            csv_log.log_agent("", "coordinator", "-", "crash", None, err[-2000:])
            notifier.send("Trading bot error", err[-2000:])
        time.sleep(config.CYCLE_MINUTES * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped by you. Open positions are untouched - run kill_switch.py to close them.")
