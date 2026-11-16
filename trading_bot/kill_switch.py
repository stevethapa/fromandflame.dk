"""
kill_switch.py - EMERGENCY STOP.

    python kill_switch.py

Cancels all open orders, sells all positions at market, and halts the bot
(it won't trade again until you run `python coordinator.py --resume`).
Also works while the main loop is running in another window.
"""
from datetime import datetime, timezone

from dotenv import load_dotenv

import config
import market_data
import state as S
from brokers import make_broker
from coordinator import confirm_live_mode, kill_everything

if __name__ == "__main__":
    load_dotenv()
    confirm_live_mode()
    answer = input("Cancel ALL orders and close ALL positions? Type YES: ")
    if answer.strip() == "YES":
        fx = market_data.usd_dkk()
        broker = make_broker(config.MAX_CAPITAL_DKK / fx)
        st = S.init(fx, broker.get_cash(), broker.get_positions())
        kill_everything(broker, st, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"), fx,
                        "Kill switch used manually")
        print("Done. Remaining positions:", broker.get_positions())
    else:
        print("Cancelled - nothing was done.")
