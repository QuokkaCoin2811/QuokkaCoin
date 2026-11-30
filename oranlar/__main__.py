"""Kullanım:  python -m oranlar [--saat 12] [--hepsi] [--esik 0]

Önümüzdeki saatlerde başlayacak futbol maçları için Singbet ve SBOBET
oranlarını çeker, karşılaştırır ve Pinnacle'a göre adil orandan yüksek
oranları (pozitif beklenen değer) listeler.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone

from .analiz import mac_analizi, oranlari_cikar, ortak_kararlar, pazar_tablosu
from .api import VERI, ApiHatasi, OddsPapi

TR = timezone(timedelta(hours=3))


def _zaman(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def calistir(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m oranlar", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--saat", type=float, default=12, help="şu andan itibaren kaç saatlik maçlar (varsayılan 12)")
    ap.add_argument("--bahisciler", default="singbet,sbobet", help="karşılaştırılacak siteler")
    ap.add_argument("--referans", default="pinnacle", help="adil oran için ölçü site ('yok' = kapalı)")
    ap.add_argument("--esik", type=float, default=0.0, help="değerli sayılacak en düşük beklenen kâr, %% (varsayılan 0)")
    ap.add_argument("--hepsi", action="store_true", help="yalnız ana çizgileri değil tüm çizgileri göster")
    ap.add_argument("--tek-site", action="store_true", help="sadece bir sitede oranı olan maçları da göster")
    ap.add_argument("--gun", help="tek bir günün bülteni (Türkiye saati): 'bugun', 'yarin' ya da YYYY-AA-GG")
    ap.add_argument("--ortak", action="store_true",
                    help="iki sitenin aynı tarafı favori gördüğü bahisleri listele (referans site kullanılmaz)")
    a = ap.parse_args(argv)

    bahisciler = [b.strip() for b in a.bahisciler.split(",") if b.strip()]
    referans = None if a.referans.lower() in ("yok", "none", "") or a.ortak else a.referans

    try:
        api = OddsPapi()
        simdi = datetime.now(timezone.utc)
        bitis = simdi + timedelta(hours=a.saat)
        if a.gun:
            bugun = datetime.now(TR).date()
            gun = {"bugun": bugun, "yarin": bugun + timedelta(days=1)}.get(a.gun.lower())
            gun = gun or datetime.strptime(a.gun, "%Y-%m-%d").date()
            bas = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
            simdi, bitis = max(simdi, bas.astimezone(timezone.utc)), (bas + timedelta(days=1)).astimezone(timezone.utc)
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        maclar = [
            m for m in api.maclar(simdi.strftime(fmt), bitis.strftime(fmt))
            if m.get("statusId") == 0 and _zaman(m["startTime"]) > simdi
        ]
        if not maclar:
            print("Bu aralıkta başlamamış, oranı olan maç yok.")
            return 0
        tanim, sonuc_adi = pazar_tablosu(api.pazarlar())
        turnuvalar = sorted({m["tournamentId"] for m in maclar})
        mac_idleri = {m["fixtureId"]: m for m in maclar}

        kaynak: dict[str, dict[str, dict]] = {}
        for bm in bahisciler + ([referans] if referans else []):
            for kayit in api.turnuva_oranlari(bm, turnuvalar):
                if kayit["fixtureId"] in mac_idleri:
                    o = oranlari_cikar(kayit, bm, tanim, sonuc_adi)
                    if o:
                        kaynak.setdefault(kayit["fixtureId"], {})[bm] = o
    except ApiHatasi as h:
        print(f"Hata: {h}", file=sys.stderr)
        return 1

    if a.ortak:
        return ortak_raporu(mac_idleri, kaynak, bahisciler, api)

    rapor, degerliler = [], []
    for fid, m in sorted(mac_idleri.items(), key=lambda x: x[1]["startTime"]):
        k = kaynak.get(fid, {})
        siteler = [bm for bm in bahisciler if bm in k]
        if not siteler or (len(siteler) < len(bahisciler) and not a.tek_site):
            continue
        mac = {
            "id": fid,
            "saat": _zaman(m["startTime"]).astimezone(TR).strftime("%d.%m %H:%M"),
            "lig": f"{m.get('categoryName', '')} - {m.get('tournamentName', '')}",
            "ev": m["participant1Name"].strip(),
            "dep": m["participant2Name"].strip(),
        }
        satirlar = [s for s in mac_analizi(mac, k, bahisciler, referans) if a.hepsi or s["ana"]]
        if not satirlar:
            continue
        print(f"\n{mac['saat']}  {mac['ev']} - {mac['dep']}   ({mac['lig']})  [{', '.join(siteler)}]")
        for s in satirlar:
            fiyat = "  ".join(f"{bm}:{f:g}" for bm, f in s["fiyatlar"].items())
            adil = f"adil {s['adil_oran']:.2f}  BD {s['bd'] * 100:+.1f}%" if s["bd"] is not None else "adil -"
            isaret = "  <== DEĞERLİ" if s["bd"] is not None and s["bd"] * 100 > a.esik else ""
            print(f"   {s['pazar'].etiket():<14} {s['etiket']:<28} {fiyat:<30} {adil}{isaret}")
            if isaret:
                degerliler.append((mac, s))
        rapor.append({**mac, "satirlar": [
            {**s, "pazar": s["pazar"].etiket()} for s in satirlar
        ]})

    print("\n" + "=" * 70)
    if not rapor:
        print("İki sitede birden oranı olan maç yok (tek siteyi görmek için --tek-site).")
    elif degerliler:
        print(f"Adil orandan yüksek {len(degerliler)} seçenek:")
        for mac, s in sorted(degerliler, key=lambda x: -x[1]["bd"]):
            bm, f = s["en_iyi"]
            print(f"  {mac['saat']} {mac['ev']} - {mac['dep']}: {s['pazar'].etiket()} {s['etiket']} "
                  f"@ {f} ({bm}), adil {s['adil_oran']:.2f}, beklenen kâr {s['bd'] * 100:+.1f}%")
    else:
        print("Adil orandan yüksek oran yok: oynamamak en iyisi.")
    print(f"Bu çalışma {api.istek_sayisi} API isteği harcadı.")

    VERI.mkdir(exist_ok=True)
    dosya = VERI / f"oranlar_{datetime.now(TR):%Y%m%d_%H%M}.json"
    dosya.write_text(json.dumps(rapor, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"Ayrıntılar: {dosya.relative_to(VERI.parent)}")
    return 0


def _mac_bilgisi(fid: str, m: dict) -> dict:
    return {
        "id": fid,
        "saat": _zaman(m["startTime"]).astimezone(TR).strftime("%d.%m %H:%M"),
        "lig": f"{m.get('categoryName', '')} - {m.get('tournamentName', '')}",
        "ev": m["participant1Name"].strip(),
        "dep": m["participant2Name"].strip(),
    }


def ortak_raporu(mac_idleri: dict, kaynak: dict, bahisciler: list[str], api: OddsPapi) -> int:
    rapor = []
    ortak_say = 0
    for fid, m in sorted(mac_idleri.items(), key=lambda x: x[1]["startTime"]):
        k = kaynak.get(fid, {})
        if not all(bm in k for bm in bahisciler):
            continue
        mac = _mac_bilgisi(fid, m)
        kararlar = ortak_kararlar(mac, k, bahisciler)
        if not kararlar:
            continue
        rapor.append({**mac, "kararlar": kararlar})
        print(f"\n{mac['saat']}  {mac['ev']} - {mac['dep']}   ({mac['lig']})")
        for c in kararlar:
            isaret = "✅ ORTAK" if c["ortak"] else "❌ ayrı "
            ortak_say += c["ortak"]
            ayr = "  ".join(f"{bm}: {v}" for bm, v in c["ayrinti"].items())
            print(f"   {isaret} {c['tur']:<4} {c['karar']:<34} {ayr}")
    print("\n" + "=" * 70)
    print(f"İki sitede ortak {len(rapor)} maç, {ortak_say} ortak karar.")
    print(f"Bu çalışma {api.istek_sayisi} API isteği harcadı.")
    VERI.mkdir(exist_ok=True)
    dosya = VERI / f"ortak_{datetime.now(TR):%Y%m%d_%H%M}.json"
    dosya.write_text(json.dumps(rapor, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Ayrıntılar: {dosya.relative_to(VERI.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(calistir())
