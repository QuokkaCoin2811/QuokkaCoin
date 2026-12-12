"""Kullanım:  python -m oranlar [--saat 12] [--hepsi] [--esik 0]
            python -m oranlar --iddaa [--gun bugun] [--kasa 1000]
            python -m oranlar --kurallar [--gun bugun]

Önümüzdeki saatlerde başlayacak futbol maçları için Singbet ve SBOBET
oranlarını çeker, karşılaştırır ve Pinnacle'a göre adil orandan yüksek
oranları (pozitif beklenen değer) listeler.

--iddaa: iddaa bültenini Pinnacle, Singbet ve SBOBET'in adil oranlarıyla
karşılaştırır; yalnız iddaa'nın adil orandan YÜKSEK oran verdiği bahisleri
listeler (tekli oynanmak üzere) ve data/deger_kayit.csv dosyasına kaydeder.

--kurallar: iddaa gol bahislerini (1.5 / 2.5 / 3.5 Alt/Üst) beş kurala göre süzer:
ana çizgi, çizgiden uzaklık, oran hareketi yönü, değer (en az -%12) ve en fazla
2 maçlık kupon. Oran hareketi için günün ilk ölçümü saklanır; sabah bir kez,
maçlardan 1-2 saat önce bir kez daha çalıştırın.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone

import csv
from statistics import median

from . import deger, iddaa, kurallar, pinnapi
from .analiz import mac_analizi, oranlari_cikar, ortak_kararlar, pazar_tablosu
from .api import VERI, ApiHatasi, OddsPapi

TR = timezone(timedelta(hours=3))


def _zaman(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _gun(metin: str):
    bugun = datetime.now(TR).date()
    gun = {"bugun": bugun, "yarin": bugun + timedelta(days=1)}.get(metin.lower())
    return gun or datetime.strptime(metin, "%Y-%m-%d").date()


def yogun_raporu(a, pencere_dk: int = 60, hazirlik_dk: int = 40) -> int:
    """Günün iddaa 2.5 Alt/Üst açık futbol maçlarından en kalabalık başlama saati aralığını bulur.

    Tarama saati = aralığın ilk maçından `hazirlik_dk` dakika önce (kadrolar açıklanmış,
    kupon yatırmaya 15-20 dakika kalır). Nesine bülteni + OddsPapi maç listesi (1 istek).
    """
    from collections import Counter

    gun = _gun(a.gun or "bugun")
    simdi = datetime.now(TR)
    hazirlik = timedelta(minutes=hazirlik_dk)
    etk = [e for e in iddaa.futbol(iddaa.bulten_cek(), gun) if iddaa.pazar(e, iddaa.ALT_UST[2.5])]
    # Yalnız OddsPapi'de de bulunan (taranabilecek) maçlar sayılır: 1 API isteği
    bas_g = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    try:
        if (a.kaynak or ("pinnapi" if pinnapi.anahtar_bul() else "oddspapi")) == "pinnapi":
            api = pinnapi.Pinnapi()
            op = api.maclar()
        else:
            api = OddsPapi()
            op = api.maclar(bas_g.astimezone(timezone.utc).strftime(fmt),
                            (bas_g + timedelta(days=1)).astimezone(timezone.utc).strftime(fmt))
        etk = [e for e in etk if not iddaa.genc_ya_da_kadin(e["HN"], e["AN"])
               and any(iddaa.eslesme_puani(m, e) >= 1.5 for m in op)]
        print(f"({type(api).__name__} ile eşleşen maçlar sayıldı; {api.istek_sayisi} API isteği)")
        k = api.kota() if hasattr(api, "kota") else None
        if k:
            print(f"KOTA: {k[0]}/{k[1]} kullanıldı, {k[1] - k[0]} kaldı.")
    except ApiHatasi as h:
        print(f"OddsPapi okunamadı ({h}); yalnız iddaa bülteni sayılıyor.")
    saatler = sorted(datetime.strptime(f"{e['D']} {e['T']}", "%d.%m.%Y %H:%M").replace(tzinfo=TR) for e in etk)
    saatler = [t for t in saatler if t - hazirlik > simdi]
    if not saatler:
        print("Bu gün için taranacak saati gelmemiş maç kalmadı.")
        return 0
    print(f"{gun:%d.%m.%Y}: iddaa'da 2.5 Alt/Üst oranı açık, henüz taranabilecek {len(saatler)} maç.")
    for saat, n in sorted(Counter(t.strftime("%H:00") for t in saatler).items()):
        print(f"  {saat}  {'#' * n} {n}")
    pen = timedelta(minutes=pencere_dk)

    def sayi(s):
        return sum(s <= t < s + pen for t in saatler)
    bas = max(saatler, key=lambda s: (sayi(s), -s.timestamp()))
    icinde = [t for t in saatler if bas <= t < bas + pen]
    son = icinde[-1]
    print(f"\nEn yoğun aralık: {bas:%H:%M}-{son:%H:%M} ({len(icinde)} maç). "
          f"Tarama saati: {bas - hazirlik:%H:%M}, kupon en geç {bas - timedelta(minutes=5):%H:%M}.")
    print(f"YOGUN_PENCERE={bas:%H:%M}-{son:%H:%M} TARAMA={bas - hazirlik:%H:%M}")
    return 0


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
    ap.add_argument("--iddaa", action="store_true",
                    help="iddaa'da adil orandan yüksek (pozitif beklenen değerli) bahisleri bul")
    ap.add_argument("--kurallar", action="store_true",
                    help="iddaa gol bahislerini beş kurala göre süz (ana çizgi, uzaklık, yön, değer, kupon)")
    ap.add_argument("--tum-gol", action="store_true",
                    help="--kurallar: 2.5 Üst/Alt yerine tüm gol bahislerini (1.5/2.5/3.5 Alt ve Üst) tara")
    ap.add_argument("--sadece-ust", action="store_true",
                    help="--kurallar: yalnız 2.5 Üst tara (2.5 Alt eklenmeden önceki davranış)")
    ap.add_argument("--kupon", default="2:1.95,3:2.0,15:2.0",
                    help="--kurallar: kupon boyutu:en düşük toplam oran (varsayılan 2:1.95,3:2.0,15:2.0)")
    ap.add_argument("--deger-esigi", type=float,
                    help="--kurallar: en kötü kabul edilen değer, %% (ör. -10). Verilmezse günün iddaa "
                         "ortalamasından 3 puan iyi olacak şekilde otomatik ayarlanır")
    ap.add_argument("--keskin",
                    help="adil oranın hesaplanacağı siteler (varsayılan --iddaa: pinnacle,singbet,sbobet; "
                         "--kurallar: pinnacle). Az site = az istek")
    ap.add_argument("--en-az-site", type=int, default=2, help="--iddaa: adil oran için gereken en az site sayısı")
    ap.add_argument("--kasa", type=float, help="--iddaa: toplam bahis bütçeniz; bahis başına önerilen tutarı hesaplar")
    ap.add_argument("--pencere",
                    help="yalnız bu saat aralığında başlayan maçlar (Türkiye saati), ör. 22:30-23:15. Az maç = az istek")
    ap.add_argument("--mbs-kupon", action="store_true",
                    help="--kurallar: kupon boyutunu beş kuralı geçen maçların MBS'si belirler "
                         "(MBS 3 varsa 3'lü, MBS 1-2 ise 2'li; kupon o maçı içerir)")
    ap.add_argument("--detay", action="store_true",
                    help="--kurallar: taranan her maçı (elenenler dahil) ana çizgi, ihtimal, oran ve elenme nedeniyle listele")
    ap.add_argument("--kaynak", choices=("pinnapi", "oddspapi"),
                    help="--kurallar / --yogun için Pinnacle oran kaynağı (varsayılan: PINNAPI_KEY varsa pinnapi, "
                         "günde 100 istek ve tarama başına 1 istek; yoksa oddspapi)")
    ap.add_argument("--kombine", action="store_true",
                    help="--kurallar --pencere (pinnapi; --mbs-kupon ile otomatik açık): bu kümenin teyitli ⭐ maçlarını günün geri kalanındaki "
                         "⭐ adaylarıyla (⏳ teyitsiz, kadrolar açıklanmamış) birleştiren kombine kupon da öner")
    ap.add_argument("--erken", action="store_true",
                    help="--kurallar --gun yarin --pencere 00:00-09:00: gece maçlarına erken bakış (kadrolar yok). "
                         "Yön kuralı sıkı (önceki ölçüm şart, yarım puandan fazla düşüş eler); bugünün kilitli eşiği "
                         "kullanılır, yarının eşiği kilitlenmez; geçenler 🌙 aday diye işaretlenir")
    ap.add_argument("--alt-lig", action="store_true",
                    help="--kurallar (pinnapi): YALNIZ 3. lig ve altı maçları ayrı bölüm olarak tara (⬇️ ALT LİG). "
                         "Kendi eşik ve ilk ölçüm dosyaları (altlig_*) kullanılır; ana tarama hiç etkilenmez. "
                         "Genç/kadın maçları yine taranmaz")
    ap.add_argument("--yogun", action="store_true",
                    help="iddaa bülteninden günün en yoğun maç saatini ve tarama saatini bul (1 API isteği)")
    ap.add_argument("--kadro", action="store_true",
                    help="--gun/--pencere aralığındaki maçların kadro durumu (PitchAPI; yalnız bilgi, kurallara etkisi yok, "
                         "pinnapi kredisi harcamaz)")
    ap.add_argument("--kadro-kurali", action="store_true",
                    help="--kurallar dilim taraması: 6. kural (K6). PitchAPI'nin kapsadığı maçta iki kadro resmen "
                         "açıklanmadıysa maç ⭐ olamaz; kapsam dışı ligler eskisi gibi. Sabah ölçümünde ve erken "
                         "bakışta kullanılmaz")
    a = ap.parse_args(argv)
    if a.yogun:
        return yogun_raporu(a)
    if a.kadro:
        from . import kadro
        return kadro.rapor(_gun(a.gun or "bugun"), a.pencere)

    if a.kaynak is None:
        a.kaynak = "pinnapi" if pinnapi.anahtar_bul() and not a.keskin else "oddspapi"
    if a.kurallar and a.kaynak == "pinnapi":
        return pinnapi_kurallar(a)

    bahisciler = [b.strip() for b in a.bahisciler.split(",") if b.strip()]
    referans = None if a.referans.lower() in ("yok", "none", "") or a.ortak else a.referans

    try:
        api = OddsPapi()
        simdi = datetime.now(timezone.utc)
        bitis = simdi + timedelta(hours=a.saat)
        if a.gun:
            gun = _gun(a.gun)
            bas = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
            simdi, bitis = max(simdi, bas.astimezone(timezone.utc)), (bas + timedelta(days=1)).astimezone(timezone.utc)
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        maclar = [
            m for m in api.maclar(simdi.strftime(fmt), bitis.strftime(fmt))
            if m.get("statusId") == 0 and _zaman(m["startTime"]) > simdi
        ]
        if a.pencere:
            gun = _gun(a.gun or "bugun")
            p1, p2 = (datetime.combine(gun, datetime.strptime(x.strip(), "%H:%M").time(), TR)
                      for x in a.pencere.split("-"))
            maclar = [m for m in maclar if p1 <= _zaman(m["startTime"]) <= p2]
        if not maclar:
            print("Bu aralıkta başlamamış, oranı olan maç yok.")
            return 0
        tanim, sonuc_adi = pazar_tablosu(api.pazarlar())
        if a.kurallar:
            return kurallar_raporu(a, api, maclar, tanim, sonuc_adi)
        if a.iddaa:
            return iddaa_raporu(a, api, maclar, tanim, sonuc_adi, simdi)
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


def _iddaa_verisi(api: OddsPapi, maclar: list[dict], tanim: dict, sonuc_adi: dict, keskin: list[str]):
    """iddaa bültenini OddsPapi maçlarıyla eşler ve eşleşenlerin keskin site oranlarını çeker."""
    eslesme = _bulten_eslestir(maclar)
    if not eslesme:
        return {}, {}
    turnuvalar = sorted({m["tournamentId"] for m, _ in eslesme.values()})
    print(f"iddaa bülteninde {len(eslesme)} maç eşleşti ({len(turnuvalar)} turnuva). Oranlar çekiliyor...")

    kaynak: dict[str, dict] = {}
    try:
        for bm in keskin:
            for kayit in api.turnuva_oranlari(bm, turnuvalar):
                if kayit["fixtureId"] in eslesme:
                    o = oranlari_cikar(kayit, bm, tanim, sonuc_adi)
                    if o:
                        kaynak.setdefault(kayit["fixtureId"], {})[bm] = o
    except ApiHatasi as h:
        print(f"Uyarı: oranların bir kısmı çekilemedi ({h}). Eldeki verilerle devam ediliyor.", file=sys.stderr)
    return eslesme, kaynak


ALT_LIG_MODU = False  # --alt-lig: yalnız 3. lig ve altı (ayrı bölüm, ayrı dosyalar)
# Kullanıcı isteği (8 Aralık): alt lig bölümünde istenmeyen ligler (ana taramayı etkilemez)
ALT_LIG_HARIC = re.compile(r"spain - (tercera|primera federaci|segunda federaci)", re.I)


def _veri_adi(ad: str) -> str:
    """Alt lig modunda eşik/ölçüm dosyaları ayrıdır (altlig_ öneki); ana taramanın dosyalarına dokunulmaz."""
    return ("altlig_" + ad) if ALT_LIG_MODU else ad


def _bulten_eslestir(maclar: list[dict]) -> dict:
    """Maçları (OddsPapi biçimi) iddaa bülteniyle eşler: {fixtureId: (maç, iddaa etkinliği)}."""
    bulten = iddaa.bulten_cek()
    gunler = sorted({_zaman(m["startTime"]).astimezone(TR).date() for m in maclar})
    etkinlikler = [e for g in gunler for e in iddaa.futbol(bulten, g)]

    # Yalnız iddaa bülteninde olan maçların turnuvaları için oran çek (kota tasarrufu)
    eslesme = {}
    for m in maclar:
        e = iddaa.eslestir(m, [x for x in etkinlikler if x["D"] == _zaman(m["startTime"]).astimezone(TR).strftime("%d.%m.%Y")])
        if e:
            eslesme[m["fixtureId"]] = (m, e)
    # Aynı iddaa maçına birden fazla OddsPapi maçı eşleşirse (ör. genç takımlar) en benzerini tut
    en_iyi: dict[int, str] = {}
    for fid, (m, e) in eslesme.items():
        onceki = en_iyi.get(id(e))
        if onceki is None or iddaa.eslesme_puani(m, e) > iddaa.eslesme_puani(eslesme[onceki][0], e):
            en_iyi[id(e)] = fid
    eslesme = {fid: eslesme[fid] for fid in en_iyi.values()}
    # Kullanıcı isteği: genç (U19/U21/U23...), kadın takımı ve 3. lig ve altı maçlar taranmaz.
    # --alt-lig (ALT_LIG_MODU): tersine YALNIZ 3. lig ve altı alınır (genç/kadın yine hariç); ayrı bölüm.
    return {fid: (m, e) for fid, (m, e) in eslesme.items()
            if iddaa.alt_lig(m.get("tournamentName", "")) == ALT_LIG_MODU
            and not (ALT_LIG_MODU and ALT_LIG_HARIC.search(m.get("tournamentName", "")))
            and not iddaa.genc_ya_da_kadin(e["HN"], e["AN"], m["participant1Name"], m["participant2Name"],
                                          m.get("tournamentName", ""))}


def _keskin(a, varsayilan: str) -> list[str]:
    return [b.strip() for b in (a.keskin or varsayilan).split(",") if b.strip()]


def iddaa_raporu(a, api: OddsPapi, maclar: list[dict], tanim: dict, sonuc_adi: dict, bas: datetime) -> int:
    eslesme, kaynak = _iddaa_verisi(api, maclar, tanim, sonuc_adi, _keskin(a, "pinnacle,singbet,sbobet"))
    if not eslesme:
        print("iddaa bülteninde eşleşen maç bulunamadı.")
        return 0

    bulunan = []
    for fid, (m, e) in eslesme.items():
        for b in deger.degerli_bahisler(e, kaynak.get(fid, {}), a.en_az_site, a.esik / 100):
            bulunan.append((e, b))
    bulunan.sort(key=lambda x: (x[0]["T"], -x[1]["bd"]))

    print("\n" + "=" * 78)
    if not bulunan:
        print("Bugün iddaa'da adil orandan yüksek oran yok. Oynamamak en doğrusu.")
    else:
        print(f"iddaa'da adil orandan YÜKSEK {len(bulunan)} bahis (her biri TEKLİ oynanmalı):\n")
        print(f"{'Saat':<6} {'Maç':<38} {'Bahis':<9} {'iddaa':>6} {'Adil':>6} {'Olas.':>6} {'BD':>7} {'MBS':>4}"
              + ("  Tutar" if a.kasa else ""))
        for e, b in bulunan:
            satir = (f"{e['T']:<6} {(e['HN'] + ' - ' + e['AN'])[:38]:<38} {b['bahis']:<9} {b['iddaa']:>6.2f} "
                     f"{b['adil']:>6.2f} {b['olasilik'] * 100:>5.0f}% {b['bd'] * 100:>+6.1f}% {e.get('EMBS', '?'):>4}")
            if a.kasa:
                satir += f"  {a.kasa * deger.kelly_payi(b['iddaa'], b['olasilik']):.0f}"
            if b["yayilim"] > 0.05:
                satir += "  (siteler ayrışıyor)"
            print(satir)
        print("\nNotlar: BD = 1 birimlik bahiste beklenen kâr. MBS'si 1'den büyük bahisler tekli oynanamaz.")
        print("Avantaj küçüktür ve tek bahiste sık sık kaybedilir; sonuç ancak çok sayıda bahiste ortaya çıkar.")
        _kaydet(bulunan, a.kasa)
    print(f"Bu çalışma {api.istek_sayisi} API isteği harcadı.")
    return 0


def pinnapi_kurallar(a) -> int:
    """--kurallar taramasını pinnapi (Pinnacle) oranlarıyla yapar: tek API isteği."""
    global ALT_LIG_MODU
    ALT_LIG_MODU = bool(getattr(a, "alt_lig", False))
    if ALT_LIG_MODU:
        print("⬇️ ALT LİG BÖLÜMÜ: yalnız 3. lig ve altı (genç/kadın hariç). Pinnacle limiti düşük, oranlar daha az "
              "keskin: ayrı değerlendir, düşük tutar. Kendi eşiği ve ölçümü var; ana tarama etkilenmez.")
    try:
        api = pinnapi.Pinnapi()
        maclar = api.maclar()
    except ApiHatasi as h:
        print(f"Hata: {h}", file=sys.stderr)
        return 1
    hepsi = maclar
    simdi = datetime.now(timezone.utc)
    gun = _gun(a.gun or "bugun")
    bas = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
    # Başlamamış (simdi'den sonra) ve [alt, ust) aralığında başlayan maçlar
    alt, ust = (bas, bas + timedelta(days=1)) if a.gun else (simdi, simdi + timedelta(hours=a.saat))
    if a.pencere:
        p1, p2 = (datetime.combine(gun, datetime.strptime(x.strip(), "%H:%M").time(), TR) for x in a.pencere.split("-"))
        alt, ust = max(alt, p1), min(ust, p2 + timedelta(minutes=1))
    maclar = [m for m in maclar if simdi < _zaman(m["startTime"]) and alt <= _zaman(m["startTime"]) < ust]
    if not maclar:
        print("Bu aralıkta başlamamış, oranı olan maç yok.")
        return 0
    eslesme = _bulten_eslestir(maclar)
    kaynak = {fid: {"pinnacle": m["_kayit"]} for fid, (m, _) in eslesme.items()}
    if eslesme:
        print(f"iddaa bülteninde {len(eslesme)} maç eşleşti (kaynak: pinnapi / Pinnacle).")
    else:
        print("iddaa bülteninde eşleşen maç bulunamadı.")
        return 0
    gun_degerleri = None
    if a.pencere:
        # Otomatik eşik pencereden değil günün tüm iddaa maçlarından hesaplanır (gün içinde tutarlı kalsın)
        gun_mac = [m for m in hepsi if simdi < _zaman(m["startTime"]) and bas <= _zaman(m["startTime"]) < bas + timedelta(days=1)]
        gun_es = _bulten_eslestir(gun_mac)
        if a.tum_gol:
            kurallar.SECILI = None
        elif a.sadece_ust:
            kurallar.SECILI = ("2.5 Üst",)
        bahisler = kurallar.SECILI or (None,)
        gun_degerleri = {b: [d for fid, (m, e) in gun_es.items()
                             for d in kurallar.gol_degerleri(e, {"pinnacle": m["_kayit"]}, b)] for b in bahisler}
    sonra = None
    if (a.kombine or a.mbs_kupon) and a.pencere:
        # Günün geri kalanı: bu pencereden sonra başlayan bugünkü maçlar (kadroları henüz yok → ⏳ teyitsiz)
        gec = [m for m in hepsi if ust <= _zaman(m["startTime"]) < bas + timedelta(days=1)]
        es2 = _bulten_eslestir(gec) if gec else {}
        sonra = (es2, {fid: {"pinnacle": m["_kayit"]} for fid, (m, _) in es2.items()})
    a.gun_kilidi = bas.date().isoformat() if a.pencere else None
    if a.erken:
        # Erken bakış: yön kuralı sıkı, hiçbir eşik kilitlenmez/yazılmaz.
        # Gündüz (bugünün maçları, ☀️): sabah kilitlenen günün eşiği okunur ve ölçüm dosyasına YAZILMAZ;
        # böylece günün normal taramaları (özellikle 2.5 Üst) erken bakış hiç yapılmamış gibi aynı kalır.
        # Gece (yarının 00:00-09:00 maçları, 🌙): eşik o günün bülteninden hesaplanır (kilitlenmez); ilk
        # ölçüm kaydedilir (23:30 erken bakışın yön kuralı bu ölçümü kullanır).
        kurallar.ERKEN = True
        gunduz = gun == datetime.now(TR).date()
        isaret = "☀️" if gunduz else "🌙"
        a.gun_kilidi = gun.isoformat() if gunduz else None
        a.olcum_yazma = gunduz
        sonra = None
        print(f"{isaret} {'GÜNDÜZ' if gunduz else 'GECE'} ERKEN BAKIŞ: kadrolar açıklanmadı. Beş kuralı geçenler "
              f"{isaret} ADAY (⭐ değil); yön kuralı sıkı (sabah ölçümü şart, yarım puandan fazla düşüş eler). "
              + ("Günün kilitli eşikleri kullanılır; ölçüm kaydedilmez (normal taramalar etkilenmez)."
                 if gunduz else "Eşik o günün bülteninden hesaplanır ama kilitlenmez."))
    if a.erken:
        # Çıktıda ⭐ yerine ☀️/🌙 (aday): bu maçlar kadro açıklanmadan değerlendirildi
        class _Ay:
            def __init__(self, akis):
                self.akis = akis
            def write(self, metin):
                return self.akis.write(metin.replace("⭐", isaret))
            def __getattr__(self, ad):
                return getattr(self.akis, ad)
        eski, sys.stdout = sys.stdout, _Ay(sys.stdout)
        try:
            return kurallar_raporu(a, api, maclar, {}, {}, veri=(eslesme, kaynak), sonra=None,
                                   gun_degerleri=gun_degerleri)
        finally:
            sys.stdout = eski
    return kurallar_raporu(a, api, maclar, {}, {}, veri=(eslesme, kaynak), sonra=sonra, gun_degerleri=gun_degerleri)


def _kombine_yaz(gecenler: list, sonra, olcum, simdi, en_az: int, esik, yalniz: str | None = None) -> None:
    """Bu kümenin teyitli ⭐'larını günün geri kalanındaki ⭐ adaylarıyla (⏳) birleştiren kombine."""
    es2, kaynak2 = sonra
    adaylar = []
    for fid, (m, e) in es2.items():
        durum, ayrinti = kurallar.mac_degerlendir(e, kaynak2.get(fid, {}), olcum.ilk(fid), simdi, en_az, esik,
                                                  yalniz)
        if durum == "geçti":
            uygun = list(ayrinti)
            if uygun:
                adaylar.append((e, max(uygun, key=lambda b: b["bd"])))
    print(f"\n⏳ Günün geri kalanında beş kuralı şu an geçen aday: {len(adaylar)} maç "
          "(kadroları açıklanmadı, teyitsiz).")
    if not gecenler:
        print("  Bu kümede teyitli ⭐ olmadığı için teyitsiz kombine önerilmiyor.")
        return
    if not adaylar:
        print("  Birleştirilecek teyitsiz aday yok.")
        return
    teyitli = {id(e) for e, _ in gecenler}
    havuz = [(e, b) for e, b in gecenler] + adaylar
    for n in (3, 4):
        secim = kurallar.kupon_kur(havuz, n, 2.0, teyitli)
        if not secim:
            print(f"\n  ⏳ Kombine {n}'lü (en az 2.00): kurulamadı.")
            continue
        oran = olas = dc = 1.0
        for _, b in secim:
            oran, olas, dc = oran * b["iddaa"], olas * b["olasilik"], dc * (1 + b["bd"])
        ilk = datetime.strptime(min(e["T"] for e, _ in secim), "%H:%M") - timedelta(minutes=5)
        print(f"\n  ⏳ Kombine {n}'lü → oran {oran:.2f}, tutma ihtimali %{olas * 100:.0f}, değer %{(dc - 1) * 100:+.1f}, "
              f"en geç {ilk:%H:%M}")
        for e, b in sorted(secim, key=lambda x: x[0]["T"]):
            isaret = "⭐ teyitli" if id(e) in teyitli else "⭐ ⏳ teyitsiz"
            print(f"     {e['T']}  {(e['HN'] + ' - ' + e['AN'])[:34]:<34} {b['bahis']:<8} {b['iddaa']:>5.2f}  "
                  f"%{b['olasilik'] * 100:.0f}  {b['bd'] * 100:+.1f}%  MBS {e.get('EMBS', '?')}  {isaret}")
    print("  ⚠️ ⏳ maçların kadrosu henüz yok; akşam ters dönebilirler. Asıl öneri bu kümenin kendi kuponudur.")


