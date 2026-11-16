"""
config.py - ALL settings for the trading bot live here.

Beginner tip: this is the only file you should normally need to edit.
Secrets (API keys, passwords) do NOT go here - they go in the .env file.
"""

# ---------------------------------------------------------------------------
# 1. MODE: "paper" (fake money) or "live" (real money)
# ---------------------------------------------------------------------------
# Going live needs TWO things:
#   a) change MODE to "live" here, AND
#   b) type  I UNDERSTAND THE RISK  when the bot starts.
MODE = "paper"

# Which broker to talk to:
#   "sim"    -> built-in simulator on your own computer (no account needed)
#   "alpaca" -> Alpaca paper/live account (keys in .env)
#   "ibkr"   -> Interactive Brokers via TWS / IB Gateway running on your PC
BROKER = "sim"

# ---------------------------------------------------------------------------
# 2. Claude models - one per agent, so you can upgrade them one at a time.
# ---------------------------------------------------------------------------
MODELS = {
    "news": "claude-haiku-5-5",
    "trader": "claude-haiku-5-5",
    "risk": "claude-haiku-5-5",
    "auditor": "claude-haiku-5-5",
}
# How hard the model "thinks". "low" is cheapest and fine for these tasks.
EFFORT = "low"
MAX_TOKENS = 8000  # upper limit per answer (includes the model's thinking)

# Price per 1 million tokens in USD (input, output). Used for the budget.
# Check https://www.anthropic.com/pricing if you change models.
MODEL_PRICES_USD_PER_MTOK = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

# Stop calling Claude for the rest of the day once this much is spent.
DAILY_API_BUDGET_USD = 1.00

# ---------------------------------------------------------------------------
# 3. Money and risk limits (these are enforced by plain Python, not by AI)
# ---------------------------------------------------------------------------
MAX_CAPITAL_DKK = 2000           # the bot never uses more than this
RISK_PER_TRADE_PCT = 2.0         # max loss per trade if the stop-loss hits
MAX_OPEN_POSITIONS = 3
DAILY_LOSS_STOP_PCT = 3.0        # no new buys today after -3%
TOTAL_LOSS_KILL_PCT = 15.0       # sell everything, stop bot, alert you
FALLBACK_USD_DKK = 6.90          # used only if the live FX rate can't be fetched

# Only these symbols may be traded (plain US stocks - no options, no shorting).
WATCHLIST = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META"]

# ---------------------------------------------------------------------------
# 4. Strategy rules (used by the backtest AND shown to the Trader agent)
# ---------------------------------------------------------------------------
MA_FAST = 20
MA_SLOW = 50
RSI_PERIOD = 14
RSI_MAX_ENTRY = 70        # don't buy when RSI is above this (overbought)
RSI_EXIT = 80             # exit when RSI is above this
STOP_LOSS_PCT = 5.0       # default stop-loss distance below entry
TAKE_PROFIT_PCT = 10.0    # default take-profit distance above entry

# Trading costs used in the backtest (per order).
FEE_MIN_USD = 0.35        # roughly IBKR's minimum US stock commission
FEE_PCT = 0.05            # + slippage/fees as % of the order value

# ---------------------------------------------------------------------------
# 5. Schedule
# ---------------------------------------------------------------------------
CYCLE_MINUTES = 15
MARKET_TZ = "America/New_York"   # US market: 09:30-16:00 New York time
LOCAL_TZ = "Europe/Copenhagen"   # used in logs and reports

# ---------------------------------------------------------------------------
# 6. Files
# ---------------------------------------------------------------------------
LOG_DIR = "logs"          # CSV logs (keep these for SKAT / tax reporting)
STATE_FILE = "logs/state.json"
REPORT_DIR = "reports"

LIVE_CONFIRMATION_PHRASE = "I UNDERSTAND THE RISK"
