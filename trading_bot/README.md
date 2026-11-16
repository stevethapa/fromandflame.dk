# Multi-agent trading bot (Claude API) — beginner edition

> ⚠️ **Read this first.** In the backtest below, the strategy did **worse than simply buying SPY**,
> and with 2,000 DKK, fees eat most of any profit. Treat this project as a way to learn, and keep it
> in **paper mode** until months of paper results convince you otherwise. Nothing here is financial advice.

---

## 1. Architecture

```
                    every 15 min while the US market is open (15:30–22:00 Danish time)
 ┌──────────────────────────────────────────────────────────────────────────────────┐
 │  COORDINATOR  (coordinator.py — plain Python loop, no AI)                        │
 │                                                                                  │
 │  0. Safety: halted? total loss ≤ -15% → KILL + alert.  Budget left?              │
 │  1. Exits: stop-loss / take-profit hit? → sell   (plain Python, always runs)     │
 │                                                                                  │
 │  2. NEWS AGENT ──────► 3. TRADER AGENT ──────► 4. RISK AGENT ──────► 5. BROKER   │
 │     Finnhub news         prices, MA20/50,       a) HARD Python checks   sim /    │
 │     → JSON sentiment     RSI + news JSON        b) Claude review       Alpaca /  │
 │     (never trades)       → PROPOSES trades      → APPROVE/REDUCE/       IBKR     │
 │                          (can't order)            REJECT                  │      │
 │                                                                           ▼      │
 │                                                6. AUDITOR: proposed vs approved  │
 │                                                   vs executed → flag mismatches  │
 │  After close: AUDITOR end-of-day report → Telegram / e-mail                      │
 │                                                                                  │
 │  Any error / invalid JSON / budget reached → skip the trade (fail safe)          │
 └──────────────────────────────────────────────────────────────────────────────────┘
        │ every input, output and order is written to logs/*.csv (tax records)
```

Each agent is **one Claude API call with its own system prompt**, and must answer in a fixed JSON
shape (structured outputs + Pydantic). If the answer is missing, cut off, refused or fails validation,
the cycle stops and no trade is made.

| File | What it does |
|---|---|
| `config.py` | **All settings**: mode, broker, models, capital, limits, watchlist |
| `coordinator.py` | Main loop (News → Trader → Risk → Broker → Auditor) |
| `agents/news_agent.py` | News → sentiment JSON per symbol |
| `agents/trader_agent.py` | Proposes trades as JSON |
| `agents/risk_agent.py` | Hard-coded limits + Claude review |
| `agents/auditor_agent.py` | Per-cycle mismatch check (Python) + daily report (Claude) |
| `llm.py` | The only place that calls Claude: budget cap, logging, fail-safe |
| `brokers/` | `sim` (local simulator), `alpaca`, `ibkr` — same interface |
| `kill_switch.py` | Cancel all orders + close all positions + halt |
| `backtest.py` | Rules-only backtest vs buy-and-hold SPY |
| `csv_log.py` | `logs/agent_log.csv`, `logs/orders.csv`, `logs/api_cost.csv` |

**Why are some "agents" partly plain Python?** Anything that must be correct every time — the risk
limits, the stop-losses, the proposed vs executed comparison, the P&L numbers — is plain Python.
Claude is used for what it's good at: reading news, judging reasoning, and writing explanations.

---

## 2. Which broker? (for a Danish resident)

| | Interactive Brokers (IBKR) | Alpaca |
|---|---|---|
| Accepts Danish residents | **Yes.** Danish clients are normally onboarded via Interactive Brokers Ireland (regulated by the Central Bank of Ireland). DKK deposits go to a Danish bank account. | **Not confirmed for a direct personal account.** Alpaca passported its EU entity to 29 EEA countries including Denmark in July 2026, but mainly serves partner apps. Ask their support before relying on it. |
| Paper trading | Yes (free, once you have an account) | Yes, a paper-only account with just an e-mail — easiest way to start |
| API difficulty | Harder: TWS or IB Gateway must run on your PC | Easy: plain web API |
| Fractional shares | Yes in the app; this bot uses **whole shares** on IBKR | Yes |

