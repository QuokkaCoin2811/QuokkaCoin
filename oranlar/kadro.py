"""Kadro durumu (yalnız BİLGİ): PitchAPI'den maçların ilk 11'inin resmen açıklanıp açıklanmadığı.

Kullanıcı isteği (8 Aralık): bir hafta yalnız bilgi olarak gösterilsin; kurallara (⭐, eşik, yön)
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


# ---------------------------------------------------------------------------
# 6. KURAL (K6, kullanıcı isteği 8 Aralık): --kadro-kurali ile dilim taramalarında kadro etkili olur.
#   PitchAPI'nin kapsadığı maçta iki kadro resmen açıklanmadıysa (⏳/🟡) maç ⭐ OLAMAZ ("K6 kadro ⏳").
#   PitchAPI kapsamı dışındaki ligler (—) eskisi gibi değerlendirilir (40 dk düzeni).
#   Bayrak verilmezse bu kod hiç çalışmaz; sabah ölçümü ve erken bakışlar etkilenmez.
# ---------------------------------------------------------------------------
_ONBELLEK: dict = {}


def _benzer(a: str, b: str) -> float:
    """iddaa.benzerlik + kısaltma desteği (QPR = Queens Park Rangers, PSG = Paris Saint-Germain)."""
    from . import iddaa
    r = iddaa.benzerlik(a, b)
    kisa, uzun = sorted((a, b), key=len)
    harfler = "".join(k[0] for k in uzun.replace("-", " ").split() if k[:1].isalpha()).lower()
    if 2 <= len(kisa.strip()) <= 4 and kisa.strip().lower() == harfler:
        r = max(r, 0.9)
    return r


def mac_bul(ev: str, dep: str, saat: datetime, gun) -> dict | None:
    """iddaa maçını (ev, dep, TR saati) PitchAPI maçıyla eşleştirir: saat ±10 dk ve takım adı benzerliği."""
    from . import iddaa
    if gun not in _ONBELLEK:
        _ONBELLEK[gun] = maclar(gun)
    en_iyi, puan = None, 0.0
    for m in _ONBELLEK[gun]:
        if abs((m["_saat"] - saat).total_seconds()) > 600:
            continue
        p = _benzer(ev, m["home_team"]["name"]) + _benzer(dep, m["away_team"]["name"])
        if p > puan:
            en_iyi, puan = m, p
    return en_iyi if puan >= 1.4 else None


def k6(ev: str, dep: str, saat: datetime) -> tuple[bool, str, str]:
    """(geçer_mi, simge, açıklama). Kapsam dışı ya da veri alınamazsa geçer (eski düzen)."""
    m = mac_bul(ev, dep, saat, saat.date())
    if m is None:
        return True, "—", "kadro verisi yok (kapsam dışı)"
    simge, metin = durum(m["id"])
    if simge == "✅":
        return True, simge, metin
    if simge == "—":
        return True, simge, metin
    return False, simge, metin
