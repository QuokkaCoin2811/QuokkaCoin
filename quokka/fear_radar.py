"""BTC Korku Radarı için günlük veri dosyası üretir.

Kaynaklar (anahtar gerekmez):
  - Korku & Açgözlülük endeksi: api.alternative.me/fng (2018'den bugüne)
  - BTC/USD günlük kapanış: api.coingecko.com (ücretsiz katman son 365 gün)

Çıktı: {"rows": [...], "meta": [...]} biçiminde JSON. Her satır bir gün:
  date (YYYY-MM-DD), fng (0-100), fng_class, price (yoksa null), ma200 (yoksa null)

Kullanım: python -m quokka.fear_radar çıktı.json
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.request

FNG_URL = "https://api.alternative.me/fng/?limit=0&format=json"
CG_URL = ("https://api.coingecko.com/api/v3/coins/bitcoin/market_chart"
          "?vs_currency=usd&days=365&interval=daily")


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "fear-radar/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _day(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


def build() -> dict:
    fng = {}
    for x in _get(FNG_URL)["data"]:
        fng[_day(int(x["timestamp"]))] = (int(x["value"]), x["value_classification"])

    prices = {}
    for ms, p in _get(CG_URL)["prices"]:
        prices[_day(ms / 1000)] = round(p, 2)  # gün içinde son değer kalır

    days = sorted(set(fng) | set(prices))
    rows, window = [], []
    for d in days:
        p = prices.get(d)
        ma200 = None
        if p is not None:
            window.append(p)
            if len(window) >= 200:
                ma200 = round(sum(window[-200:]) / 200, 2)
        f = fng.get(d)
        rows.append({
            "date": d,
            "fng": f[0] if f else None,
            "fng_class": f[1] if f else None,
            "price": p,
            "ma200": ma200,
        })
    with open(__file__, encoding="utf-8") as fh:
        code = fh.read()
    return {
        "rows": rows,
        "meta": [
            {"label": "fear_radar.py", "value": code, "type": "code", "lang": "python"},
            {"label": "Kaynaklar", "value": "api.alternative.me/fng, api.coingecko.com (365 gün)"},
            {"label": "Üretildi", "value": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")},
        ],
    }


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "fear_radar.json"
    data = build()
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    last = data["rows"][-1]
    print(f"{len(data['rows'])} satır -> {out}; son gün {last}")
