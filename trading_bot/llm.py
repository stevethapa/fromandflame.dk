"""
llm.py - the ONE place that talks to the Claude API.

Every agent calls `ask_claude(...)`. This function:
  1. refuses to call Claude if today's budget is used up,
  2. asks Claude for an answer that must match a JSON schema (structured output),
  3. logs input, output, tokens and cost to CSV,
  4. returns None on ANY problem (error, refusal, invalid JSON) -> fail safe.
"""
import json

import anthropic
from pydantic import BaseModel

import config
import csv_log

_client = None


def get_client():
    """Create the Anthropic client once. It reads ANTHROPIC_API_KEY from the environment/.env."""
    global _client
    if _client is None:
        _client = anthropic.Anthropic(max_retries=2, timeout=120)
    return _client


class BudgetExceeded(Exception):
    """Raised when the daily Claude API budget is used up."""


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = config.MODEL_PRICES_USD_PER_MTOK.get(model, (5.0, 25.0))  # unknown model: assume expensive
    return input_tokens / 1e6 * price_in + output_tokens / 1e6 * price_out


def check_budget(model: str):
    """Stop BEFORE a call that could push us over the budget (worst case = max output)."""
    worst_case_next_call = cost_usd(model, 20_000, config.MAX_TOKENS)
    if csv_log.spent_today_usd() + worst_case_next_call > config.DAILY_API_BUDGET_USD:
        raise BudgetExceeded(f"Daily Claude budget ${config.DAILY_API_BUDGET_USD:.2f} reached")


def ask_claude(agent: str, system: str, payload: dict, schema: type[BaseModel],
               cycle_id: str = "", client=None):
    """
    Send `payload` (a dict, sent as JSON) to Claude and get back an instance of `schema`.
    Returns None if anything goes wrong. Raises BudgetExceeded if out of budget.
    """
    model = config.MODELS[agent]
    check_budget(model)
    client = client or get_client()
    user_text = "Input data (JSON):\n" + json.dumps(payload, default=str, indent=1)

    try:
        response = client.messages.parse(
            model=model,
            max_tokens=config.MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user_text}],
            output_format=schema,                     # Claude must answer in this JSON shape
            output_config={"effort": config.EFFORT},  # low effort = cheap & fast
        )
    except Exception as e:  # API down, rate limit, invalid JSON, anything -> fail safe
        csv_log.log_agent(cycle_id, agent, model, f"error: {type(e).__name__}: {e}", payload, None)
        return None

    usage = response.usage
    cost = cost_usd(model, usage.input_tokens, usage.output_tokens)
    csv_log.log_cost(agent, model, usage.input_tokens, usage.output_tokens, cost)

    # The model can decline (refusal) or run out of room (max_tokens) -> no valid answer.
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        csv_log.log_agent(cycle_id, agent, model, f"invalid: stop_reason={response.stop_reason}",
                          payload, None, usage.input_tokens, usage.output_tokens, cost)
        return None

    result = response.parsed_output
    csv_log.log_agent(cycle_id, agent, model, "ok", payload, result.model_dump(),
                      usage.input_tokens, usage.output_tokens, cost)
    return result
