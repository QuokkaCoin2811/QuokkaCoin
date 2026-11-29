"""PitchAPI (api.pitchapi.dev) istemcisi.

Anahtar X-API-KEY başlığıyla gönderilir. PITCHAPI_API_KEY ortam değişkeninden
okunur; bulut oturumunda proxy anahtarı kendisi eklediği için değişken boş olabilir.
Biten maçların istatistikleri değişmediğinden data/cache altında saklanır.
"""

from __future__ import annotations

import csv
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://api.pitchapi.dev/v1"
CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "cache")


def get(path: str, **params) -> dict:
    q = {k: v for k, v in params.items() if v is not None}
    url = f"{BASE}{path}" + (f"?{urllib.parse.urlencode(q)}" if q else "")
    headers = {"Accept": "application/json", "User-Agent": "xlig-model"}
    key = os.environ.get("PITCHAPI_API_KEY")
    if key:
        headers["X-API-KEY"] = key
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r)["data"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(float(e.headers.get("Retry-After") or 2 ** attempt))
                continue
            raise RuntimeError(f"{url} -> {e.code}: {e.read()[:300]!r}") from e
    raise RuntimeError(url)


def leagues() -> dict[str, dict]:
    data = get("/leagues")
    data = data if isinstance(data, list) else data["leagues"]
    return {l["id"]: l for l in data}


def day(date: str, status: str | None = None) -> list[dict]:
    return get(f"/date/{date}", status=status)["matches"]


def match_xg(match_id: str) -> tuple[float, float] | None:
    os.makedirs(CACHE, exist_ok=True)
    fp = os.path.join(CACHE, f"{match_id}.json")
    if os.path.exists(fp):
        with open(fp) as f:
            v = json.load(f)
        return tuple(v) if v else None
    try:
        stats = get(f"/matches/{match_id}/stats")
    except RuntimeError:
        return None
    xg = None
    for p in stats.get("periods", []):
        if p.get("period") != "All":
            continue
        for g in p.get("groups", []):
            for it in g.get("items", []):
                if it.get("key") == "expected_goals":
                    try:
                        xg = (float(it["home"]), float(it["away"]))
                    except (TypeError, ValueError):
                        pass
    with open(fp, "w") as f:
        json.dump(xg, f)
    return xg


def league_season_csv(league_id: str, season: str, out: str, workers: int = 8) -> int:
    """Ligin sezonundaki biten maçları xG ile CSV'ye yazar. Yazılan maç sayısını döndürür."""
    ms = get(f"/leagues/{league_id}/matches", season=season, status="played")["matches"]
    ms = [m for m in ms if m.get("status") == "finished" and m.get("score_home") is not None]
    with ThreadPoolExecutor(workers) as ex:
        xgs = list(ex.map(lambda m: match_xg(m["id"]), ms))
    rows = []
    for m, xg in zip(ms, xgs):
        if xg is None:
            continue
        rows.append([m["date"], m["home_team"]["name"], m["away_team"]["name"],
                     m["score_home"], m["score_away"], f"{xg[0]:.2f}", f"{xg[1]:.2f}"])
    rows.sort(key=lambda r: r[0])
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tarih", "ev", "deplasman", "ev_gol", "dep_gol", "ev_xg", "dep_xg"])
        w.writerows(rows)
    return len(rows)
