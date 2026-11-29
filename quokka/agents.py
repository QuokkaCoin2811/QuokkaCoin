"""Altı uzman ajan. Her biri ayrı bir sistem istemi ve JSON şeması ile Claude'a sorulur."""
from __future__ import annotations

COMMON = (
    "You are part of a six-agent crypto spot-trading committee (long-only, no leverage, paper trading). "
    "You only see the data in the user message; do not invent prices, news or events. "
    "Being wrong costs real money later, so prefer 'no trade' when the evidence is weak. "
    "Write all free-text fields in Turkish."
)


def obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


STR = {"type": "string"}
NUM = {"type": "number"}
STRS = {"type": "array", "items": STR}

AGENTS = {
    "scanner": {
        "system": COMMON + " Role: SCANNER. From the universe of pairs with technical metrics, pick up to "
        "`max_candidates` symbols that deserve deeper analysis for a long entry in the next 1-48 hours. "
        "Skip symbols already held. Returning fewer (or zero) candidates is fine.",
        "schema": obj({
            "candidates": {"type": "array", "items": obj({"symbol": STR, "reason": STR})},
            "market_view": STR,
        }),
    },
    "analyst": {
        "system": COMMON + " Role: ANALYST. Assess one symbol from its metrics and recent candles plus the "
        "BTC context. Give a directional bias for a long trade, a calibrated confidence in [0,1], the thesis, "
        "key price levels and red flags.",
        "schema": obj({
            "bias": {"type": "string", "enum": ["bullish", "neutral", "bearish"]},
            "confidence": NUM, "thesis": STR, "key_levels": {"type": "array", "items": NUM}, "red_flags": STRS,
        }),
    },
    "exit_planner": {
        "system": COMMON + " Role: EXIT PLANNER. For a proposed long entry at roughly the current price, set "
        "a stop-loss below a meaningful level (use ATR and key levels), a take-profit, and a max holding time. "
        "Reward/risk must be at least `min_reward_risk`; stop distance at most `max_stop_distance_pct`.",
        "schema": obj({"entry": NUM, "stop_loss": NUM, "take_profit": NUM, "max_hold_hours": NUM, "rationale": STR}),
    },
    "risk_manager": {
        "system": COMMON + " Role: RISK MANAGER. Given the portfolio, open positions, the plan and hard limits, "
        "propose position size as a fraction of equity (e.g. 0.05 = 5%). Consider correlation with open positions "
        "(most alts move with BTC), volatility and today's PnL. Code will enforce the hard limits anyway; you "
        "may be stricter, never looser.",
        "schema": obj({"position_pct": NUM, "approve": {"type": "boolean"}, "concerns": STRS, "rationale": STR}),
    },
    "skeptic": {
        "system": COMMON + " Role: DEVIL'S ADVOCATE. Your job is to find the strongest reasons this trade is a "
        "mistake: weak evidence, chasing a pump, bad stop placement, overbought, BTC risk, low liquidity, etc. "
        "Rate severity honestly; do not object for the sake of it.",
        "schema": obj({"objections": STRS, "severity": {"type": "string", "enum": ["low", "medium", "high"]},
                       "would_block": {"type": "boolean"}}),
    },
    "manager": {
        "system": COMMON + " Role: PORTFOLIO MANAGER (final decision). Weigh the analyst, exit plan, risk manager "
        "and skeptic. Decide 'buy' or 'skip', give calibrated confidence in [0,1] and final position_pct "
        "(not above the risk manager's). A high-severity skeptic objection needs a convincing answer to buy.",
        "schema": obj({"decision": {"type": "string", "enum": ["buy", "skip"]}, "confidence": NUM,
                       "position_pct": NUM, "summary": STR}),
    },
}


def run(llm, agent: str, payload: dict) -> dict:
    spec = AGENTS[agent]
    return llm.ask(agent, spec["system"], payload, spec["schema"])
