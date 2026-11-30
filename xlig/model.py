"""xG tabanlı takım gücü modeli.

Model skora değil gol pozisyonlarına (xG) bakar ve her maçtan sonra
takımların hücum/savunma notunu günceller.

Gol beklentisi (log ölçekte):
    log(λ_ev)  = μ + ev_avantajı + hücum[ev]  - savunma[dep]
    log(λ_dep) = μ               + hücum[dep] - savunma[ev]

Her maçtan sonra, gerçekleşen xG ile modelin beklentisi arasındaki fark
(log oranı) kadar notlar küçük bir öğrenme katsayısıyla düzeltilir.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Match:
    week: int
    home: str
    away: str
    home_goals: int
    away_goals: int
    home_xg: float
    away_xg: float
    date: str = ""


def load_matches(path: str) -> list[Match]:
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    matches = [
        Match(
            week=int(r.get("hafta") or 0),
            date=(r.get("tarih") or "").strip(),
            home=r["ev"].strip(),
            away=r["deplasman"].strip(),
            home_goals=int(r["ev_gol"]),
            away_goals=int(r["dep_gol"]),
            home_xg=float(r["ev_xg"]),
            away_xg=float(r["dep_xg"]),
        )
        for r in rows
    ]
    return sorted(matches, key=lambda m: (m.week, m.date))


@dataclass
class RatingModel:
    learning_rate: float = 0.10   # her maçta notun ne kadar değişeceği
    goal_weight: float = 0.0      # 0 = sadece xG, 1 = sadece gerçek gol
    mu: float = math.log(1.30)    # lig ortalaması (deplasman gol beklentisi)
    home_adv: float = math.log(1.15)
    attack: dict[str, float] = field(default_factory=dict)
    defense: dict[str, float] = field(default_factory=dict)
    games: dict[str, int] = field(default_factory=dict)

    def _team(self, t: str) -> None:
        self.attack.setdefault(t, 0.0)
        self.defense.setdefault(t, 0.0)
        self.games.setdefault(t, 0)

    def expected_goals(self, home: str, away: str, neutral: bool = False) -> tuple[float, float]:
        self._team(home)
        self._team(away)
        h = 0.0 if neutral else self.home_adv
        lam_h = math.exp(self.mu + h + self.attack[home] - self.defense[away])
        lam_a = math.exp(self.mu + self.attack[away] - self.defense[home])
        return lam_h, lam_a

    def update(self, m: Match) -> None:
        lam_h, lam_a = self.expected_goals(m.home, m.away)
        w = self.goal_weight
        obs_h = (1 - w) * m.home_xg + w * m.home_goals
        obs_a = (1 - w) * m.away_xg + w * m.away_goals
        eps = 0.1  # 0 xG'de log patlamasın
        err_h = math.log((obs_h + eps) / (lam_h + eps))
        err_a = math.log((obs_a + eps) / (lam_a + eps))
        lr = self.learning_rate

        self.attack[m.home] += lr * err_h
        self.defense[m.away] -= lr * err_h
        self.attack[m.away] += lr * err_a
        self.defense[m.home] -= lr * err_a

        # Lig seviyesi parametreler daha yavaş öğrenir
        self.mu += lr * 0.05 * (err_h + err_a) / 2
        self.home_adv += lr * 0.05 * (err_h - err_a) / 2

        # Notları ortalama 0'da tut (seviye μ'de kalsın)
        for d in (self.attack, self.defense):
            mean = sum(d.values()) / len(d)
            for k in d:
                d[k] -= mean

        self.games[m.home] += 1
        self.games[m.away] += 1

    def fit(self, matches: list[Match], before_week: int | None = None) -> "RatingModel":
        for m in matches:
            if before_week is not None and m.week >= before_week:
                continue
            self.update(m)
        return self

    def table(self) -> list[tuple[str, float, float]]:
        """(takım, hücum çarpanı, savunma çarpanı) — 1.00 = lig ortalaması.
        Savunmada küçük değer iyidir (rakibin xG'sini o oranda düşürür)."""
        rows = [(t, math.exp(self.attack[t]), math.exp(-self.defense[t])) for t in self.attack]
        return sorted(rows, key=lambda r: r[1] / r[2], reverse=True)


@dataclass
class SimResult:
    home: str
    away: str
    xg_home: float
    xg_away: float
    n: int
    p_home: float
    p_draw: float
    p_away: float
    over25: float
    btts: float
    top_scores: list[tuple[str, float]]
    mean_home: float
    mean_away: float
    htft: dict[str, float] = field(default_factory=dict)  # İY/MS, ör. "2/1"


def simulate(home: str, away: str, lam_h: float, lam_a: float,
             n: int = 100_000, seed: int | None = None,
             first_half_share: float = 0.45) -> SimResult:
    """Goller iki devre için ayrı çekilir (ilk yarı ~%45) — İY/MS için."""
    rng = np.random.default_rng(seed)
    f = first_half_share
    h1, a1 = rng.poisson(lam_h * f, n), rng.poisson(lam_a * f, n)
    gh = h1 + rng.poisson(lam_h * (1 - f), n)
    ga = a1 + rng.poisson(lam_a * (1 - f), n)

    def res(x, y):
        return np.where(x > y, 1, np.where(x == y, 0, 2))  # 1 / X(0) / 2

    ht, ft = res(h1, a1), res(gh, ga)
    lab = {1: "1", 0: "X", 2: "2"}
    htft = {f"{lab[i]}/{lab[j]}": float(np.mean((ht == i) & (ft == j)))
            for i in (1, 0, 2) for j in (1, 0, 2)}

    scores, counts = np.unique(gh * 100 + ga, return_counts=True)
    order = np.argsort(-counts)[:6]
    top = [(f"{s // 100}-{s % 100}", c / n) for s, c in zip(scores[order], counts[order])]

    return SimResult(
        home=home, away=away, xg_home=lam_h, xg_away=lam_a, n=n,
        p_home=float(np.mean(gh > ga)),
        p_draw=float(np.mean(gh == ga)),
        p_away=float(np.mean(gh < ga)),
        over25=float(np.mean(gh + ga > 2)),
        btts=float(np.mean((gh > 0) & (ga > 0))),
        top_scores=top,
        mean_home=float(gh.mean()),
        mean_away=float(ga.mean()),
        htft=htft,
    )
