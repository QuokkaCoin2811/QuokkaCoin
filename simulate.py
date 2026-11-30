"""Maç simülasyonu.

Örnek:
    python simulate.py --ev Beşiktaş --dep Galatasaray --hafta 13 --kart kart.html
"""

import argparse
import html
import math

from xlig import RatingModel, load_matches, simulate


def fmt(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def pct(x: float) -> str:
    return f"%{x * 100:.0f}"


def ball_svg(fill: float) -> str:
    """fill: 0..1 arası doluluk (soldan sağa)."""
    w = 100 * max(0.0, min(1.0, fill))
    uid = f"c{abs(hash((fill, id(fill)))) % 10**8}"
    return f"""<svg viewBox="0 0 100 100" class="ball"><defs><clipPath id="{uid}"><rect width="{w:.1f}" height="100"/></clipPath></defs>
<g class="ghost"><circle cx="50" cy="50" r="46"/><polygon points="50,30 69,44 62,66 38,66 31,44" class="pent"/></g>
<g clip-path="url(#{uid})"><circle cx="50" cy="50" r="46" fill="#fff"/><polygon points="50,30 69,44 62,66 38,66 31,44" fill="#1b1340"/>
<path d="M50 30V4M69 44L94 36M62 66L77 88M38 66L23 88M31 44L6 36" stroke="#1b1340" stroke-width="6"/></g></svg>"""


def team_row(name: str, xg: float) -> str:
    balls = "".join(ball_svg(xg - i) for i in range(max(3, math.ceil(xg))))
    short = "".join(w[0] for w in name.split())[:3].upper() if " " in name else name[:3].upper()
    return f"""<div class="row"><div class="team"><span class="badge">{html.escape(short)}</span>{html.escape(name.upper())}</div>
<div class="line"><div class="balls">{balls}</div><div class="num">{fmt(xg)}</div></div></div>"""


def render_card(r, week: int | None) -> str:
    fav = r.home if r.xg_home >= r.xg_away else r.away
    scores = "".join(f"<li><b>{s}</b><span>{pct(p)}</span></li>" for s, p in r.top_scores[:4])
    week_txt = f"{week}. hafta öncesi · " if week else ""
    return f"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kaç Gol Bekliyor</title>
<link href="https://fonts.googleapis.com/css2?family=Anton&display=swap" rel="stylesheet">
<style>
:root{{--bg:#1b1340;--card:#251a5c;--line:#4b3c9a;--acc:#a78bfa;--txt:#fff;--mut:#c4b8f5}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(circle at 50% 30%,#3a2a86,var(--bg) 70%);color:var(--txt);
font-family:Inter,system-ui,sans-serif;min-height:100vh;display:flex;justify-content:center;padding:24px 16px}}
.wrap{{width:100%;max-width:560px}}
.top{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}}
.tag{{font-weight:800;letter-spacing:.04em;color:var(--mut);font-size:14px}}.tag b{{background:#7c5cff;color:#fff;padding:2px 6px;margin-right:6px}}
.steps{{display:flex;gap:4px;font-size:11px;font-weight:700;align-items:center}}.steps span{{border:1.5px solid var(--acc);border-radius:99px;padding:3px 8px}}
.steps span:last-child{{background:#7c5cff}}
h1{{font-family:Anton,Impact,'Arial Narrow',sans-serif;font-size:clamp(40px,11vw,62px);margin:10px 0 18px;letter-spacing:.01em}}
.row{{background:var(--card);border:1.5px solid var(--line);border-radius:14px;padding:16px 20px;margin-bottom:14px}}
.team{{display:flex;align-items:center;gap:12px;font-family:Anton,Impact,'Arial Narrow',sans-serif;font-size:26px}}
.badge{{width:44px;height:44px;border-radius:50%;background:linear-gradient(90deg,#111 50%,#ddd 50%);display:grid;place-items:center;font-size:13px;color:#fff;
text-shadow:0 0 3px #000}}
.line{{display:flex;justify-content:space-between;align-items:center}}.balls{{display:flex;gap:10px}}
.ball{{width:clamp(44px,13vw,64px);height:auto}}.ghost circle{{fill:#5b4d8f}}.ghost .pent{{fill:#3b2f72}}
.num{{font-family:Anton,Impact,'Arial Narrow',sans-serif;font-size:clamp(54px,16vw,88px);line-height:1}}
.sub{{text-align:center;margin-top:18px}}.sub small{{color:var(--mut)}}.sub .big{{font-size:28px;font-weight:800;color:var(--acc);margin:4px 0}}
.probs{{display:flex;border-radius:10px;overflow:hidden;margin:18px 0 6px;font-weight:800;font-size:13px}}
.probs div{{padding:10px 6px;text-align:center;white-space:nowrap}}
.legend{{display:flex;justify-content:space-between;color:var(--mut);font-size:12px}}
ul{{list-style:none;padding:0;display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:16px 0}}
li{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px;text-align:center}}li b{{display:block;font-size:20px}}li span{{color:var(--mut);font-size:12px}}
.foot{{text-align:center;color:var(--mut);font-size:13px;margin-top:10px}}
</style></head><body><div class="wrap">
<div class="top"><div class="tag"><b>04</b>MODELİN BEKLENTİSİ</div>
<div class="steps"><span>Not</span>→<span>Güç</span>→<span>Saha</span>→<span>Beklenti</span></div></div>
<h1>KAÇ GOL BEKLİYOR?</h1>
{team_row(r.home, r.xg_home)}
{team_row(r.away, r.xg_away)}
<div class="probs">
<div style="width:{r.p_home*100:.1f}%;background:#7c5cff">{pct(r.p_home)}</div>
<div style="width:{r.p_draw*100:.1f}%;background:#4b3c9a">{pct(r.p_draw)}</div>
<div style="width:{r.p_away*100:.1f}%;background:#c084fc">{pct(r.p_away)}</div></div>
<div class="legend"><span>{html.escape(r.home)} kazanır</span><span>Beraberlik</span><span>{html.escape(r.away)} kazanır</span></div>
<ul>{scores}</ul>
<div class="sub"><small>{f"{r.n:,}".replace(",", ".")} simülasyon · 2,5 üst {pct(r.over25)} · KG var {pct(r.btts)}</small>
<div class="big">Favori: {html.escape(fav)}</div></div>
<div class="foot">{week_txt}kesinlik değil</div>
</div></body></html>"""


def main():
    ap = argparse.ArgumentParser(description="xG tabanlı maç simülasyonu")
    ap.add_argument("--veri", default="data/maclar.csv")
    ap.add_argument("--ev", required=True)
    ap.add_argument("--dep", required=True)
    ap.add_argument("--hafta", type=int, help="Bu haftadan önceki maçlarla modeli eğit")
    ap.add_argument("--sim", type=int, default=100_000)
    ap.add_argument("--ogrenme", type=float, default=0.10, help="Not güncelleme hızı")
    ap.add_argument("--gol-agirligi", type=float, default=0.2, help="0=sadece xG, 1=sadece skor")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--kart", help="HTML kart çıktısı (ör. kart.html)")
    a = ap.parse_args()

    matches = load_matches(a.veri)
    model = RatingModel(learning_rate=a.ogrenme, goal_weight=a.gol_agirligi).fit(matches, a.hafta)
    for t in (a.ev, a.dep):
        if t not in model.attack or model.games.get(t, 0) == 0:
            raise SystemExit(f"'{t}' veride yok. Takımlar: {', '.join(sorted(model.attack))}")

    tbl = model.table()
    best_att = max(tbl, key=lambda r: r[1])
    best_def = min(tbl, key=lambda r: r[2])
    print(f"\nGüç tablosu ({sum(model.games.values()) // 2} maç işlendi) — 1,00 = lig ortalaması")
    print(f"{'Takım':<16}{'Hücum':>8}{'Savunma*':>10}")
    for t, at, df in tbl:
        print(f"{t:<16}{at:>8.2f}{df:>10.2f}")
    print("* savunmada düşük değer iyidir")
    print(f"\nEn iyi hücum: {best_att[0]}  ·  En iyi savunma: {best_def[0]}")
    print(f"Ev sahibi avantajı: x{math.exp(model.home_adv):.2f}")

    lam_h, lam_a = model.expected_goals(a.ev, a.dep)
    r = simulate(a.ev, a.dep, lam_h, lam_a, a.sim, a.seed)

    print(f"\n{a.ev} – {a.dep} maçını {a.sim:,} kez oynattık.".replace(",", "."))
    print(f"Gol beklentisi: {a.ev} {fmt(lam_h)}, {a.dep} {fmt(lam_a)}")
    print(f"{a.ev} kazanır {pct(r.p_home)} · Beraberlik {pct(r.p_draw)} · {a.dep} kazanır {pct(r.p_away)}")
    print(f"2,5 üst {pct(r.over25)} · KG var {pct(r.btts)}")
    print("En olası skorlar: " + ", ".join(f"{s} ({pct(p)})" for s, p in r.top_scores[:5]))

    if a.kart:
        with open(a.kart, "w", encoding="utf-8") as f:
            f.write(render_card(r, a.hafta))
        print(f"\nKart yazıldı: {a.kart}")


if __name__ == "__main__":
    main()
