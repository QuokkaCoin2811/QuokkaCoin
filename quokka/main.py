"""Komite döngüsü: Tarayıcı -> Analist -> Çıkış planı -> Risk -> Şeytanın avukatı -> Yönetici -> sert kurallar."""
from __future__ import annotations

import argparse
import json
import os
import time

from . import agents
from .config import SETTINGS, Settings
from .llm import ClaudeLLM, LLMError, MockLLM
from .market import DemoMarket, Market, indicators
from .portfolio import Portfolio, can_open_any, validate_trade


class Committee:
    def __init__(self, s: Settings, market, llm, verbose: bool = True):
        self.s, self.market, self.llm, self.verbose = s, market, llm, verbose
        self.pf_path = os.path.join(s.data_dir, "portfolio.json")
        self.log_path = os.path.join(s.data_dir, "decisions.jsonl")
        self.pf = Portfolio.load(self.pf_path, s.starting_balance)

    def say(self, msg: str) -> None:
        if self.verbose:
            print(msg, flush=True)

    def log(self, **rec) -> None:
        os.makedirs(self.s.data_dir, exist_ok=True)
        with open(self.log_path, "a") as f:
            f.write(json.dumps({"ts": time.time(), **rec}, ensure_ascii=False, default=str) + "\n")

    def cycle(self) -> None:
        s, lim = self.s, self.s.risk
        symbols = self.market.universe()
        metrics, frames = {}, {}
        for sym in symbols:
            try:
                frames[sym] = self.market.ohlcv(sym)
                metrics[sym] = indicators(frames[sym])
            except Exception as e:  # tek bir paritenin hatası döngüyü durdurmasın
                self.say(f"  ! {sym} verisi alınamadı: {e}")
        prices = {k: v["price"] for k, v in metrics.items()}
        for sym in self.pf.positions:
            if sym not in prices:
                prices[sym] = self.market.price(sym)

        # 1) Açık pozisyonların çıkışları (kodla)
        self.pf.roll_day(prices)
        for rec in self.pf.check_exits(prices, s.fee_pct):
            self.say(f"  ⇦ SAT {rec['symbol']} @ {rec['exit']:.6g} ({rec['reason']}, {rec['pnl_pct']:+.2f}%)")
            self.log(event="exit", **rec)

        eq = self.pf.equity(prices)
        self.say(f"Portföy: {eq:.2f} {s.quote} | nakit {self.pf.cash:.2f} | açık {len(self.pf.positions)}")
        blocked = can_open_any(self.pf, prices, lim)
        if blocked:
            self.say(f"  Yeni işlem yok: {blocked}")
            self.pf.save(self.pf_path)
            return

        btc = metrics.get(f"BTC/{s.quote}")
        portfolio_view = {
            "equity": round(eq, 2), "cash": round(self.pf.cash, 2),
            "day_pnl_pct": round((eq / self.pf.day_start_equity - 1) * 100, 2) if self.pf.day_start_equity else 0,
            "open_positions": [{"symbol": p.symbol, "entry": p.entry, "price": prices.get(p.symbol),
                                "stop_loss": p.stop_loss, "take_profit": p.take_profit}
                               for p in self.pf.positions.values()],
        }

        # 2) Tarayıcı
        universe = [{"symbol": k, **{x: v[x] for x in ("price", "change_1h_pct", "change_24h_pct", "change_7d_pct",
                                                       "rsi14", "trend", "atr_pct", "volume_ratio_24h_vs_week")}}
                    for k, v in metrics.items()]
        scan = agents.run(self.llm, "scanner", {
            "universe": universe, "held": list(self.pf.positions), "btc": btc,
            "max_candidates": s.candidates_per_cycle})
        self.say(f"Tarayıcı: {scan['market_view']}")
        self.log(event="scan", result=scan)

        for cand in scan["candidates"][: s.candidates_per_cycle]:
            sym = cand["symbol"]
            if sym not in metrics or sym in self.pf.positions:
                continue
            if can_open_any(self.pf, prices, lim):
                break
            self.say(f"\n▶ {sym}: {cand['reason']}")
            try:
                self.evaluate(sym, metrics[sym], frames[sym], btc, portfolio_view, prices)
            except LLMError as e:
                self.say(f"  ! ajan hatası, aday atlandı: {e}")
                self.log(event="error", symbol=sym, error=str(e))

        self.pf.save(self.pf_path)
        u = self.llm.usage
        if u["input_tokens"]:
            self.say(f"\nToken kullanımı (toplam): giriş {u['input_tokens']}, çıkış {u['output_tokens']}")

    def evaluate(self, sym, m, df, btc, portfolio_view, prices) -> None:
        lim = self.s.risk
        candles = df[["open", "high", "low", "close", "volume"]].tail(48).round(8).values.tolist()
        base = {"symbol": sym, "metrics": m, "btc": btc}

        analysis = agents.run(self.llm, "analyst", {**base, "last_48_candles_ohlcv": candles,
                                                    "timeframe": self.s.timeframe})
        self.say(f"  Analist: {analysis['bias']} ({analysis['confidence']:.2f}) - {analysis['thesis']}")
        if analysis["bias"] != "bullish":
            self.log(event="decision", symbol=sym, stage="analyst", analysis=analysis, decision="skip")
            return

        plan = agents.run(self.llm, "exit_planner", {**base, "analysis": analysis,
                                                     "min_reward_risk": lim.min_reward_risk,
                                                     "max_stop_distance_pct": lim.max_stop_distance_pct})
        self.say(f"  Çıkış: stop {plan['stop_loss']:.6g} / hedef {plan['take_profit']:.6g} "
                 f"/ {plan['max_hold_hours']:.0f}s")

        risk = agents.run(self.llm, "risk_manager", {**base, "plan": plan, "portfolio": portfolio_view,
                                                     "limits": lim.__dict__})
        self.say(f"  Risk: %{risk['position_pct'] * 100:.1f} onay={risk['approve']} - {risk['rationale']}")

        skeptic = agents.run(self.llm, "skeptic", {**base, "analysis": analysis, "plan": plan, "risk": risk})
        self.say(f"  Şeytanın avukatı [{skeptic['severity']}]: {'; '.join(skeptic['objections'])}")

        final = agents.run(self.llm, "manager", {**base, "analysis": analysis, "plan": plan, "risk": risk,
                                                 "skeptic": skeptic, "portfolio": portfolio_view,
                                                 "min_confidence": lim.min_confidence})
        self.say(f"  Yönetici: {final['decision'].upper()} ({final['confidence']:.2f}) - {final['summary']}")

        rec = dict(event="decision", symbol=sym, analysis=analysis, plan=plan, risk=risk, skeptic=skeptic,
                   manager=final)
        if final["decision"] != "buy" or not risk["approve"]:
            self.log(**rec, decision="skip")
            return
        if final["confidence"] < lim.min_confidence:
            self.say(f"  ✗ Güven eşiğin altında ({lim.min_confidence})")
            self.log(**rec, decision="skip", guard="low_confidence")
            return

        price = self.market.price(sym)
        usd, why = validate_trade(self.pf, prices, sym, price, plan,
                                  min(final["position_pct"], risk["position_pct"]), lim)
        if why:
            self.say(f"  ✗ Risk kuralı reddetti: {why}")
            self.log(**rec, decision="skip", guard=why)
            return
        pos = self.pf.buy(sym, usd, price, plan, self.s.fee_pct)
        self.say(f"  ⇨ AL {sym} {usd:.2f} {self.s.quote} @ {price:.6g} (sanal)")
        self.log(**rec, decision="buy", usd=usd, price=price, qty=pos.qty)


