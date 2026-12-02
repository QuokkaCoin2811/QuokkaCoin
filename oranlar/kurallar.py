"""Beş kurallı iddaa süzgeci: gol (Alt/Üst 1.5 / 2.5 / 3.5) ve maç sonucu (MS, çifte şans).

1. Ana çizgi: keskin sitelerde iki tarafın oranının birbirine en yakın olduğu çizgi.
   Gol için Alt/Üst çizgisi, maç sonucu için Asya handikabı.
2. Uzaklık: gol için iddaa çizgisi ana çizgiden en az 0,5 uzak olmalı; ana çizgi büyükse
   Üst, küçükse Alt oynanır. Maç sonucu için favori net olmalı: handikap en az 0,75 ise
   MS ve çifte şans, 0,25–0,5 ise yalnız çifte şans (beraberlik riski), 0 ise maç geçilir.
3. Yön: bahsin adil olasılığı ilk ölçümden bu yana düşmemiş olmalı (oklar ters değil).
4. Değer: iddaa oranı × adil olasılık − 1, en az −%12 olmalı.
5. Kupon: tekli ya da en fazla 2 maç.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from statistics import mean, median

from . import deger

EN_AZ_UZAKLIK = 0.5
DEGER_ESIGI = -0.12
HAREKET_ESIGI = 0.01      # olasılıkta 1 puanlık değişim "hareket" sayılır
EN_AZ_ARA = timedelta(minutes=20)
IDDAA_CIZGILERI = (1.5, 2.5, 3.5)


def ana_cizgi(kayit: dict) -> tuple[float, float] | None:
    """Bir sitenin ana gol çizgisi ve buna göre beklenen gol sayısı."""
    au = {p.cizgi: k["oranlar"] for p, k in kayit.items()
          if p.tur == "A/Ü" and "Over" in k["oranlar"] and "Under" in k["oranlar"]}
    if not au:
        return None
    c = min(au, key=lambda x: abs(au[x]["Over"] - au[x]["Under"]))
    p_ust = deger._payi_cikar(au[c])["Over"]
    return c, deger._lambda(c, p_ust)


def ah_ana_cizgi(kayit: dict) -> float | None:
    """Bir sitenin Asya handikabı ana çizgisi (ev sahibine göre; -1.5 = ev 1.5 gol favori)."""
    ah = {p.cizgi: k["oranlar"] for p, k in kayit.items()
          if p.tur == "AH" and "1" in k["oranlar"] and "2" in k["oranlar"]}
    if not ah:
        return None
    return min(ah, key=lambda x: abs(ah[x]["1"] - ah[x]["2"]))


def ms_adaylari(ah: float) -> list[str]:
    """Kural 2 (maç sonucu): favori net değilse aday yok."""
    if ah <= -0.75:
        return ["MS 1", "ÇŞ 1-X"]
    if ah <= -0.25:
        return ["ÇŞ 1-X"]
    if ah >= 0.75:
        return ["MS 2", "ÇŞ X-2"]
    if ah >= 0.25:
        return ["ÇŞ X-2"]
    return []


def adaylar(ana: float) -> list[str]:
    """Kural 2: ana çizgiden en az 0,5 uzak iddaa çizgileri ve oynanacak taraf."""
    sonuc = []
    for c in IDDAA_CIZGILERI:
        if ana - c >= EN_AZ_UZAKLIK:
            sonuc.append(f"{c:g} Üst")
        elif c - ana >= EN_AZ_UZAKLIK:
            sonuc.append(f"{c:g} Alt")
    return sonuc


def _hareket(ilk: dict | None, bahis: str, p: float, simdi: datetime):
    """Kural 3: ilk ölçüme göre olasılığın yönü. (işaret, açıklama, geçti_mi)"""
    if not ilk or bahis not in ilk.get("p", {}):
        return "⚪", "ilk ölçüm", True
    if simdi - datetime.fromisoformat(ilk["zaman"]) < EN_AZ_ARA:
        return "⚪", "çok yeni", True
    fark = p - ilk["p"][bahis]
    metin = f"%{ilk['p'][bahis] * 100:.0f}→%{p * 100:.0f}"
    if fark >= HAREKET_ESIGI:
        return "✅", metin, True
    if fark <= -HAREKET_ESIGI:
        return "❌", metin, False
    return "🟡", metin, True


class Olcumler:
    """Her maçın gün içindeki İLK olasılıklarını saklar (ok yönü için referans)."""

    def __init__(self, dosya):
        self.dosya = dosya
        try:
            self.veri = json.loads(dosya.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.veri = {}

    def ilk(self, fid: str) -> dict | None:
        return self.veri.get(fid)

    def ekle(self, fid: str, p: dict, iddaa_oranlari: dict, simdi: datetime) -> None:
        kayit = self.veri.setdefault(fid, {"zaman": simdi.isoformat(), "p": {}, "iddaa": {}})
        for k, v in p.items():
            kayit["p"].setdefault(k, round(v, 4))
        for k, v in iddaa_oranlari.items():
            kayit["iddaa"].setdefault(k, v)

    def kaydet(self, simdi: datetime) -> None:
        sinir = simdi - timedelta(days=3)
        self.veri = {k: v for k, v in self.veri.items() if datetime.fromisoformat(v["zaman"]) > sinir}
        self.dosya.parent.mkdir(exist_ok=True)
        self.dosya.write_text(json.dumps(self.veri, ensure_ascii=False, indent=1), encoding="utf-8")


def _suz(aday: list[str], p_ort: dict, iddaa: dict, ilk, simdi, ek: dict):
    """Adaylara kural 3 ve 4'ü uygular. Dönüş: (durum, geçen bahisler)."""
    gecenler, durum = [], "kural2"
    for bahis in aday:
        if bahis not in iddaa or bahis not in p_ort:
            continue
        p, oran = p_ort[bahis], iddaa[bahis]
        isaret, metin, yon_ok = _hareket(ilk, bahis, p, simdi)
        bd = oran * p - 1
        if not yon_ok:
            durum = "kural3" if durum == "kural2" else durum
            continue
        if bd < DEGER_ESIGI:
            durum = "kural4"
            continue
        gecenler.append({"bahis": bahis, "iddaa": oran, "adil": 1 / p, "olasilik": p, "bd": bd,
                         "yon": isaret, "yon_metin": metin,
                         "iddaa_ilk": (ilk or {}).get("iddaa", {}).get(bahis), **ek})
    return ("geçti" if gecenler else durum), gecenler


