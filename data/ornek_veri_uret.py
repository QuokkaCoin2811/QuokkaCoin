"""Örnek (SENTETİK) sezon verisi üretir: 18 takım, 12 hafta.

Skorlar ve xG değerleri gerçek değildir; sadece modeli denemek içindir.
Gerçek analiz için data/maclar.csv dosyasını gerçek maç verisiyle doldurun.
"""

import csv
import math
import os
import random

TEAMS = {
    # takım: (gerçek hücum gücü, gerçek savunma gücü)  — sadece demo
    "Galatasaray": (0.40, 0.20), "Fenerbahçe": (0.32, 0.18), "Beşiktaş": (0.18, 0.30),
    "Trabzonspor": (0.15, 0.08), "Başakşehir": (0.08, 0.05), "Samsunspor": (0.05, 0.10),
    "Göztepe": (0.00, 0.12), "Kasımpaşa": (0.02, -0.10), "Eyüpspor": (-0.08, 0.02),
    "Konyaspor": (-0.05, -0.05), "Antalyaspor": (-0.10, -0.08), "Alanyaspor": (-0.04, -0.02),
    "Rizespor": (-0.06, -0.12), "Kayserispor": (-0.15, -0.10), "Gaziantep FK": (-0.10, -0.06),
    "Kocaelispor": (-0.12, 0.00), "Gençlerbirliği": (-0.14, -0.08), "Karagümrük": (-0.16, -0.14),
}


def round_robin(teams):
    t = list(teams)
    rounds = []
    for _ in range(len(t) - 1):
        rounds.append([(t[i], t[-1 - i]) for i in range(len(t) // 2)])
        t = [t[0]] + [t[-1]] + t[1:-1]
    return rounds


def main(weeks: int = 12, seed: int = 7):
    rnd = random.Random(seed)
    names = list(TEAMS)
    rnd.shuffle(names)
    out = os.path.join(os.path.dirname(__file__), "maclar.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["hafta", "ev", "deplasman", "ev_gol", "dep_gol", "ev_xg", "dep_xg"])
        for wk, games in enumerate(round_robin(names)[:weeks], start=1):
            for i, (a, b) in enumerate(games):
                home, away = (a, b) if (wk + i) % 2 else (b, a)
                lh = math.exp(math.log(1.25) + 0.15 + TEAMS[home][0] - TEAMS[away][1])
                la = math.exp(math.log(1.25) + TEAMS[away][0] - TEAMS[home][1])
                xh = max(0.05, rnd.gammavariate(6, lh / 6))
                xa = max(0.05, rnd.gammavariate(6, la / 6))
                gh = poisson(rnd, xh)
                ga = poisson(rnd, xa)
                w.writerow([wk, home, away, gh, ga, f"{xh:.2f}", f"{xa:.2f}"])
    print("yazıldı:", out)


def poisson(rnd, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= L:
            return k
        k += 1


if __name__ == "__main__":
    main()