**Recommendation**
* **Learning / paper trading:** start with `BROKER = "sim"` (no account at all), then optionally an Alpaca paper account.
* **Live money:** **Interactive Brokers.** It's the one confirmed to accept Danish residents.
  Run it in IBKR's own paper mode first (`MODE="paper"` uses port 7497).

**Small-account warning (IBKR):** the bot trades whole shares on IBKR. With 2,000 DKK (≈ $295),
the position limit (capital ÷ 3) is about $100, so most of the watchlist ($160–$640
per share) **cannot be bought at all**. Either raise `MAX_CAPITAL_DKK` or pick cheaper stocks.
Also note that EU rules (PRIIPs) usually stop EU retail clients from buying US ETFs like SPY.
SPY is only used here as a backtest benchmark.

---

## 3. Backtest results (rules only, no AI)

`python backtest.py` downloads daily prices (Yahoo, free). Signals are calculated at each day's close
and orders fill at the next day's open. Stops are checked against each day's low and high. It applies
the same 2% risk, 3-position, no-leverage rules, plus $0.35 + 0.05% fees per order.

Watchlist AAPL, MSFT, NVDA, AMZN, GOOGL, META:

| Period / capital | Strategy return | SPY buy & hold | Strategy max drawdown | SPY max drawdown | Win rate | Trades | Fees |
|---|---|---|---|---|---|---|---|
| 2022–Nov 2026, **$290 (2,000 DKK)** | **+15.6%** (3.0%/yr) | **+68.5%** (11.3%/yr) | −28.1% | −24.5% | 39.9% | 163 | $134 |
| 2022–Nov 2026, $10,000 | +61.2% (10.3%/yr) | +68.7% (11.4%/yr) | −23.2% | −24.5% | 39.9% | 163 | $907 |
| 2024–Nov 2026, $10,000 | +4.5% (1.5%/yr) | +64.9% (19.1%/yr) | −23.3% | −18.8% | 34.7% | 98 | $434 |

What this means:
1. **The rules lost to buy-and-hold SPY in every test.** The last ~3 years were especially bad.
2. With 2,000 DKK, **fees were about 46% of the starting capital** over 5 years.
3. The real picture is probably *worse* than shown. These 6 stocks were picked with hindsight
   (survivorship bias), and Danish tax and FX conversion costs are not included.
4. A win rate under 40% is normal for trend-following. It only works when the winners are much
   bigger than the losers.

The AI layer can't be backtested honestly: Claude knows what happened in the past. Paper trading is the real test.

---

## 4. Setup (step by step)

```bash
cd trading_bot
python3 -m venv .venv                 # a private Python just for this project (nothing global)
source .venv/bin/activate             # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                  # then edit .env and add your keys
python -m pytest -q                   # 28 tests, free, no API calls
python backtest.py                    # free
```

Keys you need:
* `ANTHROPIC_API_KEY` — console.anthropic.com. **Costs money** (see below).
* `FINNHUB_API_KEY` — free at finnhub.io.
* A broker: none for `sim`; Alpaca paper keys; or IBKR with TWS running.

### Test each agent on its own
```bash
python -m pytest tests/test_risk.py -v     # risk rules (free)
python -m agents.trader_agent              # ONE real Claude call with demo data (~$0.001)
python -m agents.news_agent                # ONE real Claude call with real news (~$0.001)
```

### Run in paper mode
```bash
python coordinator.py --once --force       # one full cycle right now
python coordinator.py                      # run all day (Ctrl+C to stop)
python coordinator.py --report             # end-of-day report now
```

### Cost
Claude Haiku 5.5 costs $0.10 per million input tokens and $0.50 per million output tokens.
A full cycle (news + trader + risk) is roughly 10–15k tokens, so about **$0.002–0.005**.
26 cycles a day comes to about **$0.05–0.15/day**, well under the default
`DAILY_API_BUDGET_USD = 1.00`. When the budget is reached, the bot stops calling Claude and makes no
new trades. Stop-loss exits keep working. Spending is logged in `logs/api_cost.csv`.

