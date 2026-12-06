"""Basketbol taraması: iddaa basketbol oranlarını Pinnacle (pinnapi) adil ihtimalleriyle karşılaştırır.

Futbol kurallarından tamamen ayrıdır (futbol koduna dokunmaz). Çalıştırma:
    python3 -m oranlar.basket [--gun bugun|yarin] [--pencere HH:MM-HH:MM] [--detay] [--esik -5]

Basketbol kuralları:
  B1 Güvenilir piyasa: Pinnacle limiti en az LIMIT_EN_AZ; kadın / genç maçları taranmaz.
  B2 Adil ihtimal: Pinnacle'ın bütün çizgilerinden (marjı ayıklanmış) normal dağılım eğrisi
     çıkarılır; iddaa'nın çizgisi Pinnacle çizgilerinin aralığında olmalı (uzak tahmin yok).
     Bahisler: Maç Sonucu (uzatmalar dahil), Handikap, Alt/Üst (tam maç).
  B3 Yön: seçilen bahsin adil ihtimali günün ilk ölçümüne göre 1 puan ya da daha fazla düşmemiş olmalı.
     Kupon için yalnız adil ihtimali en az %55 olan seçenekler dikkate alınır.
  B4 Değer: iddaa oranı × adil ihtimal − 1 ≥ otomatik eşik = günün basketbol ortalaması + 3 puan
     (futboldaki gibi; iddaa basketbolda ~%20 marj aldığı için değerler genelde eksidir, eşik
     "günün görece en ucuzları"nı seçer). %25'ten iyi "değer" şüphelidir (bayat çizgi / yanlış eşleşme), elenir.
  B5 Kupon MBS'ye göre: MBS 3 → 3'lü; MBS 1-2 → 2'li (en az 1.95), yetmezse 3'lü (en az 2.00).
"""
from __future__ import annotations

import argparse
import json
import itertools
import statistics as st
import sys
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

from . import iddaa
from .api import VERI, ApiHatasi
from .kurallar import Olcumler, _hareket
from .pinnapi import Pinnapi

TR = timezone(timedelta(hours=3))
BASKETBOL_PN, BASKETBOL_IDDAA = 3, 2
MS, HANDIKAP, ALT_UST = 142, 144, 149        # iddaa basketbol pazar kimlikleri (MTID)
LIMIT_EN_AZ = 300                             # Pinnacle limiti bunun altındaysa çizgi güvenilmez
OTO_FARK = 0.03
EN_AZ_IHTIMAL = 0.55
YEDEK_ESIK = -0.12
SUPHELI = 0.25
TOLERANS = 1.0                                # iddaa çizgisi Pinnacle aralığının en fazla bu kadar dışında olabilir
_N = NormalDist()


def _marjsiz(a: float, b: float) -> float:
    ia, ib = 1 / a, 1 / b
    return ia / (ia + ib)


def _egri(noktalar: list[tuple[float, float]]):
    """(çizgi, ihtimal) noktalarından probit doğrusu z = a + b·çizgi. Dönüş (a, b, en_az, en_çok) ya da None."""
    xs = [x for x, _ in noktalar]
    if len(set(xs)) < 2:
        return None
    zs = [_N.inv_cdf(min(max(q, 1e-4), 1 - 1e-4)) for _, q in noktalar]
    mx, mz = st.mean(xs), st.mean(zs)
    b = sum((x - mx) * (z - mz) for x, z in zip(xs, zs)) / sum((x - mx) ** 2 for x in xs)
    return mz - b * mx, b, min(xs), max(xs)


def _ihtimal(egri, cizgi: float) -> float | None:
    if not egri or not (egri[2] - TOLERANS <= cizgi <= egri[3] + TOLERANS):
        return None
    return _N.cdf(egri[0] + egri[1] * cizgi)


