"""iddaa oranlarını keskin sitelerin (Pinnacle, Singbet, SBOBET) adil oranlarıyla karşılaştırır.

Mantık: Keskin sitelerin payı çıkarılmış olasılıkları, sonucun gerçek olasılığına en yakın
tahmindir. iddaa oranı × bu olasılık > 1 ise bahsin beklenen değeri pozitiftir. Sadece bu
bahisler listelenir; tek tek (kupon yapmadan) ve küçük, sabit oranlı paralarla oynanmalıdır.
"""
from __future__ import annotations

import math
from statistics import mean

from . import iddaa

# --- Poisson yardımcıları (yalnız tam .5 çizgisi yoksa kullanılır) -----------------

def _cdf(l: float, k: int) -> float:
    return sum(math.exp(-l) * l**i / math.factorial(i) for i in range(k + 1))


def _ust_olasiligi(l: float, cizgi: float) -> float:
    """Asya çizgisinde (çeyrek/tam/yarım) iadesiz 'Üst' olasılığı."""
    kesir = round(cizgi % 1, 2)
    if kesir == 0.5:
        return 1 - _cdf(l, int(cizgi))
    if kesir == 0:
        n = int(cizgi)
        esit = math.exp(-l) * l**n / math.factorial(n)
        return (1 - _cdf(l, n)) / (1 - esit)
    return (_ust_olasiligi(l, cizgi - 0.25) + _ust_olasiligi(l, cizgi + 0.25)) / 2


def _lambda(cizgi: float, p_ust: float) -> float:
    a, b = 0.2, 8.0
    for _ in range(60):
        m = (a + b) / 2
        a, b = (m, b) if _ust_olasiligi(m, cizgi) < p_ust else (a, m)
    return (a + b) / 2


def _payi_cikar(oranlar: dict[str, float]) -> dict[str, float]:
    ters = {k: 1 / v for k, v in oranlar.items()}
    t = sum(ters.values())
    return {k: v / t for k, v in ters.items()}


# --- Bir bahisçinin oranlarından adil olasılıklar -----------------------------------

def site_olasiliklari(kayit: dict) -> dict[str, float]:
    """oranlari_cikar çıktısından iddaa pazarlarına karşılık gelen adil olasılıklar.

    Anahtarlar: 'MS 1','MS X','MS 2','ÇŞ 1-X','ÇŞ 1-2','ÇŞ X-2','İY 1','İY X','İY 2',
    '2.5 Alt','2.5 Üst' (1.5 ve 3.5 için de).
    """
    sonuc: dict[str, float] = {}
    for pazar, k in kayit.items():
        o = k["oranlar"]
        if pazar.tur in ("MS", "İY") and {"1", "X", "2"} <= set(o):
            p = _payi_cikar({s: o[s] for s in ("1", "X", "2")})
            for s in ("1", "X", "2"):
                sonuc[f"{pazar.tur} {s}"] = p[s]
            if pazar.tur == "MS":
                sonuc["ÇŞ 1-X"], sonuc["ÇŞ 1-2"], sonuc["ÇŞ X-2"] = p["1"] + p["X"], p["1"] + p["2"], p["X"] + p["2"]

    # Alt/Üst: önce tam .5 çizgisi, yoksa ana çizgiden Poisson ile türet
    au = {p.cizgi: k["oranlar"] for p, k in kayit.items()
          if p.tur == "A/Ü" and "Over" in k["oranlar"] and "Under" in k["oranlar"]}
    if au:
        ana = min(au, key=lambda c: abs(au[c]["Over"] - au[c]["Under"]))
        l = _lambda(ana, _payi_cikar(au[ana])["Over"])
        for c in iddaa.ALT_UST:
            p_ust = _payi_cikar(au[c])["Over"] if c in au else 1 - _cdf(l, int(c))
            sonuc[f"{c:g} Üst"], sonuc[f"{c:g} Alt"] = p_ust, 1 - p_ust
    return sonuc


def iddaa_oranlari(e: dict) -> dict[str, float]:
    sonuc = {}
    for ad, n in (("1", 1), ("X", 2), ("2", 3)):
        if (o := iddaa.pazar(e, iddaa.MS).get(n)):
            sonuc[f"MS {ad}"] = o
        if (o := iddaa.pazar(e, iddaa.IY).get(n)):
            sonuc[f"İY {ad}"] = o
    for ad, n in (("1-X", 1), ("1-2", 2), ("X-2", 3)):
        if (o := iddaa.pazar(e, iddaa.CIFTE_SANS).get(n)):
            sonuc[f"ÇŞ {ad}"] = o
    for c, mtid in iddaa.ALT_UST.items():
        p = iddaa.pazar(e, mtid)
        if p.get(1):
            sonuc[f"{c:g} Alt"] = p[1]
        if p.get(2):
            sonuc[f"{c:g} Üst"] = p[2]
    return sonuc


def degerli_bahisler(e: dict, site_kayitlari: dict[str, dict], en_az_site: int = 2,
                     esik: float = 0.0) -> list[dict]:
    """Bir iddaa maçı için beklenen değeri eşiğin üstündeki bahisleri döndürür."""
    olas = {bm: site_olasiliklari(k) for bm, k in site_kayitlari.items()}
    sonuc = []
    for bahis, oran in iddaa_oranlari(e).items():
        ps = [o[bahis] for o in olas.values() if bahis in o]
        if len(ps) < en_az_site:
            continue
        p = mean(ps)
        bd = oran * p - 1
        if bd > esik:
            sonuc.append({"bahis": bahis, "iddaa": oran, "adil": 1 / p, "olasilik": p,
                          "bd": bd, "siteler": len(ps), "yayilim": max(ps) - min(ps)})
    return sonuc


def kelly_payi(oran: float, p: float, kesir: float = 0.25, tavan: float = 0.02) -> float:
    """Kasanın yüzde kaçı yatırılmalı: çeyrek Kelly, en fazla %2."""
    f = (oran * p - 1) / (oran - 1)
    return max(0.0, min(f * kesir, tavan))
