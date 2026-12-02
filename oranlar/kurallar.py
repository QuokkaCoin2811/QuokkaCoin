"""Beş kurallı gol bahsi süzgeci (iddaa Alt/Üst 1.5 / 2.5 / 3.5).

1. Ana çizgi: keskin sitelerde Üst ve Alt oranının birbirine en yakın olduğu gol çizgisi.
2. Uzaklık: iddaa çizgisi ana çizgiden en az 0,5 uzak olmalı; ana çizgi büyükse Üst,
   küçükse Alt oynanır.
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


def mac_degerlendir(e: dict, site_kayitlari: dict, ilk: dict | None, simdi: datetime, en_az_site: int):
    """Bir iddaa maçını beş kurala göre değerlendirir.

    Dönüş: (durum, ayrıntı). durum: 'veri yok' | 'kural2' | 'kural3' | 'kural4' | 'geçti'
    """
    anlar = [x for x in (ana_cizgi(k) for k in site_kayitlari.values()) if x]
    if len(anlar) < en_az_site:
        return "veri yok", None
    ana = median(c for c, _ in anlar)
    gol = mean(l for _, l in anlar)

    olas = [deger.site_olasiliklari(k) for k in site_kayitlari.values()]
    p_ort = {b: mean(o[b] for o in olas if b in o) for b in olas[0]} if olas else {}
    iddaa = deger.iddaa_oranlari(e)

    gecenler, en_iyi_durum = [], "kural2"
    for bahis in adaylar(ana):
        if bahis not in iddaa or bahis not in p_ort:
            continue
        p, oran = p_ort[bahis], iddaa[bahis]
        isaret, metin, yon_ok = _hareket(ilk, bahis, p, simdi)
        bd = oran * p - 1
        b = {"bahis": bahis, "iddaa": oran, "adil": 1 / p, "olasilik": p, "bd": bd,
             "ana": ana, "gol": gol, "yon": isaret, "yon_metin": metin,
             "iddaa_ilk": (ilk or {}).get("iddaa", {}).get(bahis)}
        if not yon_ok:
            en_iyi_durum = "kural3" if en_iyi_durum == "kural2" else en_iyi_durum
            continue
        if bd < DEGER_ESIGI:
            en_iyi_durum = "kural4"
            continue
        gecenler.append(b)
    if gecenler:
        return "geçti", gecenler
    return en_iyi_durum, {"ana": ana, "gol": gol}
