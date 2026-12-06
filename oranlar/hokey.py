"""Buz hokeyi taraması (yalnız Alt/Üst): iddaa oranlarını Pinnacle (pinnapi) adil ihtimalleriyle karşılaştırır.

Futbol ve basketbol kurallarından ayrıdır. Çalıştırma:
    python3 -m oranlar.hokey [--gun bugun|yarin] [--pencere HH:MM-HH:MM] [--detay] [--esik -12]

iddaa hokey Alt/Üst'ü NORMAL SÜRE (60 dk) içindir; bu yüzden Pinnacle'ın normal süre dönemi kullanılır
(yoksa uzatmalı maç çizgilerinden ~0.2 gol düşülür).

Hokey kuralları:
  H1 Güvenilir piyasa: genç (MHL, WHL, OHL, U20, NCAA...), kadın ve 3. lig ve altı maçlar taranmaz;
     Pinnacle'da normal süre Alt/Üst çizgisi olmalı (limit en az LIMIT_EN_AZ).
  H2 Adil ihtimal: iddaa çizgisi Pinnacle'da aynen varsa marjı ayıklanmış oran, yoksa Pinnacle
     çizgilerinden kurulan Poisson gol modeli. Çizgi Pinnacle aralığının en fazla 1 gol dışında olabilir.
     Yalnız adil ihtimali en az %55 olan taraf (Alt ya da Üst).
  H3 Yön: seçilen bahsin ihtimali günün ilk ölçümüne göre 1 puan ya da daha fazla düşmemiş olmalı.
  H4 Değer: iddaa oranı × adil ihtimal − 1 ≥ günün ortalaması + 3 puan (gün boyu sabit); %25'ten iyisi şüpheli.
  H5 Kupon MBS'ye göre: MBS 3 → 3'lü; MBS 1-2 → 2'li (en az 1.95), yetmezse 3'lü (en az 2.00).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics as st
import sys
from datetime import datetime, timedelta, timezone

from . import iddaa
from .api import VERI, ApiHatasi
from .basket import _gun, _kupon, _marjsiz
from .kurallar import Olcumler, _hareket
from .pinnapi import Pinnapi

TR = timezone(timedelta(hours=3))
HOKEY_PN, HOKEY_IDDAA = 4, 4
ALT_UST = 364                       # iddaa hokey Alt/Üst (N=1 Alt, N=2 Üst)
LIMIT_EN_AZ = 50                    # Avrupa liglerinde Pinnacle maç öncesi limiti genelde 50'dir; maça yakın yükselir
OTO_FARK = 0.03
EN_AZ_IHTIMAL = 0.55
YEDEK_ESIK = -0.12
SUPHELI = 0.25
UZATMA_GOLU = 0.2
_GENC = re.compile(r"junior|\bmhl\b|\bwhl\b|western hockey|\bohl\b|ontario hockey|\bqmjhl\b|\bushl\b|\bncaa\b|"
                   r"\bu ?(1[6-9]|20)\b|women|kadın|\(k\)|"
                   r"hockeyettan|division 1|\b2\. ?liga\b|regionalliga|oberliga", re.I)   # genç, kadın, 3. lig ve altı


def _poisson_cdf(k: int, lam: float) -> float:
    if k < 0:
        return 0.0
    terim = toplam = math.exp(-lam)
    for i in range(1, k + 1):
        terim *= lam / i
        toplam += terim
    return toplam


def _ust_orani(cizgi: float, lam: float) -> float:
    """Poisson'a göre: Üst / (Üst + Alt), tam sayı çizgide iade (push) hariç."""
    if cizgi != int(cizgi):
        return 1 - _poisson_cdf(int(cizgi), lam)
    k = int(cizgi)
    ust, alt = 1 - _poisson_cdf(k, lam), _poisson_cdf(k - 1, lam)
    return ust / (ust + alt)


def _lambda(cizgi: float, p_ust: float) -> float:
    lo, hi = 0.3, 15.0
    for _ in range(60):
        orta = (lo + hi) / 2
        if _ust_orani(cizgi, orta) < p_ust:
            lo = orta
        else:
            hi = orta
    return (lo + hi) / 2


def pinnacle_modeli(periyotlar: dict) -> dict | None:
    """Normal süre gol modeli: {çizgi: p_üst} (doğrudan), λ (Poisson), limit, aralık."""
    for anahtar, duzeltme in (("num_6", 0.0), ("num_0", UZATMA_GOLU)):
        tot = [t for t in ((periyotlar.get(anahtar) or {}).get("totals") or {}).values() if t.get("over") and t.get("under")]
        if tot:
            break
    else:
        return None
    dogrudan = {float(t["points"]) - duzeltme: _marjsiz(t["over"], t["under"]) for t in tot}
    lam = st.mean(_lambda(c + duzeltme, p) for c, p in dogrudan.items()) - duzeltme
    return {"dogrudan": dogrudan if not duzeltme else {}, "lam": lam, "limit": max(t.get("max") or 0 for t in tot),
            "aralik": (min(dogrudan), max(dogrudan))}


