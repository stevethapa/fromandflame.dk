"""Shared test helpers: a FAKE Claude client (no API calls, no cost) and temp folders."""
import os
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config  # noqa: E402


class FakeClaude:
    """Pretends to be anthropic.Anthropic(). `answers` maps a schema class name
    (e.g. "NewsReport") to the object to return, or to an Exception to raise."""

    def __init__(self, answers: dict, stop_reason="end_turn"):
        self.answers, self.stop_reason, self.calls = answers, stop_reason, []
        self.messages = self

    def parse(self, **kw):
        self.calls.append(kw)
        ans = self.answers.get(kw["output_format"].__name__)
        if isinstance(ans, Exception):
            raise ans
        return SimpleNamespace(parsed_output=ans, stop_reason=self.stop_reason,
                               usage=SimpleNamespace(input_tokens=2000, output_tokens=300))


@pytest.fixture(autouse=True)
def tmp_dirs(tmp_path, monkeypatch):
    """Every test writes logs/state into its own temporary folder."""
    monkeypatch.setattr(config, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(config, "STATE_FILE", str(tmp_path / "logs" / "state.json"))
    monkeypatch.setattr(config, "REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(config, "WATCHLIST", ["AAPL", "MSFT", "NVDA", "AMZN"])
    for var in ("TELEGRAM_BOT_TOKEN", "SMTP_HOST"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def uptrend_history(last_price=100.0, days=80):
    """Synthetic steady uptrend that triggers the 'buy' rule."""
    closes = [last_price * (0.995 ** (days - 1 - i)) for i in range(days)]
    # small wiggle so RSI isn't 100
    closes = [c * (1.004 if i % 3 == 0 else 1.0) for i, c in enumerate(closes)]
    closes[-1] = last_price
    idx = pd.bdate_range(end="2026-11-13", periods=days)
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes}, index=idx)