def pinnacle_modeli(donem: dict) -> dict:
    """pinnapi tam maç döneminden: Alt/Üst ve handikap eğrileri, MS ihtimali, limit."""
    tot = [t for t in (donem.get("totals") or {}).values() if t.get("over") and t.get("under")]
    spr = [s for s in (donem.get("spreads") or {}).values() if s.get("home") and s.get("away")]
    ml = donem.get("money_line") or {}
    return {
        "ust": _egri([(t["points"], _marjsiz(t["over"], t["under"])) for t in tot]),      # P(Üst) çizgiye göre
        "ev_hnd": _egri([(s["hdp"], _marjsiz(s["home"], s["away"])) for s in spr]),      # P(ev, hnd ile kazanır)
        "ms1": _marjsiz(ml["home"], ml["away"]) if ml.get("home") and ml.get("away") else None,
        "limit": max([t.get("max") or 0 for t in tot] + [s.get("max") or 0 for s in spr] + [0]),
    }


def secenekler(e: dict, model: dict) -> list[dict]:
    """iddaa etkinliğinin her bahis seçeneği için adil ihtimal ve değer."""
    sonuc = []
    for m in e.get("MA", []):
        o = {x["N"]: x["O"] for x in m.get("OCA", []) if x.get("O") and x["O"] > 1}
        if 1 not in o or 2 not in o:
            continue
        sov, mbs = m.get("SOV", 0.0), m.get("MBS", 3)
        if m["MTID"] == ALT_UST:
            pu = _ihtimal(model["ust"], sov)
            if pu is None:
                continue
            ciftler = [(f"Alt {sov:g}", o[1], 1 - pu), (f"Üst {sov:g}", o[2], pu)]
        elif m["MTID"] == HANDIKAP:
            pe = _ihtimal(model["ev_hnd"], sov)
            if pe is None:
                continue
            ciftler = [(f"Hnd 1 ({sov:+g})", o[1], pe), (f"Hnd 2 ({-sov:+g})", o[2], 1 - pe)]
        elif m["MTID"] == MS and model["ms1"]:
            ciftler = [("MS 1", o[1], model["ms1"]), ("MS 2", o[2], 1 - model["ms1"])]
        else:
            continue
        for ad, oran, p in ciftler:
            sonuc.append({"bahis": ad, "oran": oran, "p": p, "deger": oran * p - 1, "mbs": mbs})
    return sonuc


def _kupon(adaylar: list[dict], n: int, en_az: float):
    en_iyi = None
    for k in itertools.combinations(adaylar, n):
        oran = 1.0
        p = 1.0
        for x in k:
            oran *= x["oran"]
            p *= x["p"]
        if oran >= en_az and (en_iyi is None or oran * p > en_iyi[0] * en_iyi[1]):
            en_iyi = (oran, p, k)
    return en_iyi


def _gun_esigi(gun, degerler: list[float]) -> float:
    """Günün eşiği: ilk hesaplandığında kaydedilir, aynı gün sonraki taramalar aynısını kullanır."""
    dosya = VERI / "basket_esik.json"
    try:
        kayit = json.loads(dosya.read_text(encoding="utf-8"))
        if kayit.get("gun") == gun.isoformat():
            return kayit["esik"]
    except (OSError, ValueError, KeyError):
        pass
    if len(degerler) < 15:
        return YEDEK_ESIK
    esik = st.mean(degerler) + OTO_FARK
    try:
        dosya.parent.mkdir(exist_ok=True)
        dosya.write_text(json.dumps({"gun": gun.isoformat(), "esik": esik}), encoding="utf-8")
    except OSError:
        pass
    return esik


def _gun(ad: str):
    bugun = datetime.now(TR).date()
    return {"bugun": bugun, "yarin": bugun + timedelta(days=1)}.get(ad) or datetime.strptime(ad, "%Y-%m-%d").date()


