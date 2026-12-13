"""Korner adayları: iddaa bültenindeki maçları football-data.co.uk sezon istatistikleriyle eşler.

Kullanım:  python3 -m oranlar.korner --gun bugun [--pencere HH:MM-HH:MM]

Oran/değer hesabı yoktur (iddaa korner oranı okunmuyor); yalnız istatistiksel eşleşme gösterilir.
Veri günde bir kez data/fd/ altına indirilir (data/ git dışında).
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import iddaa

SEZON = "2627"
LIGLER = {"E0": "İngiltere", "E1": "Championship", "SP1": "İspanya", "I1": "İtalya", "D1": "Almanya",
          "F1": "Fransa", "N1": "Hollanda", "B1": "Belçika", "P1": "Portekiz", "T1": "Türkiye", "SC0": "İskoçya"}
KLASOR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fd")

# Aday ölçütleri
BEKLENEN_MIN = 10.5   # iki takımın ortalamalarından beklenen toplam korner
KENDI_MIN = 6.5       # en az bir takımın maç başına kendi korneri
SUT_MIN = 16.0        # o takımın maç başına şutu
EN_AZ_MAC = 5
GK_GOL, GK_KORNER = 1, 5  # kullanıcının bahsi: takım ≥1 gol VE ≥5 korner
ESLESME_MIN = 12.0    # bir takımın kendi korneri + rakibinin yediği korner (lig ort. ~10)

# iddaa kısaltmaları → football-data adları (benzerlik yetmeyenler)
TAKMA = {"man. utd": "Man United", "man utd": "Man United", "man. city": "Man City", "marsilya": "Marseille",
         "b. munih": "Bayern Munich", "bayern munih": "Bayern Munich", "b. dortmund": "Dortmund",
         "inter": "Inter", "paris sg": "Paris SG", "psg": "Paris SG", "atl. madrid": "Ath Madrid",
         "atletico madrid": "Ath Madrid", "a. bilbao": "Ath Bilbao", "athletic bilbao": "Ath Bilbao",
         "r. sociedad": "Sociedad", "real sociedad": "Sociedad", "lizbon": "Lisbon", "sporting lizbon": "Sp Lisbon",
         "sporting cp": "Sp Lisbon", "fenerbahçe": "Fenerbahce", "beşiktaş": "Besiktas", "başakşehir": "Buyuksehyr",
         "leverkusen": "Leverkusen", "m. gladbach": "M'gladbach", "e. frankfurt": "Ein Frankfurt",
         "nottingham f.": "Nott'm Forest", "nottingham forest": "Nott'm Forest", "wolverhampton": "Wolves",
         "psv": "PSV Eindhoven", "az": "AZ Alkmaar", "u. s. gilloise": "St. Gilloise", "union sg": "St. Gilloise",
         "club brugge": "Club Brugge", "c. brugge": "Club Brugge"}


def _indir() -> None:
    os.makedirs(KLASOR, exist_ok=True)
    for lig in LIGLER:
        yol = os.path.join(KLASOR, f"{lig}.csv")
        if os.path.exists(yol) and time.time() - os.path.getmtime(yol) < 20 * 3600:
            continue
        url = f"https://football-data.co.uk/mmz4281/{SEZON}/{lig}.csv"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                veri = r.read()
            with open(yol, "wb") as f:
                f.write(veri)
        except Exception as e:  # eski dosya varsa onunla devam
            print(f"uyarı: {lig} indirilemedi ({e.__class__.__name__})")


def istatistik() -> dict[tuple[str, str], dict]:
    _indir()
    d: dict = defaultdict(lambda: defaultdict(float))
    for lig in LIGLER:
        yol = os.path.join(KLASOR, f"{lig}.csv")
        if not os.path.exists(yol):
            continue
        with open(yol, encoding="utf-8-sig", errors="ignore") as f:
            for r in csv.DictReader(f):
                try:
                    hc, ac, hs, as_, hg, ag = (float(r[k]) for k in ("HC", "AC", "HS", "AS", "FTHG", "FTAG"))
                except (KeyError, ValueError, TypeError):
                    continue
                for t, cf, ca, sf, gf, ga in ((r["HomeTeam"], hc, ac, hs, hg, ag), (r["AwayTeam"], ac, hc, as_, ag, hg)):
                    x = d[(lig, t)]
                    x["n"] += 1; x["cf"] += cf; x["ca"] += ca; x["sf"] += sf
                    x["gk_atar"] += gf >= GK_GOL and cf >= GK_KORNER   # kendisi gol + korner yaptı
                    x["gk_yer"] += ga >= GK_GOL and ca >= GK_KORNER    # rakibi ona karşı yaptı
    sonuc = {}
    for k, x in d.items():
        n = x["n"]
        if n >= EN_AZ_MAC:
            sonuc[k] = {"n": int(n), "cf": x["cf"] / n, "ca": x["ca"] / n, "sf": x["sf"] / n,
                        "gk_atar": x["gk_atar"] / n, "gk_yer": x["gk_yer"] / n}
    return sonuc


def _bul(isim: str, takimlar: list[tuple[str, str]]):
    """iddaa takım adı → (lig, fd adı), benzerlik puanıyla."""
    hedef = TAKMA.get(isim.strip().lower(), isim)
    en, puan = None, 0.0
    for k in takimlar:
        p = iddaa.benzerlik(hedef, k[1])
        if p > puan:
            en, puan = k, p
    return en, puan


def adaylar(gun: date, pencere: tuple[str, str] | None = None) -> list[dict]:
    st = istatistik()
    takimlar = list(st)
    out = []
    for e in iddaa.futbol(iddaa.bulten_cek(), gun):
        if iddaa.genc_ya_da_kadin(e["HN"], e["AN"]):
            continue
        if pencere and not (pencere[0] <= e["T"] <= pencere[1]):
            continue
        h, ph = _bul(e["HN"], takimlar)
        a, pa = _bul(e["AN"], takimlar)
        # iki takım aynı ligde olmalı ve ikisi de güvenle eşleşmeli
        if not h or not a or h == a or h[0] != a[0] or min(ph, pa) < 0.8:
            continue
        H, A = st[h], st[a]
        beklenen = (H["cf"] + A["ca"]) / 2 + (A["cf"] + H["ca"]) / 2
        guclu = max((H, h[1]), (A, a[1]), key=lambda t: t[0]["cf"])
        # eşleşme: korner kullanan takım + rakibine çok korner veren takım
        es = max((H["cf"] + A["ca"], h[1], a[1]), (A["cf"] + H["ca"], a[1], h[1]))
        # "takım 1+ gol ve 5+ korner": takımın kendi oranı ile rakibin yediği oranın ortalaması
        gk = {h[1]: (H["gk_atar"] + A["gk_yer"]) / 2, a[1]: (A["gk_atar"] + H["gk_yer"]) / 2}
        istat = beklenen >= BEKLENEN_MIN and guclu[0]["cf"] >= KENDI_MIN and guclu[0]["sf"] >= SUT_MIN
        if istat or es[0] >= ESLESME_MIN:
            out.append({"saat": e["T"], "mac": f"{e['HN']} – {e['AN']}", "lig": LIGLER[h[0]],
                        "beklenen": beklenen, "ev": H, "dep": A, "guclu": guclu[1],
                        "es": es[0], "es_metin": f"{es[1]} kullanır + {es[2]} verir",
                        "gk_takim": es[1], "gk_p": gk[es[1]],
                        "neden": "istatistik+eşleşme" if istat and es[0] >= ESLESME_MIN else ("istatistik" if istat else "eşleşme")})
    return sorted(out, key=lambda r: -r["es"])


def main() -> None:
    ap = argparse.ArgumentParser(description="Korner adayları (istatistik eşleşmesi, oran yok)")
    ap.add_argument("--gun", default="bugun", help="'bugun', 'yarin' ya da YYYY-AA-GG")
    ap.add_argument("--pencere", help="HH:MM-HH:MM")
    a = ap.parse_args()
    bugun = datetime.now(iddaa.TR).date()
    gun = {"bugun": bugun, "yarin": bugun + timedelta(days=1)}.get(a.gun) or date.fromisoformat(a.gun)
    pen = tuple(a.pencere.split("-")) if a.pencere else None
    rs = adaylar(gun, pen)
    print(f"🚩 KORNER ADAYLARI ({gun:%d.%m}) — ölçüt: beklenen toplam ≥{BEKLENEN_MIN}, "
          f"bir takım kendi korneri ≥{KENDI_MIN} ve şutu ≥{SUT_MIN:.0f}; YA DA eşleşme skoru "
          f"(kendi korner + rakibin yediği) ≥{ESLESME_MIN}. Oran/değer YOK, yalnız istatistik.")
    if not rs:
        print("Korner adayı yok.")
        return
    print(f"| Saat | Maç | Lig | Eşleşme | Beklenen korner | Ev (kendi/yediği/şut) | Dep (kendi/yediği/şut) | "
          f"{GK_GOL}+ gol & {GK_KORNER}+ korner (adil oran) | Neden |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in rs:
        H, A = r["ev"], r["dep"]
        print(f"| {r['saat']} | {r['mac']} | {r['lig']} | {r['es']:.1f} ({r['es_metin']}) | {r['beklenen']:.1f} | "
              f"{H['cf']:.1f}/{H['ca']:.1f}/{H['sf']:.0f} | {A['cf']:.1f}/{A['ca']:.1f}/{A['sf']:.0f} | "
              f"{r['gk_takim']} %{100 * r['gk_p']:.0f} ({(1 / r['gk_p']) if r['gk_p'] else 0:.2f}) | {r['neden']} |")
    print(f"Gol+korner: takımın bu sezon {GK_GOL}+ gol ve {GK_KORNER}+ korner yaptığı maç oranı ile rakibin buna izin "
          "verdiği oranın ortalaması. iddaa oranı adil orandan YÜKSEKSE fiyat makul; düşükse pahalı. Küçük örneklem.")


if __name__ == "__main__":
    main()