def main() -> None:
    ap = argparse.ArgumentParser(description="QuokkaCoin çok ajanlı kripto komitesi (sanal işlem)")
    ap.add_argument("--demo", action="store_true", help="sentetik piyasa (internet gerekmez)")
    ap.add_argument("--mock", action="store_true", help="Claude yerine kural tabanlı sahte ajanlar")
    ap.add_argument("--loop", type=int, default=0, help="her N dakikada bir tekrarla (0 = tek sefer)")
    ap.add_argument("--cycles", type=int, default=0, help="döngü sayısı sınırı (0 = sınırsız)")
    ap.add_argument("--report", action="store_true", help="sadece portföy raporunu göster")
    a = ap.parse_args()

    s = SETTINGS
    market = DemoMarket(s) if a.demo else Market(s)
    llm = MockLLM() if a.mock else ClaudeLLM(s.model, s.effort)
    c = Committee(s, market, llm)

    if a.report:
        return report(c)

    n = 0
    while True:
        n += 1
        print(f"\n===== Döngü {n} — {time.strftime('%Y-%m-%d %H:%M:%S')} =====")
        c.cycle()
        if not a.loop or (a.cycles and n >= a.cycles):
            break
        if a.demo:
            market.step()
        else:
            time.sleep(a.loop * 60)


def report(c: Committee) -> None:
    prices = {s: c.market.price(s) for s in c.pf.positions}
    eq = c.pf.equity(prices)
    start = c.s.starting_balance
    wins = [t for t in c.pf.closed if t["pnl"] > 0]
    print(f"Başlangıç {start:.2f} → şimdi {eq:.2f} ({(eq / start - 1) * 100:+.2f}%)")
    print(f"Kapanan işlem: {len(c.pf.closed)} | kazanan: {len(wins)}")
    for p in c.pf.positions.values():
        print(f"  açık {p.symbol}: giriş {p.entry:.6g} şimdi {prices[p.symbol]:.6g} "
              f"({(prices[p.symbol] / p.entry - 1) * 100:+.2f}%)")


if __name__ == "__main__":
    main()