def secenekler(e: dict, model: dict) -> list[dict]:
    sonuc = []
    for m in e.get("MA", []):
        if m["MTID"] != ALT_UST:
            continue
        o = {x["N"]: x["O"] for x in m.get("OCA", []) if x.get("O") and x["O"] > 1}
        if 1 not in o or 2 not in o:
            continue
        c = float(m.get("SOV", 0))
        if not (model["aralik"][0] - 1 <= c <= model["aralik"][1] + 1):
            continue
        pu = model["dogrudan"].get(c)
        if pu is None:
            pu = _ust_orani(c, model["lam"])
        for ad, oran, p in ((f"Alt {c:g}", o[1], 1 - pu), (f"Üst {c:g}", o[2], pu)):
            sonuc.append({"bahis": ad, "oran": oran, "p": p, "deger": oran * p - 1, "mbs": m.get("MBS", 3)})
    return sonuc


def _gun_esigi(gun, degerler: list[float]) -> float:
    dosya = VERI / "hokey_esik.json"
    try:
        kayit = json.loads(dosya.read_text(encoding="utf-8"))
        if kayit.get("gun") == gun.isoformat():
            return kayit["esik"]
    except (OSError, ValueError, KeyError):
        pass
    if len(degerler) < 10:
        return YEDEK_ESIK
    esik = st.mean(degerler) + OTO_FARK
    try:
        dosya.parent.mkdir(exist_ok=True)
        dosya.write_text(json.dumps({"gun": gun.isoformat(), "esik": esik}), encoding="utf-8")
    except OSError:
        pass
    return esik