def kurallar_raporu(a, api, maclar: list[dict], tanim: dict, sonuc_adi: dict, veri=None, sonra=None,
                    gun_degerleri=None) -> int:
    keskin = ["pinnacle"] if veri is not None else _keskin(a, "pinnacle")
    en_az = min(a.en_az_site, len(keskin))
    eslesme, kaynak = veri if veri is not None else _iddaa_verisi(api, maclar, tanim, sonuc_adi, keskin)
    if not eslesme:
        print("iddaa bülteninde eşleşen maç bulunamadı.")
        return 0

    simdi = datetime.now(TR)
    olcum = kurallar.Olcumler(VERI / _veri_adi("kurallar_ilk_olcum.json"))
    if a.tum_gol:
        kurallar.SECILI = None
    elif a.sadece_ust:
        kurallar.SECILI = ("2.5 Üst",)
    bahisler = kurallar.SECILI or (None,)
    esik, ortlar = {}, {}
    for bahis in bahisler:
        ad = bahis or "gol bahisleri"
        if a.deger_esigi is not None:
            esik[bahis], ortlar[bahis] = a.deger_esigi / 100, None
            continue
        degerler = (gun_degerleri or {}).get(bahis) or \
            [d for fid, (m, e) in eslesme.items() for d in kurallar.gol_degerleri(e, kaynak.get(fid, {}), bahis)]
        esik[bahis], ortlar[bahis] = kurallar.otomatik_esik(
            degerler, VERI / _veri_adi(kurallar.esik_dosya_adi(bahis)), gun=a.gun_kilidi if gun_degerleri else None)
        if len(degerler) < 20:
            print(f"{ad}: bültende az maç var ({len(degerler)}); son kayıtlı eşik kullanılıyor.")
    if bahisler == (None,):
        esik = esik[None]
    gruplar = bahisler
    sayac = {g: {"veri yok": 0, "kural2": 0, "kural3": 0, "kural4": 0, "kural6": 0, "geçti": 0} for g in gruplar}
    # K6 (kadro): yalnız --kadro-kurali ile ve erken bakış dışında; beş kuralı geçen maç için PitchAPI'ye bakılır
    k6_acik = bool(getattr(a, "kadro_kurali", False)) and not getattr(a, "erken", False)
    k6_durum = {}
    tum_gecenler = {g: [] for g in gruplar}
    tum_adaylar = {g: [] for g in gruplar}
    detaylar = []
    for fid, (m, e) in sorted(eslesme.items(), key=lambda x: x[1][1]["T"]):
        siteler = kaynak.get(fid, {})
        durumlar = {}
        for g in gruplar:
            durum, ayrinti = kurallar.mac_degerlendir(e, siteler, olcum.ilk(fid), simdi, en_az, esik, g)
            if durum == "geçti" and k6_acik:
                if fid not in k6_durum:
                    from . import kadro
                    k6_durum[fid] = kadro.k6(e["HN"], e["AN"], _zaman(m["startTime"]).astimezone(TR))
                if not k6_durum[fid][0]:
                    durum = "kural6"
            sayac[g][durum] += 1
            durumlar[g] = durum
            if durum == "geçti":
                tum_gecenler[g] += [(e, b) for b in ayrinti]
            # Kupon için aday: kural 2 ve 3'ü geçen en iyi bahis (kural 4 kupon kurulurken değere göre gözetilir)
            _, hepsi = kurallar.mac_degerlendir(e, siteler, olcum.ilk(fid), simdi, en_az, -1.0, g)
            if isinstance(hepsi, list) and hepsi:
                tum_adaylar[g].append((e, max(hepsi, key=lambda b: b["bd"])))
        if a.detay:
            detaylar.append((e, durumlar, siteler, olcum.ilk(fid)))
        if siteler:
            olas = [deger.site_olasiliklari(k) for k in siteler.values()]
            p = {b: sum(o[b] for o in olas if b in o) / sum(b in o for o in olas) for b in olas[0]}
            olcum.ekle(fid, p, deger.iddaa_oranlari(e), simdi)
    if not getattr(a, "olcum_yazma", False):
        olcum.kaydet(simdi)

    print("\n" + "=" * 78)
    for bahis in bahisler:
        e_ = kurallar.esik_sec(esik, bahis)
        ad = {"MS": "Maç Sonucu (favori)"}.get(bahis, bahis or "gol")
        if ortlar[bahis] is not None:
            print(f"Bugün iddaa {ad} bahislerinin ortalama değeri %{ortlar[bahis] * 100:+.1f}. Otomatik eşik: "
                  f"%{e_ * 100:+.1f} (ortalamadan {kurallar.OTO_FARK * 100:.0f} puan ucuz).")
        else:
            print(f"{ad} değer eşiği: %{e_ * 100:+.1f}")
    print(f"{len(eslesme)} maç tarandı:")
    for g in gruplar:
        sy = sayac[g]
        k2 = "favori < %60" if g == "MS" else "ana çizgi"
        print(f"  {(g or 'Gol'):<8} K2 ({k2}): {sy['kural2']:>3} · K3 yön: {sy['kural3']:>2} · K4 değer: {sy['kural4']:>2}"
              f" · eksik: {sy['veri yok']:>2}" + (f" · K6 kadro: {sy['kural6']:>2}" if k6_acik else "")
              + f" · {'ALTI' if k6_acik else 'BEŞ'} KURALI GEÇEN: {sy['geçti']}")

    neden = {"veri yok": "oran eksik", "kural2": "K2 çizgi", "kural3": "K3 yön ❌", "kural4": "K4 pahalı",
             "kural6": "K6 kadro ⏳", "geçti": "GEÇTİ ⭐"}
    if k6_acik:
        print("\n👥 KURAL 6 (kadro): beş kuralı geçen maçların kadro durumu (PitchAPI):")
        if not k6_durum:
            print("  Beş kuralı geçen maç yok; kadroya bakılmadı.")
        for fid, (gec, simge, metin) in sorted(k6_durum.items(), key=lambda x: eslesme[x[0]][1]["T"]):
            e_ = eslesme[fid][1]
            print(f"  {e_['T']}  {e_['HN']} - {e_['AN']}: {simge} {metin} → "
                  + ("⭐ olabilir" if gec else "⭐ OLAMAZ (kadro bekleniyor; maçtan ~15 dk önce tekrar bakılmalı)"))
    gol_gruplari = [g for g in gruplar if g != "MS"]
    if detaylar and gol_gruplari:
        print(f"\nTaranan maçlar — gol (ana ≥ 3 → 2.5 Üst, ana ≤ 2 → 2.5 Alt, arası Üst gösterilir):\n"
              f"{'Saat':<6} {'Maç':<34} {'Bahis':<7} {'Ana':>4} {'Gol':>4} {'iddaa':>5} "
              f"{'Olas.':>5} {'Değer':>6} {'MBS':>3}  {'Yön':<12} Sonuç")
        for e, durumlar, siteler, ilk in detaylar:
            anlar = [x for x in (kurallar.ana_cizgi(k) for k in siteler.values()) if x]
            olas = [deger.site_olasiliklari(k) for k in siteler.values()]
            ana_d = median(c for c, _ in anlar) if anlar else None
            gb = "2.5 Alt" if (ana_d is not None and ana_d <= 2.0 and
                               (kurallar.SECILI is None or "2.5 Alt" in kurallar.SECILI)) else "2.5 Üst"
            durum = durumlar.get(gb, durumlar.get(None, durumlar[gol_gruplari[0]]))
            ps = [o[gb] for o in olas if gb in o]
            oran = deger.iddaa_oranlari(e).get(gb)
            ana = f"{ana_d:g}" if anlar else "-"
            gol = f"{sum(l for _, l in anlar) / len(anlar):.1f}" if anlar else "-"
            pp = sum(ps) / len(ps) if ps else None
            yon = kurallar._hareket(ilk, gb, pp, simdi)[:2] if pp else ("", "")
            print(f"{e['T']:<6} {(e['HN'] + ' - ' + e['AN'])[:34]:<34} {gb.replace('2.5 ', ''):<7} {ana:>4} {gol:>4} "
                  f"{(f'{oran:.2f}' if oran else '-'):>5} {(f'{pp * 100:.0f}%' if pp else '-'):>5} "
                  f"{(f'{(oran * pp - 1) * 100:+.1f}%' if oran and pp else '-'):>6} {e.get('EMBS', '?'):>3}  "
                  f"{(yon[0] + ' ' + yon[1]):<12} {neden[durum] if oran else 'iddaa oranı kapalı'}")
    if detaylar and "MS" in gruplar:
        print(f"\nTaranan maçlar — Maç Sonucu (favori; kazanma ihtimali en az %{kurallar.MS_EN_AZ * 100:.0f} olmalı):\n"
              f"{'Saat':<6} {'Maç':<34} {'Bahis':<7} {'iddaa':>5} {'Olas.':>5} {'Değer':>6} {'MBS':>3}  {'Yön':<12} Sonuç")
        for e, durumlar, siteler, ilk in detaylar:
            olas = [deger.site_olasiliklari(k) for k in siteler.values()]
            p1 = [o["MS 1"] for o in olas if "MS 1" in o]
            p2 = [o["MS 2"] for o in olas if "MS 2" in o]
            if not (p1 and p2):
                continue
            fav, pp = ("MS 1", sum(p1) / len(p1)) if sum(p1) / len(p1) >= sum(p2) / len(p2) else ("MS 2", sum(p2) / len(p2))
            oran = deger.iddaa_oranlari(e).get(fav)
            yon = kurallar._hareket(ilk, fav, pp, simdi)[:2]
            print(f"{e['T']:<6} {(e['HN'] + ' - ' + e['AN'])[:34]:<34} {fav:<7} "
                  f"{(f'{oran:.2f}' if oran else '-'):>5} {pp * 100:>4.0f}% "
                  f"{(f'{(oran * pp - 1) * 100:+.1f}%' if oran else '-'):>6} {e.get('EMBS', '?'):>3}  "
                  f"{(yon[0] + ' ' + yon[1]):<12} {neden[durumlar['MS']] if oran else 'iddaa oranı kapalı'}")
    for grup in gruplar:
        gecenler = tum_gecenler[grup]
        kupon_adaylari = tum_adaylar[grup]
        if grup is not None:
            baslik = "MAÇ SONUCU" if grup == "MS" else grup.upper()
            print(f"\n{'─' * 30} {baslik} {'─' * 30}")
        if not gecenler:
            print(f"\n{('Maç Sonucu' if grup == 'MS' else grup) or 'Gol bahsi'}: bugün kuralları geçen maç yok. "
                  "Oynamamak en doğrusu.")
        else:
            gecenler.sort(key=lambda x: -x[1]["bd"])
            print(f"\n{'Saat':<6} {'Maç':<34} {'Bahis':<8} {'iddaa':>5} {'Adil':>5} {'Olas.':>5} {'Değer':>6} "
                  f"{'Ana':>4} {'Gol':>4} {'MBS':>3}  Yön")
            for e, b in gecenler:
                isaret = "✅" if b["bd"] >= 0 else "🟡"
                iddaa_hareket = (f", iddaa {b['iddaa_ilk']:g}→{b['iddaa']:g}"
                                 if b["iddaa_ilk"] and b["iddaa_ilk"] != b["iddaa"] else "")
                print(f"{e['T']:<6} {(e['HN'] + ' - ' + e['AN'])[:34]:<34} {b['bahis']:<8} {b['iddaa']:>5.2f} "
                      f"{b['adil']:>5.2f} {b['olasilik'] * 100:>4.0f}% {b['bd'] * 100:>+5.1f}% {b['ana']:>4g} "
                      f"{b['gol']:>4.1f} {e.get('EMBS', '?'):>3}  {b['yon']} {b['yon_metin']}{iddaa_hareket} {isaret}"
                      f"{'  💎 GÜÇLÜ' if kurallar.guclu_mu(e, b, esik) else ''}")
            guclu = [(e, b) for e, b in gecenler if kurallar.guclu_mu(e, b, esik)]
            print(f"💎 GÜÇLÜ ⭐ (değer ≥ eşik+{kurallar.GUCLU_DEGER_FARKI * 100:.0f}, yön ≥ +"
                  f"{kurallar.GUCLU_YON * 100:.0f} puan, MBS {kurallar.GUCLU_MBS}): "
                  + (", ".join(f"{e['T']} {e['HN']} - {e['AN']} {b['bahis']} {b['iddaa']:g}" for e, b in guclu)
                     if guclu else "yok"))
        kuponlar = []
        for parca in a.kupon.split(","):
            boyut, _, oran_s = parca.strip().partition(":")
            if boyut:
                kuponlar.append((int(boyut), float(oran_s or 2.0)))
        zorunlular = {}
        if a.mbs_kupon:
            # Kupon boyutu, beş kuralı geçen maçların MBS'sinden: MBS 3 → 3'lü, MBS 1-2 → 2'li
            en_az_oranlar = dict(kuponlar)
            kuponlar = []
            for e, _ in gecenler:
                n = max(2, int(e.get("EMBS") or 1))
                zorunlular.setdefault(n, set()).add(id(e))
            kuponlar = [(n, en_az_oranlar.get(n, kurallar.EN_AZ_KUPON_ORANI)) for n in sorted(zorunlular)]
            print("\nKuponlar MBS'ye göre: " + (", ".join(
                f"{n}'li (MBS {'1-2' if n == 2 else n} olan {len(zorunlular[n])} maç kuralları geçti)"
                for n in sorted(zorunlular)) if zorunlular else "beş kuralı geçen maç yok, kupon yok."))
        gecen_idler = {id(e) for e, _ in gecenler}
        print(f"\nKuponlar (aday: kural 2 ve 3'ü geçen {len(kupon_adaylari)} maç, toplam oranı eşiği aşan ve "
              f"değeri en iyi kombinasyon seçilir; ⭐ olmalı = beş kuralı geçti, * = kural 4'ün altında):")
        for n, en_az_oran in sorted(kuponlar):
            secim = kurallar.kupon_kur(kupon_adaylari, n, en_az_oran, zorunlular.get(n))
            if not secim and a.mbs_kupon and n == 2 and 3 not in zorunlular:
                # 2.5 Üst oranları düşük olduğundan 2'li 1.95'e çoğu gün ulaşmaz: ⭐ maçları 3'lüyle dene
                print(f"\n  2'li (en az {en_az_oran:.2f}) oran yetmediği için kurulamadı; ⭐ maçlarla 3'lü deneniyor.")
                n, en_az_oran = 3, en_az_oranlar.get(3, kurallar.EN_AZ_KUPON_ORANI)
                secim = kurallar.kupon_kur(kupon_adaylari, n, en_az_oran, zorunlular.get(2))
            if not secim:
                print(f"\n  {n}'li (en az {en_az_oran:.2f}): kurulamadı, yeterli aday yok ya da oran yetmiyor.")
                continue
            oran = olas = deger_carpim = 1.0
            for _, b in secim:
                oran *= b["iddaa"]
                olas *= b["olasilik"]
                deger_carpim *= 1 + b["bd"]
            print(f"\n  {n}'li (en az {en_az_oran:.2f}) → oran {oran:.2f}, tutma ihtimali %{olas * 100:.{1 if olas < 0.1 else 0}f}, "
                  f"değer %{(deger_carpim - 1) * 100:+.1f}, ilk maç saat {min(e['T'] for e, _ in secim)}")
            for e, b in sorted(secim, key=lambda x: x[0]["T"]):
                print(f"     {e['T']}  {(e['HN'] + ' - ' + e['AN'])[:34]:<34} {b['bahis']:<8} {b['iddaa']:>5.2f}  "
                      f"%{b['olasilik'] * 100:.0f}  {b['bd'] * 100:+.1f}%  MBS {e.get('EMBS', '?')}"
                      f"{'  ⭐ olmalı' if id(e) in gecen_idler else ''}{'  *' if b['bd'] < kurallar.esik_sec(esik, b['bahis']) else ''}")
        if sonra is not None:
            _kombine_yaz(gecenler, sonra, olcum, simdi, en_az, esik, grup)
    print("\nYön: ⚪ ilk ölçüm (karşılaştırma yok), ✅ lehine, 🟡 sabit, ❌ ters.")
    print("Ok yönü için sabah bir kez, maçlardan 1-2 saat önce bir kez daha çalıştırın.")
    print(f"Bu çalışma {api.istek_sayisi} API isteği harcadı ({type(api).__name__}).")
    k = api.kota() if hasattr(api, "kota") else None
    if k:
        print(f"KOTA: {k[0]}/{k[1]} kullanıldı, {k[1] - k[0]} kaldı.")
    return 0


def _kaydet(bulunan: list, kasa: float | None) -> None:
    """Bulunan bahisleri sonradan sonuçlarıyla değerlendirmek için CSV'ye ekler."""
    VERI.mkdir(exist_ok=True)
    dosya = VERI / "deger_kayit.csv"
    yeni = not dosya.exists()
    with dosya.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if yeni:
            w.writerow(["kayit_zamani", "tarih", "saat", "mac", "bahis", "iddaa_oran", "adil_oran",
                        "olasilik", "beklenen_deger", "onerilen_tutar", "sonuc"])
        for e, b in bulunan:
            w.writerow([datetime.now(TR).strftime("%Y-%m-%d %H:%M"), e["D"], e["T"], f"{e['HN']} - {e['AN']}",
                        b["bahis"], b["iddaa"], round(b["adil"], 3), round(b["olasilik"], 4), round(b["bd"], 4),
                        round(kasa * deger.kelly_payi(b["iddaa"], b["olasilik"]), 2) if kasa else "", ""])
    print(f"Kayıt: {dosya.relative_to(VERI.parent)} (sonuç sütununu maçtan sonra doldurun)")


if __name__ == "__main__":
    sys.exit(calistir())
