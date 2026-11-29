"""Piyasa verisi: gerçek borsa (ccxt) veya demo için sentetik veri + teknik göstergeler."""
from __future__ import annotations

import math
import random

import pandas as pd

from .config import Settings


def indicators(df: pd.DataFrame) -> dict:
    """OHLCV tablosundan ajanların okuyacağı özet göstergeleri hesaplar."""
    c = df["close"]
    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = 100 - 100 / (1 + gain / loss.replace(0, 1e-12))
    ema20 = c.ewm(span=20, adjust=False).mean()
    ema50 = c.ewm(span=50, adjust=False).mean()
    ema200 = c.ewm(span=200, adjust=False).mean()
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - c.shift()).abs(), (df["low"] - c.shift()).abs()], axis=1
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    vol_ratio = df["volume"].iloc[-24:].mean() / max(df["volume"].iloc[-168:-24].mean(), 1e-12)
    last = float(c.iloc[-1])

    def chg(n: int) -> float:
        return round((last / float(c.iloc[-n - 1]) - 1) * 100, 2) if len(c) > n else 0.0

    return {
        "price": last,
        "change_1h_pct": chg(1),
        "change_24h_pct": chg(24),
        "change_7d_pct": chg(168),
        "rsi14": round(float(rsi.iloc[-1]), 1),
        "ema20": round(float(ema20.iloc[-1]), 8),
        "ema50": round(float(ema50.iloc[-1]), 8),
        "ema200": round(float(ema200.iloc[-1]), 8),
        "trend": "up" if ema20.iloc[-1] > ema50.iloc[-1] > ema200.iloc[-1]
        else "down" if ema20.iloc[-1] < ema50.iloc[-1] < ema200.iloc[-1] else "mixed",
        "atr_pct": round(float(atr.iloc[-1]) / last * 100, 2),
        "volume_ratio_24h_vs_week": round(float(vol_ratio), 2),
        "high_7d": float(df["high"].iloc[-168:].max()),
        "low_7d": float(df["low"].iloc[-168:].min()),
    }


class Market:
    """Gerçek borsadan halka açık veri okur. API anahtarı gerekmez (sadece okuma)."""

    def __init__(self, s: Settings):
        import ccxt

        self.s = s
        self.ex = getattr(ccxt, s.exchange)({"enableRateLimit": True})

    def universe(self) -> list[str]:
        tickers = self.ex.fetch_tickers()
        rows = []
        for sym, t in tickers.items():
            if not sym.endswith(f"/{self.s.quote}") or ":" in sym:
                continue
            base = sym.split("/")[0]
            if base in self.s.excluded_bases or base.endswith(("UP", "DOWN", "BULL", "BEAR")):
                continue
            rows.append((sym, t.get("quoteVolume") or 0))
        rows.sort(key=lambda r: r[1], reverse=True)
        return [r[0] for r in rows[: self.s.universe_size]]

    def ohlcv(self, symbol: str) -> pd.DataFrame:
        raw = self.ex.fetch_ohlcv(symbol, self.s.timeframe, limit=self.s.candles)
        return pd.DataFrame(raw, columns=["ts", "open", "high", "low", "close", "volume"])

    def price(self, symbol: str) -> float:
        return float(self.ex.fetch_ticker(symbol)["last"])


class DemoMarket:
    """İnternet/borsa erişimi olmadan sistemi denemek için sentetik piyasa."""

    BASES = ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX", "LINK", "DOT", "SUI", "TON"]

    def __init__(self, s: Settings, seed: int = 7):
        self.s = s
        self.rng = random.Random(seed)
        self.frames: dict[str, pd.DataFrame] = {}
        for i, b in enumerate(self.BASES):
            self.frames[f"{b}/{s.quote}"] = self._walk(start=10 ** self.rng.uniform(-1, 4.8),
                                                      drift=self.rng.uniform(-0.002, 0.003))

    def _walk(self, start: float, drift: float) -> pd.DataFrame:
        rows, p = [], start
        for t in range(self.s.candles):
            o = p
            p = max(p * math.exp(drift + self.rng.gauss(0, 0.012)), 1e-9)
            hi, lo = max(o, p) * (1 + abs(self.rng.gauss(0, 0.004))), min(o, p) * (1 - abs(self.rng.gauss(0, 0.004)))
            rows.append([t, o, hi, lo, p, self.rng.uniform(1e5, 1e6) * (1 + t / self.s.candles)])
        return pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])

    def universe(self) -> list[str]:
        return list(self.frames)

    def ohlcv(self, symbol: str) -> pd.DataFrame:
        return self.frames[symbol]

    def price(self, symbol: str) -> float:
        return float(self.frames[symbol]["close"].iloc[-1])

    def step(self) -> None:
        """Demo modunda her döngüde piyasayı bir mum ilerletir."""
        for sym, df in self.frames.items():
            p = float(df["close"].iloc[-1]) * math.exp(self.rng.gauss(0.0005, 0.015))
            new = pd.DataFrame([[len(df), df["close"].iloc[-1], p * 1.004, p * 0.996, p,
                                 df["volume"].iloc[-1]]], columns=df.columns)
            self.frames[sym] = pd.concat([df.iloc[1:], new], ignore_index=True)
