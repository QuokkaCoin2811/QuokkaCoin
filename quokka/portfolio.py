"""Sanal (paper) portföy ve ajanların aşamayacağı sert risk kuralları."""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field

from .config import RiskLimits


@dataclass
class Position:
    symbol: str
    qty: float
    entry: float
    stop_loss: float
    take_profit: float
    opened_at: float
    max_hold_hours: float


@dataclass
class Portfolio:
    cash: float
    positions: dict = field(default_factory=dict)
    closed: list = field(default_factory=list)
    day: str = ""
    day_start_equity: float = 0.0

    # ---------- kalıcılık ----------
    @classmethod
    def load(cls, path: str, starting_balance: float) -> "Portfolio":
        if os.path.exists(path):
            with open(path) as f:
                d = json.load(f)
            d["positions"] = {k: Position(**v) for k, v in d["positions"].items()}
            return cls(**d)
        return cls(cash=starting_balance)

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        d = asdict(self)
        with open(path, "w") as f:
            json.dump(d, f, indent=2)

    # ---------- hesaplar ----------
    def equity(self, prices: dict) -> float:
        return self.cash + sum(p.qty * prices.get(s, p.entry) for s, p in self.positions.items())

    def roll_day(self, prices: dict) -> None:
        today = time.strftime("%Y-%m-%d")
        if today != self.day:
            self.day, self.day_start_equity = today, self.equity(prices)

    def buy(self, symbol: str, usd: float, price: float, plan: dict, fee: float) -> Position:
        qty = usd * (1 - fee) / price
        self.cash -= usd
        pos = Position(symbol, qty, price, plan["stop_loss"], plan["take_profit"], time.time(), plan["max_hold_hours"])
        self.positions[symbol] = pos
        return pos

    def sell(self, symbol: str, price: float, reason: str, fee: float) -> dict:
        p = self.positions.pop(symbol)
        proceeds = p.qty * price * (1 - fee)
        self.cash += proceeds
        rec = {"symbol": symbol, "entry": p.entry, "exit": price, "pnl": proceeds - p.qty * p.entry,
               "pnl_pct": round((price / p.entry - 1) * 100, 2), "reason": reason, "closed_at": time.time()}
        self.closed.append(rec)
        return rec

    def check_exits(self, prices: dict, fee: float) -> list[dict]:
        """Stop-loss / hedef / süre dolumu: tamamen kodla, LLM'e sorulmadan."""
        out = []
        for sym, p in list(self.positions.items()):
            px = prices.get(sym)
            if px is None:
                continue
            if px <= p.stop_loss:
                out.append(self.sell(sym, px, "stop_loss", fee))
            elif px >= p.take_profit:
                out.append(self.sell(sym, px, "take_profit", fee))
            elif time.time() - p.opened_at > p.max_hold_hours * 3600:
                out.append(self.sell(sym, px, "time_exit", fee))
        return out


def can_open_any(pf: Portfolio, prices: dict, lim: RiskLimits) -> str | None:
    """Yeni işlem açmaya genel olarak izin var mı? Sorun varsa sebebini döndürür."""
    if len(pf.positions) >= lim.max_open_positions:
        return "maksimum açık pozisyon sayısına ulaşıldı"
    if pf.day_start_equity and pf.equity(prices) < pf.day_start_equity * (1 - lim.max_daily_loss_pct):
        return "günlük zarar limiti aşıldı"
    return None


def validate_trade(pf: Portfolio, prices: dict, symbol: str, price: float, plan: dict,
                   position_pct: float, lim: RiskLimits) -> tuple[float, str | None]:
    """Ajan önerisini sert kurallarla süzer. (izin verilen USD tutarı, red sebebi) döndürür."""
    if symbol in pf.positions:
        return 0, "zaten pozisyon var"
    sl, tp = plan["stop_loss"], plan["take_profit"]
    if not (0 < sl < price < tp):
        return 0, f"geçersiz plan (stop={sl}, fiyat={price}, hedef={tp})"
    stop_dist = (price - sl) / price
    if stop_dist > lim.max_stop_distance_pct:
        return 0, f"stop çok uzak (%{stop_dist * 100:.1f})"
    rr = (tp - price) / (price - sl)
    if rr < lim.min_reward_risk:
        return 0, f"ödül/risk düşük ({rr:.2f})"
    eq = pf.equity(prices)
    pct = min(max(position_pct, 0), lim.max_position_pct, lim.max_risk_per_trade_pct / stop_dist)
    usd = min(eq * pct, pf.cash)
    if usd < 10:
        return 0, "pozisyon çok küçük veya nakit yok"
    return usd, None
