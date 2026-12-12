"""Beş kurallı bahis süzgeci. Varsayılan iddaa 2.5 Üst, 2.5 Alt ve Maç Sonucu (MS 1 / MS 2);
--tum-gol ile 1.5 / 2.5 / 3.5 Alt/Üst.

Maç Sonucu: kural 2 = Pinnacle'a göre favorinin kazanma ihtimali en az %60 (beraberlik oynanmaz).

2.5 Üst ana çizgi ≥ 3 ister, 2.5 Alt ana çizgi ≤ 2 ister (kural 2, simetrik). Her bahsin
değer eşiği kendi günlük ortalamasından hesaplanır ve ayrı kilitlenir (Üst eşiği Alt'tan etkilenmez).

1. Ana çizgi: keskin sitelerde Üst ve Alt oranının birbirine en yakın olduğu gol çizgisi.
2. Uzaklık: iddaa çizgisi ana çizgiden en az 0,5 uzak olmalı; ana çizgi büyükse Üst,
   küçükse Alt oynanır.
3. Yön: bahsin adil olasılığı ilk ölçümden bu yana düşmemiş olmalı (oklar ters değil).
4. Değer: iddaa oranı × adil olasılık − 1, günün iddaa ortalamasından en az 3 puan
   iyi olmalı (otomatik eşik; ör. ortalama −%17 ise eşik −%14). İddaa'da oynayan biri için
   "iddaa'nın o günkü olağan fiyatından belirgin şekilde ucuz" demektir.
5. Kupon: MBS kısıtı yok; en az pahalı tekli, 2'li ve 3'lü kupon önerilir.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from statistics import mean, median

from . import deger

EN_AZ_UZAKLIK = 0.5
DEGER_ESIGI = -0.20       # otomatik eşik hesaplanamazsa kullanılır
OTO_FARK = 0.03           # otomatik eşik: günün ortalamasından bu kadar iyi
HAREKET_ESIGI = 0.01      # olasılıkta 1 puanlık değişim "hareket" sayılır
EN_AZ_ARA = timedelta(minutes=20)
IDDAA_CIZGILERI = (1.5, 2.5, 3.5)
# Taranan bahisler. Varsayılan 2.5 Üst + 2.5 Alt; None = tüm gol bahisleri (1.5/2.5/3.5 Alt ve Üst).
SECILI: tuple[str, ...] | None = ("2.5 Üst", "2.5 Alt", "MS")
MS_EN_AZ = 0.60           # Maç Sonucu kural 2: favorinin en düşük kazanma ihtimali
# 💎 GÜÇLÜ ⭐ (12 Aralık; ⭐ kurallarını DEĞİŞTİRMEZ, yalnız üstüne ek işaret):
GUCLU_DEGER_FARKI = 0.02  # değer, günün eşiğinden en az 2 puan iyi
GUCLU_YON = 0.02          # Pinnacle olasılığı ilk ölçümden en az +2 puan artmış
GUCLU_MBS = 1             # tek oynanabilir
# Erken bakış (gece maçları, kadrolar yok): yön kuralı sıkı. İlk ölçüm şart ve olasılık
# ilk ölçüme göre ERKEN_DUSUS'ten fazla düşmemiş olmalı (normalde 1 puan, burada yarım puan).
ERKEN = False
ERKEN_DUSUS = 0.005


def grup_adi(bahis: str | None) -> str | None:
    """Bahsin rapor/eşik grubu: 'MS 1' ve 'MS 2' → 'MS', diğerleri kendisi."""
    return "MS" if bahis and bahis.startswith("MS ") else bahis


def esik_dosya_adi(bahis: str | None) -> str:
    """Günlük eşik kilidinin dosya adı. 2.5 Üst eski dosyayı korur."""
    if bahis in (None, "2.5 Üst"):
        return "kurallar_son_esik.json"
    return "kurallar_son_esik_" + bahis.replace(" ", "_").replace(".", "").replace("Ü", "U").lower() + ".json"


def esik_sec(esik, bahis: str) -> float:
    """esik tek sayı ya da {bahis: eşik} sözlüğü olabilir."""
    if isinstance(esik, dict):
        return esik.get(grup_adi(bahis), DEGER_ESIGI)
    return esik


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
    return [b for b in sonuc if SECILI is None or b in SECILI]


def _hareket(ilk: dict | None, bahis: str, p: float, simdi: datetime):
    """Kural 3: ilk ölçüme göre olasılığın yönü. (işaret, açıklama, geçti_mi)"""
    if not ilk or bahis not in ilk.get("p", {}):
        return "⚪", "ilk ölçüm", not ERKEN
    if simdi - datetime.fromisoformat(ilk["zaman"]) < EN_AZ_ARA:
        return "⚪", "çok yeni", not ERKEN
    fark = p - ilk["p"][bahis]
    metin = f"%{ilk['p'][bahis] * 100:.0f}→%{p * 100:.0f}"
    if ERKEN and fark < -ERKEN_DUSUS:
        return "❌", metin, False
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


def gol_degerleri(e: dict, site_kayitlari: dict, yalniz: str | None = None) -> list[float]:
    """Bir maçtaki taranan iddaa gol bahislerinin değerleri (otomatik eşik için).
    yalniz verilirse yalnız o bahsin değeri döner."""
    olas = [deger.site_olasiliklari(k) for k in site_kayitlari.values()]
    if not olas:
        return []
    sonuc = []
    if yalniz == "MS":
        # Maç Sonucu: favori tarafın değeri (oynanacak taraf o olduğu için)
        idd = deger.iddaa_oranlari(e)
        p1 = [o["MS 1"] for o in olas if "MS 1" in o]
        p2 = [o["MS 2"] for o in olas if "MS 2" in o]
        if p1 and p2:
            fav, p = ("MS 1", mean(p1)) if mean(p1) >= mean(p2) else ("MS 2", mean(p2))
            if fav in idd:
                sonuc.append(idd[fav] * p - 1)
        return sonuc
    for bahis, oran in deger.iddaa_oranlari(e).items():
        if yalniz is not None and bahis != yalniz:
            continue
        if bahis.endswith(("Alt", "Üst")) and (SECILI is None or bahis in SECILI):
            ps = [o[bahis] for o in olas if bahis in o]
            if ps:
                sonuc.append(oran * mean(ps) - 1)
    return sonuc


YEDEK_ESIK = -0.15        # hiç kayıtlı eşik yokken ve az maç varken kullanılır


def otomatik_esik(degerler: list[float], dosya=None, gun: str | None = None) -> tuple[float, float | None]:
    """Günün iddaa ortalamasından OTO_FARK kadar iyi eşik. Dönüş: (eşik, ortalama).

    gun verilirse eşik o gün için kilitlenir: günün ilk hesabı kaydedilir, sonraki taramalar
    aynı eşiği kullanır (başlayan maçlar düştükçe eşik kaymasın).

    Bültende az maç kaldığında (gece) ortalama güvenilmez; o zaman son 7 günde
    hesaplanan son eşik, o da yoksa YEDEK_ESIK kullanılır.
    """
    if gun and dosya is not None:
        try:
            kayit = json.loads(dosya.read_text(encoding="utf-8"))
            if kayit.get("gun") == gun:
                return kayit["esik"], kayit["ortalama"]
        except (OSError, ValueError, KeyError):
            pass
    if len(degerler) >= 20:
        ort = mean(degerler)
        esik = ort + OTO_FARK
        kilitli_baska = False
        if gun is None and dosya is not None:
            # Pencere'siz taramalar (ör. --gun yarin) bugünün kilitli eşiğinin üzerine YAZMASIN (12 Ara hatası)
            try:
                k = json.loads(dosya.read_text(encoding="utf-8")).get("gun")
                kilitli_baska = bool(k) and k >= datetime.now(timezone.utc).date().isoformat()
            except (OSError, ValueError):
                pass
        if dosya is not None and not ERKEN and not kilitli_baska:   # erken bakış eşik kilitlemez
            try:
                dosya.parent.mkdir(exist_ok=True)
                dosya.write_text(json.dumps({"esik": esik, "ortalama": ort, "gun": gun,
                                             "zaman": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
            except OSError:
                pass
        return esik, ort
    if dosya is not None:
        try:
            kayit = json.loads(dosya.read_text(encoding="utf-8"))
            if datetime.now(timezone.utc) - datetime.fromisoformat(kayit["zaman"]) < timedelta(days=7):
                return kayit["esik"], kayit["ortalama"]
        except (OSError, ValueError, KeyError):
            pass
    return YEDEK_ESIK, None


def mac_degerlendir(e: dict, site_kayitlari: dict, ilk: dict | None, simdi: datetime, en_az_site: int,
                    esik: float | dict = DEGER_ESIGI, grup: str | None = None):
    """Bir iddaa maçını beş kurala göre değerlendirir.

    Dönüş: (durum, ayrıntı). durum: 'veri yok' | 'kural2' | 'kural3' | 'kural4' | 'geçti'
    """
    anlar = [x for x in (ana_cizgi(k) for k in site_kayitlari.values()) if x]
    olas = [deger.site_olasiliklari(k) for k in site_kayitlari.values()]
    p_ort = {b: mean(o[b] for o in olas if b in o) for b in olas[0]} if olas else {}
    iddaa = deger.iddaa_oranlari(e)
    if grup == "MS":
        if not olas or "MS 1" not in p_ort or "MS 2" not in p_ort:
            return "veri yok", None
        ana = median(c for c, _ in anlar) if anlar else 0.0
        gol = mean(l for _, l in anlar) if anlar else 0.0
        fav = "MS 1" if p_ort["MS 1"] >= p_ort["MS 2"] else "MS 2"
        secenekler = [fav] if p_ort[fav] >= MS_EN_AZ else []
    else:
        if len(anlar) < en_az_site:
            return "veri yok", None
        ana = median(c for c, _ in anlar)
        gol = mean(l for _, l in anlar)
        secenekler = [b for b in adaylar(ana) if grup is None or b == grup]

    gecenler, en_iyi_durum = [], "kural2"
    for bahis in secenekler:
        if bahis not in iddaa or bahis not in p_ort:
            continue
        p, oran = p_ort[bahis], iddaa[bahis]
        isaret, metin, yon_ok = _hareket(ilk, bahis, p, simdi)
        bd = oran * p - 1
        b = {"bahis": bahis, "iddaa": oran, "adil": 1 / p, "olasilik": p, "bd": bd,
             "ana": ana, "gol": gol, "yon": isaret, "yon_metin": metin,
             "iddaa_ilk": (ilk or {}).get("iddaa", {}).get(bahis),
             "p_ilk": (ilk or {}).get("p", {}).get(bahis)}
        if not yon_ok:
            en_iyi_durum = "kural3" if en_iyi_durum == "kural2" else en_iyi_durum
            continue
        if bd < esik_sec(esik, bahis):
            en_iyi_durum = "kural4"
            continue
        gecenler.append(b)
    if gecenler:
        return "geçti", gecenler
    return en_iyi_durum, {"ana": ana, "gol": gol}


def guclu_mu(e: dict, b: dict, esik) -> bool:
    """💎: beş kuralı geçmiş bir ⭐ bahsin ek üç koşulu da sağlayıp sağlamadığı."""
    if b.get("p_ilk") is None:
        return False
    return (b["bd"] >= esik_sec(esik, b["bahis"]) + GUCLU_DEGER_FARKI
            and b["olasilik"] - b["p_ilk"] >= GUCLU_YON
            and int(e.get("EMBS") or 9) <= GUCLU_MBS)


KUPON_BOYUTLARI = (2, 3, 15)
EN_AZ_KUPON_ORANI = 2.0


def kupon_kur(adaylar: list, n: int, en_az_oran: float = EN_AZ_KUPON_ORANI, zorunlu: set | None = None):
    """Adaylardan (maç başına bir bahis) n maçlık, toplam oranı en az `en_az_oran` olan
    ve değeri (çarpım olarak) en iyi kuponu seçer. iddaa'nın MBS kuralına uyar.

    adaylar: [(etkinlik, bahis)] ; bahis sözlüğünde 'iddaa', 'olasilik', 'bd' bulunur.
    zorunlu: verilirse kupon bu etkinliklerden (id(e)) en az birini içermek zorundadır.
    Dönüş: seçilen [(etkinlik, bahis)] ya da None.
    """
    from itertools import combinations
    from math import comb, prod

    uygun = [(e, b) for e, b in adaylar if int(e.get("EMBS") or 1) <= n]
    if len(uygun) < n:
        return None

    def deger_(secim):
        return prod(1 + b["bd"] for _, b in secim)

    def oran_(secim):
        return prod(b["iddaa"] for _, b in secim)

    if comb(len(uygun), n) <= 300_000:
        en_iyi = None
        for secim in combinations(uygun, n):
            if zorunlu and not any(id(e) in zorunlu for e, _ in secim):
                continue
            if oran_(secim) >= en_az_oran and (en_iyi is None or deger_(secim) > deger_(en_iyi)):
                en_iyi = secim
        return list(en_iyi) if en_iyi else None

    # Çok fazla olasılık: değere göre en iyi n ile başla, oran yetmiyorsa takas et
    sirali = sorted(uygun, key=lambda x: -x[1]["bd"])
    secim, kalan = sirali[:n], sirali[n:]
    while oran_(secim) < en_az_oran:
        en_iyi = None
        for i, cikan in enumerate(secim):
            for j, giren in enumerate(kalan):
                if giren[1]["iddaa"] <= cikan[1]["iddaa"]:
                    continue
                yeni = secim[:i] + [giren] + secim[i + 1:]
                puan = (min(oran_(yeni), en_az_oran), deger_(yeni))
                if en_iyi is None or puan > en_iyi[0]:
                    en_iyi = (puan, i, j)
        if en_iyi is None:
            return None
        _, i, j = en_iyi
        secim[i], kalan[j] = kalan[j], secim[i]
    return secim
