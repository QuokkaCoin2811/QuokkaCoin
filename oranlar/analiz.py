"""Oranları ayrıştırma, adil oran ve beklenen değer hesapları."""
from __future__ import annotations

from dataclasses import dataclass

# İncelenen pazarlar: (marketType, period)
PAZAR_TURLERI = {
    ("1x2", "fulltime"): "MS",
    ("spreads", "fulltime"): "AH",
    ("totals", "fulltime"): "A/Ü",
    ("1x2", "p1"): "İY",
    ("spreads", "p1"): "İY AH",
    ("totals", "p1"): "İY A/Ü",
    ("halftime-fulltime", "fulltime"): "İY/MS",
}


@dataclass(frozen=True)
class Pazar:
    tur: str          # ör. "AH"
    cizgi: float      # handikap / gol çizgisi (1x2 için 0)

    def etiket(self) -> str:
        if self.tur in ("MS", "İY", "İY/MS"):
            return self.tur
        if self.tur.endswith("AH"):
            return f"{self.tur} ev {self.cizgi:+g}"
        return f"{self.tur} {self.cizgi:g}"


def pazar_tablosu(pazarlar: list[dict]) -> tuple[dict, dict]:
    tanim = {m["marketId"]: m for m in pazarlar}
    sonuc_adi = {o["outcomeId"]: o["outcomeName"] for m in pazarlar for o in m["outcomes"]}
    return tanim, sonuc_adi


def oranlari_cikar(kayit: dict, bahisci: str, tanim: dict, sonuc_adi: dict):
    """Bir maç kaydından bahisçinin aktif oranlarını çıkarır.

    Dönüş: {Pazar: {"oranlar": {sonuç: oran}, "ana": bool}}
    """
    b = (kayit.get("bookmakerOdds") or {}).get(bahisci)
    if not b or b.get("suspended"):
        return {}
    cikti = {}
    for mid, pazar in (b.get("markets") or {}).items():
        m = tanim.get(int(mid))
        if not m or m.get("playerProp"):
            continue
        tur = PAZAR_TURLERI.get((m["marketType"], m["period"]))
        if not tur:
            continue
        oranlar, ana = {}, False
        for oid, sonuc in pazar.get("outcomes", {}).items():
            p = (sonuc.get("players") or {}).get("0")
            if not p or not p.get("active") or not p.get("price"):
                continue
            oranlar[sonuc_adi.get(int(oid), oid)] = float(p["price"])
            ana = ana or bool(p.get("mainLine"))
        if len(oranlar) < m["marketLength"]:
            continue
        cikti[Pazar(tur, float(m.get("handicap") or 0))] = {"oranlar": oranlar, "ana": ana}
    return cikti


def adil_olasiliklar(oranlar: dict[str, float]) -> dict[str, float]:
    """Site payını orantılı olarak çıkarıp adil olasılıkları verir."""
    ters = {k: 1 / v for k, v in oranlar.items()}
    toplam = sum(ters.values())
    return {k: v / toplam for k, v in ters.items()}


def site_payi(oranlar: dict[str, float]) -> float:
    return sum(1 / v for v in oranlar.values()) - 1


def beklenen_deger(oran: float, olasilik: float) -> float:
    """1 birimlik bahiste beklenen kâr (0.03 = %3)."""
    return oran * olasilik - 1


def sonuc_etiketi(pazar: Pazar, sonuc: str, ev: str, dep: str) -> str:
    if pazar.tur.endswith("AH"):
        if sonuc == "1":
            return f"{ev} {pazar.cizgi:+g}"
        if sonuc == "2":
            return f"{dep} {-pazar.cizgi:+g}"
    if pazar.tur.endswith("A/Ü"):
        return {"Over": "Üst", "Under": "Alt"}.get(sonuc, sonuc)
    return sonuc