def calistir(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m oranlar.basket", description="iddaa basketbol taraması (Pinnacle'a göre)")
    ap.add_argument("--gun", default="bugun")
    ap.add_argument("--pencere", help="HH:MM-HH:MM başlama saati aralığı (Türkiye saati)")
    ap.add_argument("--esik", type=float, help="değer eşiği, yüzde (varsayılan: günün ortalaması + 3 puan)")
    ap.add_argument("--detay", action="store_true", help="taranan bütün maçları göster")
    a = ap.parse_args(argv)

    try:
        pn = Pinnapi()
        veri = pn._get(f"/kit/v1/prematch/fixtures?sport_id={BASKETBOL_PN}")
    except ApiHatasi as h:
        print(f"Hata: {h}", file=sys.stderr)
        return 1
    simdi = datetime.now(timezone.utc)
    gun = _gun(a.gun)
    alt = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
    ust = alt + timedelta(days=1)
    if a.pencere:
        p1, p2 = (datetime.combine(gun, datetime.strptime(x.strip(), "%H:%M").time(), TR) for x in a.pencere.split("-"))
        alt, ust = max(alt, p1), min(ust, p2 + timedelta(minutes=1))

    bulten = [e for e in iddaa.bulten_cek() if e.get("TYPE") == BASKETBOL_IDDAA and e.get("D") == gun.strftime("%d.%m.%Y")]
    olcum = Olcumler(VERI / "basket_olcum.json")
    sayac = {"B1": 0, "B2": 0, "B3": 0, "B4": 0, "geçti": 0}
    satirlar, kullanilan = [], set()
    for ev in veri.get("events", []):
        if ev.get("parent_id") or not (ev.get("periods") or {}).get("num_0"):
            continue
        bas = datetime.fromisoformat(ev["starts"].replace("Z", "+00:00"))
        gun_bas = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
        if not (simdi < bas and gun_bas <= bas < gun_bas + timedelta(days=1)):
            continue
        pencerede = alt <= bas < ust
        mac = {"participant1Name": ev["home"], "participant2Name": ev["away"], "startTime": ev["starts"]}
        e = iddaa.eslestir(mac, bulten)
        if not e or id(e) in kullanilan:
            continue
        kullanilan.add(id(e))
        ad = f"{e.get('HN', ev['home'])} - {e.get('AN', ev['away'])}"
        saat = bas.astimezone(TR).strftime("%H:%M")
        lig = ev.get("league_name", "")
        satir = {"saat": saat, "mac": ad, "lig": lig}
        if iddaa.genc_ya_da_kadin(e.get("HN", ""), e.get("AN", ""), ev["home"], ev["away"], lig):
            continue
        model = pinnacle_modeli(ev["periods"]["num_0"])
        if model["limit"] < LIMIT_EN_AZ:
            sayac["B1"] += 1
            satirlar.append({**satir, "pencere": pencerede, "sonuc": f"B1 limit {model['limit']}"})
            continue
        sec = secenekler(e, model)
        if not sec:
            sayac["B2"] += 1
            satirlar.append({**satir, "pencere": pencerede, "sonuc": "B2 çizgi uyuşmuyor"})
            continue
        fid = f"pnb{ev['event_id']}"
        olcum.ekle(fid, {s["bahis"]: s["p"] for s in sec}, {}, simdi)
        ilk = olcum.ilk(fid)
        sec = [s for s in sec if s["deger"] < SUPHELI and s["p"] >= EN_AZ_IHTIMAL]
        if not sec:
            satirlar.append({**satir, "pencere": pencerede, "sonuc": "B2 %55 üstü seçenek yok / şüpheli"})
            continue
        for s in sec:
            s["yon"] = _hareket(ilk, s["bahis"], s["p"], simdi)
        uygun = [s for s in sec if s["yon"][2]]
        en_iyi = max(uygun or sec, key=lambda s: s["deger"])
        satirlar.append({**satir, **en_iyi, "pencere": pencerede, "yon_ok": bool(uygun)})
    olcum.kaydet(simdi)

    # B4 eşiği: günün (pencereden bağımsız) en iyi seçeneklerinin ortalaması + 3 puan, gün boyu sabit
    gun_degerleri = [s["deger"] for s in satirlar if "deger" in s]
    if a.esik is not None:
        esik = a.esik / 100
    else:
        esik = _gun_esigi(gun, gun_degerleri)
    gecenler = []
    for s in satirlar:
        if "deger" not in s:
            continue
        if not s["yon_ok"]:
            s["sonuc"] = "B3 yön ❌"
        elif s["deger"] < esik:
            s["sonuc"] = "B4 pahalı"
        else:
            s["sonuc"] = "GEÇTİ 📌"
            if s["pencere"]:
                gecenler.append(s)
    satirlar = [s for s in satirlar if s["pencere"]]
    for s in satirlar:
        anahtar = {"B1": "B1", "B2": "B2", "B3": "B3", "B4": "B4", "GE": "geçti"}[s["sonuc"][:2]]
        sayac[anahtar] += 1

    taranan = len(satirlar)
    print(f"Basketbol: {taranan} iddaa maçı tarandı (kaynak: pinnapi / Pinnacle). Değer eşiği: %{esik * 100:.1f} (günün ort. + 3 puan)")
    print(f"  B1 limit düşük (<{LIMIT_EN_AZ}): {sayac['B1']} · B2 çizgi/ihtimal uygun değil: {sayac['B2']} · "
          f"B3 yön ters: {sayac['B3']} · B4 pahalı: {sayac['B4']} · GEÇEN: {sayac['geçti']}")
    if a.detay:
        print(f"\n{'Saat':6} {'Maç':38} {'Lig':22} {'Bahis':16} {'iddaa':>5} {'Olas':>5} {'Değer':>7} MBS  {'Yön':12} Sonuç")
        for s in sorted(satirlar, key=lambda x: (x["saat"], -x.get("deger", -9))):
            if "bahis" in s:
                yon = f"{s['yon'][0]} {s['yon'][1]}"
                print(f"{s['saat']:6} {s['mac'][:38]:38} {s['lig'][:22]:22} {s['bahis']:16} {s['oran']:5.2f} "
                      f"{s['p'] * 100:4.0f}% {s['deger'] * 100:6.1f}% {s['mbs']:3}  {yon:12} {s['sonuc']}")
            else:
                print(f"{s['saat']:6} {s['mac'][:38]:38} {s['lig'][:22]:22} {'-':16} {'':>5} {'':>5} {'':>7} {'':3}  {'':12} {s['sonuc']}")

    if not gecenler:
        print("\nBasketbolda kuralları geçen bahis yok. Oynamamak en doğrusu.")
        return 0
    print("\nBeş kuralı geçenler (📌):")
    for s in sorted(gecenler, key=lambda x: -x["deger"]):
        print(f"  {s['saat']}  {s['mac'][:40]:40} {s['bahis']:16} {s['oran']:.2f}  %{s['p'] * 100:.0f}  "
              f"değer %{s['deger'] * 100:.1f}  MBS {s['mbs']}  {s['yon'][0]} {s['yon'][1]}  ({s['lig']})")
    mbs3 = [s for s in gecenler if s["mbs"] >= 3]
    mbs12 = [s for s in gecenler if s["mbs"] < 3]
    for ad, havuz, n, en_az in (("2'li (MBS 1-2)", mbs12, 2, 1.95), ("3'lü (MBS 3)", mbs3, 3, 2.0)):
        if len(havuz) < n:
            continue
        k = _kupon(havuz, n, en_az)
        if not k and n == 2 and len(gecenler) >= 3:
            ad, k = "3'lü (2'li yetmedi)", _kupon(gecenler, 3, 2.0)
        if k:
            ilk_saat = min(x["saat"] for x in k[2])
            en_gec = (datetime.strptime(ilk_saat, "%H:%M") - timedelta(minutes=5)).strftime("%H:%M")
            print(f"\nKupon {ad}: oran {k[0]:.2f}, tutma ihtimali %{k[1] * 100:.0f}, değer %{(k[0] * k[1] - 1) * 100:.1f}, en geç {en_gec}")
            for x in k[2]:
                print(f"   {x['saat']}  {x['mac'][:40]:40} {x['bahis']:16} {x['oran']:.2f}  %{x['p'] * 100:.0f}  MBS {x['mbs']}  📌")
    print(f"\nBu çalışma {pn.istek_sayisi} API isteği harcadı (Pinnapi).")
    return 0


if __name__ == "__main__":
    sys.exit(calistir())
