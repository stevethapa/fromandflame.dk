"""
brokers/ - every broker offers the SAME small set of functions (see base.py),
so the rest of the bot doesn't care which broker you use.
"""
import config


def make_broker(start_capital_usd: float):
    """Create the broker chosen in config.BROKER."""
    live = config.MODE == "live"
    if config.BROKER == "sim":
        if live:
            raise SystemExit("The 'sim' broker is paper-only. Pick 'alpaca' or 'ibkr' for live.")
        from brokers.sim_broker import SimBroker
        return SimBroker(start_capital_usd)
    if config.BROKER == "alpaca":
        from brokers.alpaca_broker import AlpacaBroker
        return AlpacaBroker(live=live)
    if config.BROKER == "ibkr":
        from brokers.ibkr_broker import IBKRBroker
        return IBKRBroker(live=live)
    raise SystemExit(f"Unknown BROKER {config.BROKER!r} in config.py")
