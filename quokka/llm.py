"""Claude ile konuşan katman. Her ajan, şeması belli bir JSON cevap döndürür (structured outputs)."""
from __future__ import annotations

import json


class LLMError(RuntimeError):
    pass


class ClaudeLLM:
    def __init__(self, model: str, effort: str):
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()  # ANTHROPIC_API_KEY ortam değişkeninden okunur
        self.model = model
        self.effort = effort
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def ask(self, agent: str, system: str, payload: dict, schema: dict) -> dict:
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # model reddederse sunucu tarafında başka modelle yeniden dener
            )
        except self.anthropic.RateLimitError as e:
            raise LLMError(f"{agent}: rate limit") from e
        except self.anthropic.APIStatusError as e:
            raise LLMError(f"{agent}: API hatası {e.status_code}: {e.message}") from e
        except self.anthropic.APIConnectionError as e:
            raise LLMError(f"{agent}: bağlantı hatası") from e

        self.usage["input_tokens"] += resp.usage.input_tokens
        self.usage["output_tokens"] += resp.usage.output_tokens
        if resp.stop_reason in ("refusal", "max_tokens"):
            raise LLMError(f"{agent}: cevap tamamlanamadı ({resp.stop_reason})")
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if text is None:
            raise LLMError(f"{agent}: metin cevabı yok")
        return json.loads(text)


class MockLLM:
    """API anahtarı olmadan akışı denemek için kural tabanlı sahte ajanlar. Gerçek analiz YAPMAZ."""

    usage = {"input_tokens": 0, "output_tokens": 0}

    def ask(self, agent: str, system: str, payload: dict, schema: dict) -> dict:
        return getattr(self, f"_{agent}")(payload)

    def _scanner(self, p):
        rows = sorted(p["universe"], key=lambda r: (r["trend"] == "up", r["change_24h_pct"]), reverse=True)
        return {"candidates": [{"symbol": r["symbol"], "reason": f"trend={r['trend']}, 24s={r['change_24h_pct']}%"}
                               for r in rows[: p["max_candidates"]]], "market_view": "demo: kural tabanlı seçim"}

    def _analyst(self, p):
        m = p["metrics"]
        ok = m["trend"] == "up" and m["rsi14"] < 72
        return {"bias": "bullish" if ok else "neutral", "confidence": 0.7 if ok else 0.4,
                "thesis": "demo: EMA dizilimi yukarı" if ok else "demo: net sinyal yok",
                "key_levels": [m["low_7d"], m["high_7d"]], "red_flags": [] if m["rsi14"] < 70 else ["RSI yüksek"]}

    def _exit_planner(self, p):
        price, atr = p["metrics"]["price"], p["metrics"]["atr_pct"] / 100
        return {"entry": price, "stop_loss": price * (1 - 2 * atr), "take_profit": price * (1 + 4 * atr),
                "max_hold_hours": 48, "rationale": "demo: 2 ATR stop, 4 ATR hedef"}

    def _risk_manager(self, p):
        return {"position_pct": min(0.05, p["limits"]["max_position_pct"]), "approve": True,
                "concerns": [], "rationale": "demo: sabit %5"}

    def _skeptic(self, p):
        flags = p["analysis"]["red_flags"]
        return {"objections": flags or ["demo: belirgin itiraz yok"], "severity": "high" if flags else "low",
                "would_block": bool(flags)}

    def _manager(self, p):
        go = p["skeptic"]["severity"] != "high" and p["analysis"]["bias"] == "bullish" and p["risk"]["approve"]
        return {"decision": "buy" if go else "skip", "confidence": p["analysis"]["confidence"],
                "position_pct": p["risk"]["position_pct"], "summary": "demo kararı"}
