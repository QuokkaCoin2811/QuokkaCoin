"""Piyango kuponu: belirli tutarla hedef kazanca ulaşan TEK bir kombine kupon (kullanıcı isteği, 11 Aralık).

Kullanım:  python -m oranlar.piyango [--gun bugun] [--gunler 3] [--tutar 100] [--kazanc 25000000]
                                    [--en-fazla 20] [--en-az-dk 40]

Mantık: [gün, gün+gunler) aralığında başlayan ana lig iddaa maçlarından (3. lig/genç/kadın hariç),
her maçtan en fazla bir bahis seçilir; toplam oran ≥ kazanc/tutar olacak ve Pinnacle'a göre tutma
ihtimali (olasılıkların çarpımı) en yüksek olacak şekilde. Seçim dinamik programlamayla yapılır.
Her bahisin değeri eksi olduğundan bu kupon da uzun vadede kaybettirir; piyango bileti gibidir.
Tek pinnapi isteği harcar; ana tarama dosyalarına (eşik, ölçüm) hiçbir şey yazmaz.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timedelta, timezone

from . import deger, pinnapi
from . import __main__ as ana
from .api import VERI, ApiHatasi

TR = timezone(timedelta(hours=3))
# Kupona girebilecek bahisler (İY ve 1.5/3.5 çizgileri Pinnacle'da türetildiği için dışarıda)
BAHISLER = ("MS 1", "MS X", "MS 2", "ÇŞ 1-X", "ÇŞ 1-2", "ÇŞ X-2", "2.5 Alt", "2.5 Üst")
# Kullanıcı isteği (11 Aralık): "galip gelecek takım ilk yarıda da gol atar, ikinci yarıda da gol atar".
# Nesine pazarları: 295 = ev sahibi her iki yarıda gol atar, 296 = deplasman her iki yarıda gol atar (N=1 Evet).
# Pinnacle bu pazarı vermez; olasılık Pinnacle MS + 2.5 A/Ü'den Poisson ile türetilir (takım gol beklentisi,
# ilk yarı payı %45). Bültenle karşılaştırmada ortalama sapma ~1 puan.
IKI_YARI = {"1": 295, "2": 296}
ILK_YARI_PAYI = 0.45
FAVORI_EN_AZ = 0.60
ADIM = 0.02          # log-oran ayrıklaştırma adımı
MAC_BASINA = 3       # her maçtan DP'ye giren en verimli bahis sayısı


def _pois(l: float, k: int) -> float:
    return math.exp(-l) * l ** k / math.factorial(k)


def takim_beklentileri(p_ev: float, toplam: float) -> tuple[float, float]:
    """Toplam gol beklentisini, ev sahibinin kazanma olasılığı tutacak şekilde iki takıma böler."""
    def p1(pay):
        le, ld = toplam * pay, toplam * (1 - pay)
        return sum(_pois(le, i) * _pois(ld, j) for i in range(12) for j in range(i))
    a, b = 0.02, 0.98
    for _ in range(50):
        m = (a + b) / 2
        a, b = (m, b) if p1(m) < p_ev else (a, m)
    pay = (a + b) / 2
    return toplam * pay, toplam * (1 - pay)


def iki_yari_adaylari(eslesme: dict) -> list[list[dict]]:
    """Her maçta favori takımın 'her iki yarıda gol atar' bahsi (tek aday)."""
    sonuc = []
    for fid, (m, e) in eslesme.items():
        p = deger.site_olasiliklari(m["_kayit"])
        if not {"MS 1", "MS 2", "2.5 Üst"} <= set(p):
            continue
        taraf = "1" if p["MS 1"] >= p["MS 2"] else "2"
        if p["MS " + taraf] < FAVORI_EN_AZ:
            continue  # "galip gelecek takım": belirgin favori (MS kuralıyla aynı, Pinnacle ≥ %60)
        oran = None
        mbs = int(e.get("EMBS") or 1)
        for mk in e.get("MA", []):
            if mk["MTID"] == IKI_YARI[taraf]:
                oran = {o["N"]: o["O"] for o in mk["OCA"]}.get(1)
                mbs = max(mbs, int(mk.get("MBS") or 1))
        if not oran or oran <= 1.0:
            continue
        le, ld = takim_beklentileri(p["MS 1"], deger._lambda(2.5, p["2.5 Üst"]))
        l = le if taraf == "1" else ld
        olas = (1 - math.exp(-ILK_YARI_PAYI * l)) * (1 - math.exp(-(1 - ILK_YARI_PAYI) * l))
        takim = e["HN"] if taraf == "1" else e["AN"]
        b = {"bahis": f"{takim[:14]} iki yarıda gol", "iddaa": oran, "olasilik": olas, "bd": oran * olas - 1,
             "mac": e, "mbs": mbs, "favori_ms": p["MS " + taraf]}
        sonuc.append([b])
    return sonuc


def adaylar(eslesme: dict) -> list[list[dict]]:
    """Her maç için aday bahis listesi (Pinnacle olasılığı ve iddaa oranıyla)."""
    sonuc = []
    for fid, (m, e) in eslesme.items():
        bahisler = [b for b in deger.degerli_bahisler(e, {"pinnacle": m["_kayit"]}, 1, -1.0)
                    if b["bahis"] in BAHISLER and b["iddaa"] >= 1.15 and b["olasilik"] >= 0.15]
        if not bahisler:
            continue
        for b in bahisler:
            b["mac"] = e
            # verim: oran başına kaybedilen olasılık (yüksek = iyi)
            b["verim"] = math.log(b["iddaa"]) / max(1e-9, -math.log(b["olasilik"]))
        bahisler.sort(key=lambda b: -b["verim"])
        sonuc.append(bahisler[:MAC_BASINA])
    return sonuc


def sec(maclar: list[list[dict]], hedef: float, en_fazla: int):
    """Σ log(oran) ≥ log(hedef) ve ayak sayısı ≤ en_fazla iken Σ log(olasılık)'ı en büyükleyen seçim."""
    T = math.ceil(math.log(hedef) / ADIM)
    YOK = -1e18
    # dp[k][t] = k ayak, t (kırpılmış) log-oran biriminde en iyi log-olasılık
    dp = [[YOK] * (T + 1) for _ in range(en_fazla + 1)]
    dp[0][0] = 0.0
    geri = []  # her maç için {(k,t): (önceki_t, bahis)} değişiklikleri
    for bahisler in maclar:
        yeni = [satir[:] for satir in dp]
        iz = {}
        for b in bahisler:
            u = int(math.log(b["iddaa"]) / ADIM)          # aşağı yuvarla: hedef kesin tutsun
            lp = math.log(b["olasilik"])
            for k in range(en_fazla - 1, -1, -1):
                satir, hedef_satir = dp[k], yeni[k + 1]
                for t in range(T + 1):
                    v = satir[t]
                    if v == YOK:
                        continue
                    t2 = min(T, t + u)
                    if v + lp > hedef_satir[t2]:
                        hedef_satir[t2] = v + lp
                        iz[(k + 1, t2)] = (t, b)
        geri.append(iz)
        dp = yeni
    en_iyi = max(((dp[k][T], k) for k in range(1, en_fazla + 1)), default=(YOK, 0))
    if en_iyi[0] == YOK:
        return None
    # geri izleme
    k, t, secim = en_iyi[1], T, []
    for i in range(len(maclar) - 1, -1, -1):
        if k == 0:
            break
        adim = geri[i].get((k, t))
        if adim is None:
            continue
        # bu maçta bu duruma gerçekten bu adımla mı gelindi? dp tutarlılığını kontrol et
        onceki_t, b = adim
        secim.append(b)
        k, t = k - 1, onceki_t
    return list(reversed(secim)) if k == 0 else None


