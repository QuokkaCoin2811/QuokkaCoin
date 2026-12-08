"""Kadro durumu (yalnız BİLGİ): PitchAPI'den maçların ilk 11'inin resmen açıklanıp açıklanmadığı.

Kullanıcı isteği (8 Aralık): bir hafta yalnız bilgi olarak gösterilsin; kurallara (📌, eşik, yön)
HİÇ etkisi yoktur. Bu modül kurallar/analiz koduna dokunmaz, ayrı komutla çalışır:
    python -m oranlar --kadro --gun bugun --pencere 22:45-23:00
Kimlik bilgisi ortamdaki ağ vekili tarafından eklenir; anahtar kodda yoktur.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

TABAN = "https://api.pitchapi.dev/v1"
TR = timezone(timedelta(hours=3))


def _get(yol: str) -> dict:
    istek = urllib.request.Request(f"{TABAN}{yol}", headers={"Accept": "application/json",
                                                           "User-Agent": "QuokkaCoin-kadro/1.0"})
    with urllib.request.urlopen(istek, timeout=60) as yanit:
        return json.loads(yanit.read().decode("utf-8"))


def maclar(gun) -> list[dict]:
    """Günün PitchAPI maçları (TR saatine göre gün; UTC gün sınırı için önceki/sonraki gün de okunur)."""
    sonuc, gorulen = [], set()
    for g in (gun - timedelta(days=1), gun, gun + timedelta(days=1)):
        try:
            veri = _get(f"/date/{g.isoformat()}?status=all")
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
        for m in veri.get("data", {}).get("matches", []):
            t = datetime.fromisoformat(m["time_utc"].replace("Z", "+00:00")).astimezone(TR)
            if t.date() == gun and m["id"] not in gorulen:
                gorulen.add(m["id"])
                m["_saat"] = t
                sonuc.append(m)
    return sorted(sonuc, key=lambda m: m["_saat"])


def durum(mac_id: str) -> tuple[str, str]:
    """(simge, açıklama): ✅ iki kadro açıklandı · 🟡 yalnız biri · ⏳ henüz yok · — veri yok."""
    try:
        d = _get(f"/matches/{mac_id}/lineups").get("data") or {}
    except (urllib.error.URLError, TimeoutError, OSError):
        return "—", "veri alınamadı"
    ev, dep = d.get("home") or {}, d.get("away") or {}
    acik = [bool(x.get("confirmed")) and len(x.get("starters") or []) >= 11 for x in (ev, dep)]
    if all(acik):
        return "✅", f"kadro açık ({ev.get('formation', '?')} / {dep.get('formation', '?')})"
    if any(acik):
        return "🟡", "yalnız bir takımın kadrosu açık"
    if ev or dep:
        return "⏳", "kadro henüz açıklanmadı (tahmini 11 var)"
    return "—", "kadro verisi yok"


def rapor(gun, pencere: str | None) -> int:
    liste = maclar(gun)
    if pencere:
        p1, p2 = (datetime.combine(gun, datetime.strptime(x.strip(), "%H:%M").time(), TR)
                  for x in pencere.split("-"))
        liste = [m for m in liste if p1 <= m["_saat"] < p2 + timedelta(minutes=1)]
    print("👥 KADRO DURUMU (yalnız bilgi; kurallara etkisi yok — PitchAPI)")
    if not liste:
        print("  Bu aralıkta PitchAPI'nin kapsadığı maç yok (lig kapsam dışı olabilir) → — veri yok.")
        return 0
    for m in liste:
        simge, metin = durum(m["id"])
        print(f"  {m['_saat']:%H:%M}  {m['home_team']['name']} - {m['away_team']['name']}"
              f"  ({m['league']['name']})  {simge} {metin}")
    print("  ✅ iki kadro açık · 🟡 biri açık · ⏳ açıklanmadı · — veri yok / kapsam dışı. "
          "Listede olmayan maçlar kapsam dışıdır.")
    return 0