To upgrade a model, change it in `config.MODELS` (and add its price to `MODEL_PRICES_USD_PER_MTOK`).

---

## 5. Safety features

| Rule | Where |
|---|---|
| Never uses more than `MAX_CAPITAL_DKK` | `risk_agent.hard_check` |
| Max 2% of capital at risk per trade (qty × (price − stop)) | `risk_agent.hard_check` |
| Stop-loss required on every buy | `risk_agent.hard_check` |
| Max 3 open positions, one per symbol | `risk_agent.hard_check` |
| −3% today → no new buys today | `risk_agent.hard_check` |
| −15% total → cancel all, sell all, halt, alert | `coordinator.run_cycle` |
| No leverage (cash only), no shorting, watchlist stocks only (no options) | `risk_agent.hard_check` |
| Claude can only *reduce* size, never increase it | `risk_agent.review` |
| Any error or invalid JSON → no trade | `llm.ask_claude`, `coordinator` |
| Daily Claude budget | `llm.check_budget` |
| Kill switch | `python kill_switch.py` |
| Live mode needs config **and** typed confirmation | `coordinator.confirm_live_mode` |

**Stop-losses:** the bot checks stops every 15 minutes. That means a stop can fill worse than
planned if the price gaps, and it **does not work while the bot is off**. For extra protection:
on Alpaca, whole-share buys send a bracket order (stop + take-profit held at the broker). On IBKR,
every buy also places a GTC stop order at the broker.

**Bot equity** = `MAX_CAPITAL` + (change in broker account value since the first run). Don't deposit
to or withdraw from the account while the bot runs. Ideally use a separate (sub)account for the bot.
To start over, delete `logs/state.json` (and `logs/sim_broker.json` for the simulator).

---

## 6. Danish tax notes (not tax advice — check with SKAT or an accountant)

* `logs/orders.csv` has, for every order: the date and time (UTC and Danish), quantity, USD price,
  the USD/DKK rate used, the value in DKK, and the realized gain/loss in DKK. Gains and losses use
  the **average-cost method** (gennemsnitsmetoden), which is how Danish tax treats shares.
* A foreign broker such as IBKR or Alpaca does **not** report to SKAT automatically. You report the
  gains and losses yourself on your annual return (årsopgørelse). Shares count as share income
  (aktieindkomst). Losses on listed shares can generally only be offset against gains on listed shares.
* Use the official exchange rate for each trade date if SKAT asks. The bot's rate comes from Yahoo and is close, but not official.
* Fill in the W-8BEN form at the broker so US dividend tax is withheld at 15%, not 30%.
* **Back up `logs/`.** It's in `.gitignore`, so it never goes to GitHub.

---

## 7. How to switch to LIVE (only after weeks or months of paper results)

1. Open and fund an IBKR account. Convert some DKK to USD in IBKR (the bot trades in USD).
2. Paper test on IBKR first: in `config.py` set `BROKER = "ibkr"` and `MODE = "paper"`. Log in to TWS
   **paper**, enable the API (Settings → API → "Enable ActiveX and Socket Clients"), then
   `pip install ib_async` inside `.venv`. Run `python coordinator.py --once --force` while the market is open.
   The IBKR module could not be tested in the build environment, so check it carefully here.
3. Make sure `MAX_CAPITAL_DKK` is money you can afford to lose completely.
4. Set `MODE = "live"` in `config.py`. Log in to TWS **live** (port 7496).
5. Start the bot: `python coordinator.py`. It shows a warning and asks you to type:
   ```
   I UNDERSTAND THE RISK
   ```
   Anything else and it exits.
6. Watch the first days closely. Emergency stop: `python kill_switch.py` (type `YES`).
7. To go back to paper, set `MODE = "paper"`.