def mac_analizi(mac: dict, kaynak: dict[str, dict], bahisciler: list[str], referans: str | None):
    """Bir maç için pazar bazında en iyi oranları ve beklenen değeri hesaplar.

    kaynak: {bahisçi: oranlari_cikar çıktısı}
    """
    satirlar = []
    tum_pazarlar = set()
    for bm in bahisciler:
        tum_pazarlar |= set(kaynak.get(bm, {}))
    ref = kaynak.get(referans, {}) if referans else {}
    for pazar in sorted(tum_pazarlar, key=lambda p: (list(PAZAR_TURLERI.values()).index(p.tur), p.cizgi)):
        kayitlar = {bm: kaynak[bm][pazar] for bm in bahisciler if pazar in kaynak.get(bm, {})}
        ana = any(k["ana"] for k in kayitlar.values()) or pazar.tur in ("MS", "İY", "İY/MS")
        adil = adil_olasiliklar(ref[pazar]["oranlar"]) if pazar in ref else None
        sira = {"1": 0, "X": 1, "2": 2, "Over": 0, "Under": 1}
        sonuclar = sorted({s for k in kayitlar.values() for s in k["oranlar"]}, key=lambda s: (sira.get(s, 9), s))
        for s in sonuclar:
            fiyatlar = {bm: k["oranlar"][s] for bm, k in kayitlar.items() if s in k["oranlar"]}
            en_iyi_bm = max(fiyatlar, key=fiyatlar.get)
            olas = adil.get(s) if adil else None
            satirlar.append(
                {
                    "pazar": pazar,
                    "ana": ana,
                    "sonuc": s,
                    "etiket": sonuc_etiketi(pazar, s, mac["ev"], mac["dep"]),
                    "fiyatlar": fiyatlar,
                    "en_iyi": (en_iyi_bm, fiyatlar[en_iyi_bm]),
                    "adil_oran": (1 / olas) if olas else None,
                    "bd": beklenen_deger(fiyatlar[en_iyi_bm], olas) if olas else None,
                    "ortak": len(fiyatlar) == len(bahisciler),
                }
            )
    return satirlar


def _ana_cizgi(kayitlar: dict, tur: str):
    """Bir bahisçinin bir pazar türündeki ana çizgisini döndürür: (Pazar, oranlar)."""
    adaylar = [(p, k) for p, k in kayitlar.items() if p.tur == tur and k["ana"]]
    if not adaylar:
        return None
    # Birden fazla "ana" işaretli çizgi varsa oranları en dengeli olanı seç
    p, k = min(adaylar, key=lambda x: abs(max(x[1]["oranlar"].values()) - min(x[1]["oranlar"].values())))
    return p, k["oranlar"]


def site_karari(kayitlar: dict, tur: str, ev: str, dep: str):
    """Bir sitenin bir pazardaki eğilimini döndürür: (karar metni, açıklama) ya da None."""
    if tur in ("MS", "İY"):
        p = next((p for p in kayitlar if p.tur == tur), None)
        if not p:
            return None
        o = kayitlar[p]["oranlar"]
        fav = min(o, key=o.get)
        ad = {"1": ev, "2": dep, "X": "Beraberlik"}.get(fav, fav)
        return ad, f"{fav} @ {o[fav]:g}"
    cizgi = _ana_cizgi(kayitlar, tur)
    if not cizgi:
        return None
    p, o = cizgi
    if tur.endswith("AH"):
        if p.cizgi < 0:
            fav = ev
        elif p.cizgi > 0:
            fav = dep
        else:
            fav = ev if o.get("1", 9) < o.get("2", 9) else dep
        return fav, f"ev {p.cizgi:+g} ({o.get('1', 0):g} / {o.get('2', 0):g})"
    if tur.endswith("A/Ü"):
        ust, alt = o.get("Over", 9), o.get("Under", 9)
        yon = "Dengeli" if ust == alt else ("Üst" if ust < alt else "Alt")
        return yon, f"{p.cizgi:g} gol: Ü {ust:g} / A {alt:g}"
    return None


def ortak_kararlar(mac: dict, kaynak: dict[str, dict], bahisciler: list[str]):
    """Tüm bahisçilerin aynı tarafı favori gördüğü pazarları listeler."""
    sonuc = []
    for tur in ("MS", "AH", "A/Ü", "İY"):
        kararlar = {bm: site_karari(kaynak.get(bm, {}), tur, mac["ev"], mac["dep"]) for bm in bahisciler}
        if any(k is None for k in kararlar.values()):
            continue
        metinler = {k[0] for k in kararlar.values()}
        sonuc.append({
            "tur": tur,
            "ortak": len(metinler) == 1 and "Dengeli" not in metinler,
            "karar": next(iter(metinler)) if len(metinler) == 1 else " / ".join(sorted(metinler)),
            "ayrinti": {bm: k[1] for bm, k in kararlar.items()},
        })
    return sonuc
