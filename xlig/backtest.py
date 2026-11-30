"""Geriye dönük test (walk-forward).

Her maç, yalnızca o maçtan ÖNCEKİ maçlarla güncellenmiş notlarla tahmin edilir,
sonra model o maçla güncellenir. Böylece sonuç tahmine sızmaz.

    python -m xlig.backtest            # mevcut ayarlarla skor
    python -m xlig.backtest --ara      # parametre araması (eğitim/doğrulama ayrımıyla)
"""

from __future__ import annotations

import argparse
import glob
import itertools
import math

from .model import RatingModel, load_matches, score_matrix

MIN_GAMES = 4  # her iki takım da en az bu kadar maç oynamış olmalı


def outcome_probs(lam_h, lam_a, rho):
    M = score_matrix(lam_h, lam_a, rho)
    p1 = sum(M[i][j] for i in range(len(M)) for j in range(len(M)) if i > j)
    px = sum(M[i][i] for i in range(len(M)))
    return p1, px, 1 - p1 - px


def run(paths, params: dict, split: str | None = None):
    """split verilirse (YYYY-MM-DD) sonuçlar tarih < split ve >= split olarak ayrı döner."""
    rho = params.get("rho", 0.0)
    acc = {"egitim": [], "dogrulama": []}
    for p in paths:
        model = RatingModel(**{k: v for k, v in params.items() if k != "rho"})
        for m in load_matches(p):
            if min(model.games.get(m.home, 0), model.games.get(m.away, 0)) >= MIN_GAMES:
                probs = outcome_probs(*model.expected_goals(m.home, m.away), rho)
                res = 0 if m.home_goals > m.away_goals else 1 if m.home_goals == m.away_goals else 2
                key = "dogrulama" if split and m.date >= split else "egitim"
                acc[key].append((probs, res))
            model.update(m)
    return {k: metrics(v) for k, v in acc.items() if v}


def metrics(rows):
    n = len(rows)
    ll = -sum(math.log(max(p[r], 1e-9)) for p, r in rows) / n
    brier = sum(sum((p[k] - (k == r)) ** 2 for k in range(3)) for p, r in rows) / n
    hit = sum(max(range(3), key=lambda k: p[k]) == r for p, r in rows) / n
    draws_pred = sum(p[1] for p, _ in rows) / n
    draws_real = sum(r == 1 for _, r in rows) / n
    return {"n": n, "logloss": ll, "brier": brier, "isabet": hit,
            "X_tahmin": draws_pred, "X_gercek": draws_real}


def fmt(m):
    return (f"n={m['n']:>5}  logloss={m['logloss']:.4f}  brier={m['brier']:.4f}  "
            f"isabet=%{m['isabet']*100:.1f}  beraberlik tahmini %{m['X_tahmin']*100:.1f} / gerçek %{m['X_gercek']*100:.1f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--veri", default="data/ligler/*.csv")
    ap.add_argument("--ara", action="store_true")
    ap.add_argument("--ayrim", default="2026-10-15", help="Bu tarihten sonrası doğrulama")
    a = ap.parse_args()
    paths = sorted(glob.glob(a.veri))
    paths = [p for p in paths if not p.endswith("_prev.csv")]

    base = dict(learning_rate=0.10, goal_weight=0.0, league_rate=0.05, rho=0.0)
    print("Eski ayarlar:", base)
    for k, v in run(paths, base, a.ayrim).items():
        print(f"  {k:<10} {fmt(v)}")
    if not a.ara:
        return

    grid = {
        "learning_rate": [0.04, 0.06, 0.08, 0.10, 0.14],
        "goal_weight": [0.0, 0.2, 0.4],
        "league_rate": [0.05, 0.2, 0.5],
        "rho": [0.0, -0.05, -0.10, -0.15],
    }
    results = []
    for vals in itertools.product(*grid.values()):
        prm = dict(zip(grid, vals))
        r = run(paths, prm, a.ayrim)
        results.append((r["egitim"]["logloss"], prm, r))
    results.sort(key=lambda x: x[0])
    print("\nEğitim döneminde en iyi 5 ayar:")
    for ll, prm, r in results[:5]:
        print(" ", prm)
        for k, v in r.items():
            print(f"    {k:<10} {fmt(v)}")


if __name__ == "__main__":
    main()