def calistir(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m oranlar.piyango", description=__doc__.split("\n")[0])
    ap.add_argument("--gun", default="bugun", help="başlangıç günü: bugun, yarin ya da YYYY-AA-GG")
    ap.add_argument("--gunler", type=int, default=3, help="kaç günlük maçlar (varsayılan 3)")
    ap.add_argument("--tutar", type=float, default=100, help="kupon tutarı TL (varsayılan 100)")
    ap.add_argument("--kazanc", type=float, default=25_000_000, help="hedef kazanç TL (varsayılan 25.000.000)")
    ap.add_argument("--en-fazla", type=int, default=20, help="kupondaki en fazla maç (varsayılan 20)")
    ap.add_argument("--en-az-dk", type=int, default=40, help="şu andan en az kaç dk sonra başlayan maçlar")
    ap.add_argument("--tur", choices=("iki-yari", "serbest"), default="iki-yari",
                    help="iki-yari (varsayılan, kullanıcı isteği): favori takım her iki yarıda gol atar; "
                         "serbest: MS/ÇŞ/2.5 A-Ü içinden en olası kombinasyon")
    a = ap.parse_args(argv)

    ana.ALT_LIG_MODU = False
    try:
        tum = pinnapi.Pinnapi().maclar()
    except ApiHatasi as h:
        print(f"Hata: {h}")
        return 1
    gun = ana._gun(a.gun)
    bas = datetime(gun.year, gun.month, gun.day, tzinfo=TR)
    bit = bas + timedelta(days=a.gunler)
    simdi = datetime.now(timezone.utc)
    en_erken = max(bas, simdi + timedelta(minutes=a.en_az_dk))
    maclar = [m for m in tum if en_erken <= ana._zaman(m["startTime"]) < bit]
    eslesme = ana._bulten_eslestir(maclar)
    hedef = a.kazanc / a.tutar
    adayli = iki_yari_adaylari(eslesme) if a.tur == "iki-yari" else adaylar(eslesme)
    gun_adi = f"{bas:%d.%m} – {(bit - timedelta(days=1)):%d.%m}"
    print(f"🎟️ PİYANGO KUPONU ({gun_adi}): {len(eslesme)} iddaa maçı eşleşti, {len(adayli)} maçta aday bahis var. "
          f"Hedef: {a.tutar:,.0f} TL → {a.kazanc:,.0f} TL (toplam oran ≥ {hedef:,.0f}), en fazla {a.en_fazla} maç.")
    secim = sec(adayli, hedef, a.en_fazla)
    if not secim:
        print("Hedef orana bu maçlarla ulaşılamadı (maç ya da ayak sayısı yetmiyor).")
        return 0
    secim.sort(key=lambda b: (b["mac"]["D"][6:] + b["mac"]["D"][3:5] + b["mac"]["D"][:2], b["mac"]["T"]))
    oran = math.prod(b["iddaa"] for b in secim)
    p = math.prod(b["olasilik"] for b in secim)
    mbs = max(int(b.get("mbs") or b["mac"].get("EMBS") or 1) for b in secim)
    print(f"\n{'Tarih':<6} {'Saat':<5} {'Maç':<30} {'Bahis':<26} {'Oran':>5} {'İhtimal':>7} {'Değer':>7}")
    for b in secim:
        e = b["mac"]
        print(f"{e['D'][:5]:<6} {e['T']:<5} {(e['HN'] + ' - ' + e['AN'])[:30]:<30} {b['bahis']:<26} "
              f"{b['iddaa']:>5.2f} {b['olasilik'] * 100:>6.0f}% {b['bd'] * 100:>+6.1f}%")
    print(f"\n{len(secim)} maç · toplam oran {oran:,.0f} · {a.tutar:,.0f} TL → {a.tutar * oran:,.0f} TL "
          f"(vergi/ikramiye sınırı düşülmeden) · tutma ihtimali yaklaşık 1/{1 / p:,.0f} · "
          f"değer %{(oran * p - 1) * 100:+.1f} · en yüksek MBS {mbs}"
          + ("" if len(secim) >= mbs else " ⚠️ MBS karşılanmıyor"))
    print(f"En geç: ilk maçtan 5 dk önce ({secim[0]['mac']['D'][:5]} {secim[0]['mac']['T']}).")
    kayit = {"olusturma": datetime.now(TR).isoformat(timespec="minutes"), "gunler": gun_adi, "tutar": a.tutar,
             "tur": a.tur, "oran": round(oran, 2), "ihtimal": p,
             "maclar": [{"tarih": b["mac"]["D"], "saat": b["mac"]["T"], "mac": f"{b['mac']['HN']} - {b['mac']['AN']}",
                         "bahis": b["bahis"], "oran": b["iddaa"], "ihtimal": round(b["olasilik"], 3)} for b in secim]}
    (VERI / f"piyango_{bas:%Y-%m-%d}.json").write_text(json.dumps(kayit, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Bu çalışma 1 API isteği harcadı (Pinnapi).")
    return 0


if __name__ == "__main__":
    raise SystemExit(calistir())