def calistir(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m oranlar.hokey", description="iddaa buz hokeyi Alt/Üst taraması")
    ap.add_argument("--gun", default="bugun")
    ap.add_argument("--pencere", help="HH:MM-HH:MM başlama saati aralığı (Türkiye saati)")
    ap.add_argument("--esik", type=float, help="değer eşiği, yüzde (varsayılan: günün ortalaması + 3 puan)")
    ap.add_argument("--detay", action="store_true")
    a = ap.parse_args(argv)

    try:
        pn = Pinnapi()
        veri = pn._get(f"/kit/v1/prematch/fixtures?sport_id={HOKEY_PN}")
    except ApiHatasi as h:
        print(f"Hata: {h}", file=sys.stderr)
        return 1
    simdi = datetime.now(timezone.utc)
    gun = _gun(a.gun)
    gun_bas = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
    alt, ust = gun_bas, gun_bas + timedelta(days=1)
    if a.pencere:
        p1, p2 = (datetime.combine(gun, datetime.strptime(x.strip(), "%H:%M").time(), TR) for x in a.pencere.split("-"))
        alt, ust = max(alt, p1), min(ust, p2 + timedelta(minutes=1))

    bulten = [e for e in iddaa.bulten_cek() if e.get("TYPE") == HOKEY_IDDAA and e.get("D") == gun.strftime("%d.%m.%Y")]
    olcum = Olcumler(VERI / "hokey_olcum.json")
    satirlar, kullanilan = [], set()
    for ev in veri.get("events", []):
        if ev.get("parent_id") or not ev.get("periods"):
            continue
        bas = datetime.fromisoformat(ev["starts"].replace("Z", "+00:00"))
        if not (simdi < bas and gun_bas <= bas < gun_bas + timedelta(days=1)):
            continue
        e = iddaa.eslestir({"participant1Name": ev["home"], "participant2Name": ev["away"], "startTime": ev["starts"]}, bulten)
        if not e or id(e) in kullanilan:
            continue
        kullanilan.add(id(e))
        lig = ev.get("league_name", "")
        if _GENC.search(lig) or iddaa.genc_ya_da_kadin(e.get("HN", ""), e.get("AN", ""), ev["home"], ev["away"]):
            continue
        satir = {"saat": bas.astimezone(TR).strftime("%H:%M"), "mac": f"{e.get('HN', ev['home'])} - {e.get('AN', ev['away'])}",
                 "lig": lig, "pencere": alt <= bas < ust}
        model = pinnacle_modeli(ev["periods"])
        if not model or model["limit"] < LIMIT_EN_AZ:
            satirlar.append({**satir, "sonuc": f"H1 limit {model['limit'] if model else 0}"})
            continue
        sec = secenekler(e, model)
        fid = f"pnh{ev['event_id']}"
        if sec:
            olcum.ekle(fid, {s["bahis"]: s["p"] for s in sec}, {}, simdi)
        sec = [s for s in sec if s["deger"] < SUPHELI and s["p"] >= EN_AZ_IHTIMAL]
        if not sec:
            satirlar.append({**satir, "sonuc": "H2 çizgi/ihtimal uygun değil"})
            continue
        ilk = olcum.ilk(fid)
        for s in sec:
            s["yon"] = _hareket(ilk, s["bahis"], s["p"], simdi)
        uygun = [s for s in sec if s["yon"][2]]
        en_iyi = max(uygun or sec, key=lambda s: s["deger"])
        satirlar.append({**satir, **en_iyi, "yon_ok": bool(uygun)})
    olcum.kaydet(simdi)

    esik = a.esik / 100 if a.esik is not None else _gun_esigi(gun, [s["deger"] for s in satirlar if "deger" in s])
    gecenler = []
    for s in satirlar:
        if "deger" not in s:
            continue
        s["sonuc"] = "H3 yön ❌" if not s["yon_ok"] else ("H4 pahalı" if s["deger"] < esik else "GEÇTİ 📌")
        if s["sonuc"].startswith("GEÇTİ") and s["pencere"]:
            gecenler.append(s)
    satirlar = [s for s in satirlar if s["pencere"]]
    say = lambda on: sum(s["sonuc"].startswith(on) for s in satirlar)
    print(f"Buz hokeyi (Alt/Üst, normal süre): {len(satirlar)} iddaa maçı tarandı (kaynak: pinnapi / Pinnacle). "
          f"Değer eşiği: %{esik * 100:.1f} (günün ort. + 3 puan)")
    print(f"  H1 limit düşük (<{LIMIT_EN_AZ}): {say('H1')} · H2 çizgi/ihtimal uygun değil: {say('H2')} · "
          f"H3 yön ters: {say('H3')} · H4 pahalı: {say('H4')} · GEÇEN: {say('GEÇTİ')}")
    if a.detay:
        print(f"\n{'Saat':6} {'Maç':38} {'Lig':24} {'Bahis':9} {'iddaa':>5} {'Olas':>5} {'Değer':>7} MBS  {'Yön':12} Sonuç")
        for s in sorted(satirlar, key=lambda x: x["saat"]):
            if "bahis" in s:
                print(f"{s['saat']:6} {s['mac'][:38]:38} {s['lig'][:24]:24} {s['bahis']:9} {s['oran']:5.2f} "
                      f"{s['p'] * 100:4.0f}% {s['deger'] * 100:6.1f}% {s['mbs']:3}  {s['yon'][0] + ' ' + s['yon'][1]:12} {s['sonuc']}")
            else:
                print(f"{s['saat']:6} {s['mac'][:38]:38} {s['lig'][:24]:24} {'-':9} {'':>5} {'':>5} {'':>7} {'':3}  {'':12} {s['sonuc']}")
    if not gecenler:
        print("\nHokeyde kuralları geçen bahis yok. Oynamamak en doğrusu.")
        print(f"\nBu çalışma {pn.istek_sayisi} API isteği harcadı (Pinnapi).")
        return 0
    print("\nBeş kuralı geçenler (📌):")
    for s in sorted(gecenler, key=lambda x: -x["deger"]):
        print(f"  {s['saat']}  {s['mac'][:40]:40} {s['bahis']:9} {s['oran']:.2f}  %{s['p'] * 100:.0f}  "
              f"değer %{s['deger'] * 100:.1f}  MBS {s['mbs']}  {s['yon'][0]} {s['yon'][1]}  ({s['lig']})")
    for ad, havuz, n, en_az in (("2'li (MBS 1-2)", [s for s in gecenler if s["mbs"] < 3], 2, 1.95),
                                ("3'lü (MBS 3)", [s for s in gecenler if s["mbs"] >= 3], 3, 2.0)):
        if len(havuz) < n:
            continue
        k = _kupon(havuz, n, en_az)
        if not k and n == 2 and len(gecenler) >= 3:
            ad, k = "3'lü (2'li yetmedi)", _kupon(gecenler, 3, 2.0)
        if k:
            en_gec = (datetime.strptime(min(x["saat"] for x in k[2]), "%H:%M") - timedelta(minutes=5)).strftime("%H:%M")
            print(f"\nKupon {ad}: oran {k[0]:.2f}, tutma ihtimali %{k[1] * 100:.0f}, değer %{(k[0] * k[1] - 1) * 100:.1f}, en geç {en_gec}")
            for x in k[2]:
                print(f"   {x['saat']}  {x['mac'][:40]:40} {x['bahis']:9} {x['oran']:.2f}  %{x['p'] * 100:.0f}  MBS {x['mbs']}  📌")
    print(f"\nBu çalışma {pn.istek_sayisi} API isteği harcadı (Pinnapi).")
    return 0


if __name__ == "__main__":
    sys.exit(calistir())
