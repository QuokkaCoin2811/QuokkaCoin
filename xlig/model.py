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
    learning_rate: float = 0.12   # her maçta notun ne kadar değişeceği
    goal_weight: float = 0.4      # 0 = sadece xG, 1 = sadece gerçek gol (backtest: 0.4 en iyi)
    error: str = "ratio"          # "ratio" (yansız) veya "log" (eski)
    max_err: float = 1.0          # tek maçın etkisine üst sınır
    league_rate: float = 0.2      # lig ortalaması / ev avantajı öğrenme hızı (notlara göre oran)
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
        if self.error == "log":
            eps = 0.1  # 0 xG'de log patlamasın
            err_h = math.log((obs_h + eps) / (lam_h + eps))
            err_a = math.log((obs_a + eps) / (lam_a + eps))
        else:
            # Oransal hata: ortalaması ancak λ = E[xG] iken sıfırdır, yani yanlılık yok.
            # (log hatası çarpık xG dağılımında λ'yı sistematik olarak aşağı çeker.)
            err_h = min((obs_h - lam_h) / lam_h, self.max_err)
            err_a = min((obs_a - lam_a) / lam_a, self.max_err)
        lr = self.learning_rate

        self.attack[m.home] += lr * err_h
        self.defense[m.away] -= lr * err_h
        self.attack[m.away] += lr * err_a
        self.defense[m.home] -= lr * err_a

        # Lig seviyesi parametreler daha yavaş öğrenir
        self.mu += lr * self.league_rate * (err_h + err_a) / 2
        self.home_adv += lr * self.league_rate * (err_h - err_a) / 2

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
    ht_goal: float = 0.0     # ilk yarıda en az 1 gol (İY 0,5 üst)
    ht_over15: float = 0.0   # ilk yarıda en az 2 gol


def dc_tau(gh, ga, lam_h, lam_a, rho):
    """Dixon-Coles düzeltmesi: düşük skorlu sonuçları (0-0, 1-0, 0-1, 1-1) yeniden
    ağırlıklar. rho < 0 olunca 0-0 ve 1-1 (beraberlik) olasılığı artar."""
    gh, ga = np.asarray(gh), np.asarray(ga)
    t = np.ones(np.broadcast(gh, ga).shape)
    t = np.where((gh == 0) & (ga == 0), 1 - lam_h * lam_a * rho, t)
    t = np.where((gh == 0) & (ga == 1), 1 + lam_h * rho, t)
    t = np.where((gh == 1) & (ga == 0), 1 + lam_a * rho, t)
    t = np.where((gh == 1) & (ga == 1), 1 - rho, t)
    return np.clip(t, 0, None)


def score_matrix(lam_h: float, lam_a: float, rho: float = 0.0, max_goals: int = 10) -> np.ndarray:
    """M[i][j] = ev i, deplasman j gol atar olasılığı (Dixon-Coles düzeltmeli)."""
    k = np.arange(max_goals + 1)
    fact = np.array([math.factorial(int(x)) for x in k], dtype=float)
    ph = np.exp(-lam_h) * lam_h ** k / fact
    pa = np.exp(-lam_a) * lam_a ** k / fact
    M = np.outer(ph, pa) * dc_tau(k[:, None], k[None, :], lam_h, lam_a, rho)
    return M / M.sum()


def simulate(home: str, away: str, lam_h: float, lam_a: float,
             n: int = 100_000, seed: int | None = None,
             first_half_share: float = 0.43, rho: float = 0.0) -> SimResult:
    """Goller iki devre için ayrı çekilir (ilk yarı ~%45) — İY/MS için.
    rho != 0 ise her simülasyon maç sonu skoruna göre Dixon-Coles ağırlığı alır."""
    rng = np.random.default_rng(seed)
    f = first_half_share
    h1, a1 = rng.poisson(lam_h * f, n), rng.poisson(lam_a * f, n)
    gh = h1 + rng.poisson(lam_h * (1 - f), n)
    ga = a1 + rng.poisson(lam_a * (1 - f), n)

    w = dc_tau(gh, ga, lam_h, lam_a, rho) if rho else np.ones(n)
    w = w / w.sum()

    def P(mask):
        return float(np.sum(w[mask]))

    def res(x, y):
        return np.where(x > y, 1, np.where(x == y, 0, 2))  # 1 / X(0) / 2

    ht, ft = res(h1, a1), res(gh, ga)
    lab = {1: "1", 0: "X", 2: "2"}
    htft = {f"{lab[i]}/{lab[j]}": P((ht == i) & (ft == j))
            for i in (1, 0, 2) for j in (1, 0, 2)}

    codes = gh * 100 + ga
    scores, inv = np.unique(codes, return_inverse=True)
    probs = np.bincount(inv, weights=w)
    order = np.argsort(-probs)[:6]
    top = [(f"{s // 100}-{s % 100}", float(p)) for s, p in zip(scores[order], probs[order])]

    return SimResult(
        home=home, away=away, xg_home=lam_h, xg_away=lam_a, n=n,
        p_home=P(gh > ga),
        p_draw=P(gh == ga),
        p_away=P(gh < ga),
        over25=P(gh + ga > 2),
        btts=P((gh > 0) & (ga > 0)),
        top_scores=top,
        mean_home=float(np.sum(w * gh)),
        mean_away=float(np.sum(w * ga)),
        htft=htft,
        ht_goal=P(h1 + a1 > 0),
        ht_over15=P(h1 + a1 > 1),
    )