def mac_degerlendir(e: dict, site_kayitlari: dict, ilk: dict | None, simdi: datetime, en_az_site: int):
    """Bir iddaa maçını gol ve maç sonucu için beş kurala göre değerlendirir.

    Dönüş: {"Gol": (durum, geçenler), "MS": (durum, geçenler)}
    durum: 'veri yok' | 'kural2' | 'kural3' | 'kural4' | 'geçti'
    """
    olas = [deger.site_olasiliklari(k) for k in site_kayitlari.values()]
    anahtarlar = set().union(*olas) if olas else set()
    p_ort = {b: mean(o[b] for o in olas if b in o) for b in anahtarlar}
    iddaa = deger.iddaa_oranlari(e)
    sonuc = {}

    gol = [x for x in (ana_cizgi(k) for k in site_kayitlari.values()) if x]
    if len(gol) < en_az_site:
        sonuc["Gol"] = ("veri yok", [])
    else:
        ana = median(c for c, _ in gol)
        sonuc["Gol"] = _suz(adaylar(ana), p_ort, iddaa, ilk, simdi,
                            {"tur": "Gol", "ana": f"{ana:g}", "gol": mean(l for _, l in gol)})

    ah = [x for x in (ah_ana_cizgi(k) for k in site_kayitlari.values()) if x is not None]
    if len(ah) < en_az_site:
        sonuc["MS"] = ("veri yok", [])
    else:
        ana = median(ah)
        sonuc["MS"] = _suz(ms_adaylari(ana), p_ort, iddaa, ilk, simdi,
                           {"tur": "MS", "ana": f"AH {ana:+g}", "gol": None})
    return sonuc
