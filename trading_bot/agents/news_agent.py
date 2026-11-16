"""
news_agent.py - NEWS AGENT. Reads headlines, outputs sentiment per symbol.
It NEVER trades - it only produces JSON for the Trader and Risk agents.

Test it alone (costs a fraction of a cent, needs ANTHROPIC_API_KEY + FINNHUB_API_KEY):
    python -m agents.news_agent
"""
from pydantic import BaseModel

import config
from llm import ask_claude

SYSTEM = """You are the News Agent in a cautious, long-only US stock trading system.
You read recent headlines, earnings dates and general market news, and rate each
watchlist symbol. You never recommend trades; you only describe the news.

For EVERY symbol in the input, return:
- sentiment: number from -1.0 (very negative) to 1.0 (very positive); 0 if no relevant news
- key_events: short bullet-style strings (earnings dates, guidance, lawsuits, product news, macro)
- confidence: 0.0-1.0, how sure you are; use low values when news is thin, old or contradictory
- sources: the URLs or source names you relied on (only ones present in the input)
Also give a one-paragraph market_summary of macro/market-wide news.

Rules: use only the input data, do not invent events. Upcoming earnings within 3 days
must be listed in key_events because they make prices jump."""


class SymbolNews(BaseModel):
    symbol: str
    sentiment: float
    key_events: list[str]
    confidence: float
    sources: list[str]


class NewsReport(BaseModel):
    symbols: list[SymbolNews]
    market_summary: str


def validate(report: NewsReport, symbols: list) -> dict | None:
    """Extra checks the JSON schema can't do. Returns {symbol: {...}} or None if anything is off."""
    out = {}
    for s in report.symbols:
        if s.symbol not in symbols or not -1 <= s.sentiment <= 1 or not 0 <= s.confidence <= 1:
            return None
        out[s.symbol] = s.model_dump()
    if set(out) != set(symbols):  # every symbol must be covered
        return None
    return {"symbols": out, "market_summary": report.market_summary}


def run(news_bundle: dict, cycle_id: str = "", client=None) -> dict | None:
    symbols = list(news_bundle["symbols"].keys())
    report = ask_claude("news", SYSTEM, news_bundle, NewsReport, cycle_id, client)
    return validate(report, symbols) if report else None


if __name__ == "__main__":
    import json
    from dotenv import load_dotenv
    import market_data
    load_dotenv()
    bundle = market_data.get_news_bundle(config.WATCHLIST[:2])
    print(json.dumps(run(bundle, "manual-test"), indent=2))
