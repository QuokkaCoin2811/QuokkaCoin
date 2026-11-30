"""Günün bülteni: başlamamış maçları PitchAPI'den çeker, her lig için xG
notlarını günceller ve her maçı 100.000 kez simüle eder.

    python bulten.py                 # bugün
    python bulten.py --tarih 2026-11-30 --rapor rapor.html
"""

import argparse
import datetime as dt
import html
import math
import os

from xlig import RatingModel, load_matches, simulate
from xlig import pitchapi

MIN_MATCHES = 60  # sezonda bundan az maç varsa önceki sezon da eklenir
LOW_GAMES = 5     # takım bundan az maç oynadıysa "düşük güven"


def parse_t(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def league_data(lg: dict, data_dir: str) -> str:
    seasons = lg["seasons"]
    out = os.path.join(data_dir, f"{lg['id']}.csv")
    n = pitchapi.league_season_csv(lg["id"], seasons[-1], out)
    if n < MIN_MATCHES and len(seasons) > 1:
        prev = os.path.join(data_dir, f"{lg['id']}_prev.csv")
        pitchapi.league_season_csv(lg["id"], seasons[-2], prev)
        with open(prev, encoding="utf-8") as a, open(out, encoding="utf-8") as b:
            lines = a.read().splitlines() + b.read().splitlines()[1:]
        with open(out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return out


TR = dt.timezone(dt.timedelta(hours=3))


def tsi(m):
    return parse_t(m["time_utc"]).astimezone(TR).strftime("%H:%M")


def pct(x):
    return f"%{x * 100:.0f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tarih", default=dt.date.today().isoformat())
    ap.add_argument("--sim", type=int, default=100_000)
    ap.add_argument("--rapor", default="bulten.html")
    ap.add_argument("--veri-klasoru", default="data/ligler")
    ap.add_argument("--iyms-esik", type=float, default=18.0,
                    help="2/1 veya 1/2 adil oranı bu değerin altındaki maçları listele")
    ap.add_argument("--iy-gol", type=float, metavar="ESIK",
                    help="Sadece ilk yarıda gol olasılığı bu değer ve üstü olan maçları yaz (ör. 0.75)")
    ap.add_argument("--ust25", type=float, metavar="ESIK",
                    help="Sadece 2,5 üst olasılığı bu değer ve üstü olan maçları yaz (ör. 0.65)")
    ap.add_argument("--hepsi", action="store_true", help="Başlama saati geçenleri de dahil et")
    a = ap.parse_args()

    now = dt.datetime.now(dt.timezone.utc)
    lgs = pitchapi.leagues()
    games = [m for m in pitchapi.day(a.tarih, status="upcoming")
             if m["status"] == "not_started" and parse_t(m["time_utc"])
             and (a.hepsi or parse_t(m["time_utc"]) > now)]
    games.sort(key=lambda m: m["time_utc"])
    print(f"{a.tarih}: {len(games)} başlamamış maç, {len({m['league']['id'] for m in games})} lig\n")

    models, results = {}, []
    for m in games:
        lid = m["league"]["id"]
        lg = lgs[lid]
        if lid not in models:
            try:
                path = league_data(lg, a.veri_klasoru)
                models[lid] = RatingModel().fit(load_matches(path))
            except Exception as e:  # lig verisi yoksa / Pro ise atla
                print(f"  ! {lg['name']} atlandı: {e}")
                models[lid] = None
        model = models[lid]
        if model is None:
            continue
        h, w = m["home_team"]["name"], m["away_team"]["name"]
        lam_h, lam_a = model.expected_goals(h, w)
        r = simulate(h, w, lam_h, lam_a, a.sim)
        low = min(model.games.get(h, 0), model.games.get(w, 0)) < LOW_GAMES
        results.append((m, lg, r, low))
        if a.iy_gol is not None or a.ust25 is not None:
            continue
        print(f"{tsi(m)} {lg['country_code']} {lg['name']:<18} {h} - {w}")
        print(f"      xG {r.xg_home:.2f} - {r.xg_away:.2f} | 1 {pct(r.p_home)}  X {pct(r.p_draw)}  2 {pct(r.p_away)}"
              f" | 2.5Ü {pct(r.over25)} KG {pct(r.btts)} | {r.top_scores[0][0]}{'  (düşük güven)' if low else ''}")

    if a.iy_gol is not None or a.ust25 is not None:
        if a.iy_gol is not None:
            iy_gol_listesi(results, a.iy_gol)
        if a.ust25 is not None:
            ust25_listesi(results, a.ust25)
        return
    write_report(results, a.tarih, a.sim, a.rapor)
    print(f"\nRapor: {a.rapor}")
    iyms_listesi(results, a.iyms_esik)


# Poisson modeli ilk yarı golünü düşük tahmin ediyor: 591 maçlık doğrulamada
# ortalama tahmin %69,1, gerçekleşen %73,9. Aradaki fark log-odds ölçeğinde sabit
# bir kaydırmayla düzeltilir.
HT_LOGIT_SHIFT = 0.235


def ht_goal_cal(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    z = math.log(p / (1 - p)) + HT_LOGIT_SHIFT
    return 1 / (1 + math.exp(-z))


def iy_gol_listesi(results, esik):
    rows = [(m, lg, r, low, ht_goal_cal(r.ht_goal)) for m, lg, r, low in results]
    rows = sorted((x for x in rows if x[4] >= esik), key=lambda x: -x[4])
    print(f"\nİlk yarıda gol olasılığı %{esik * 100:.0f} ve üstü: {len(rows)} maç")
    for m, lg, r, low, p in rows:
        print(f"  {tsi(m)} {lg['name']:<18} {r.home} - {r.away}  |  İY 0,5 Ü %{p * 100:.0f}"
              f" (adil oran {1 / p:.2f})  İY 1,5 Ü %{r.ht_over15 * 100:.0f}"
              f"  (xG {r.xg_home:.2f}-{r.xg_away:.2f}){'  düşük güven' if low else ''}")


def ust25_listesi(results, esik):
    """2,5 üst olasılığı doğrulamada kalibre çıktı (1.205 maç: tahmin %51,8, gerçek %52,8)."""
    rows = sorted((r for r in results if r[2].over25 >= esik), key=lambda r: -r[2].over25)
    print(f"\n2,5 üst olasılığı %{esik * 100:.0f} ve üstü: {len(rows)} maç")
    for m, lg, r, low in rows:
        print(f"  {tsi(m)} {lg['name']:<18} {r.home} - {r.away}  |  2,5 Ü %{r.over25 * 100:.0f}"
              f" (adil oran {1 / r.over25:.2f})  KG var %{r.btts * 100:.0f}"
              f"  (gol beklentisi {r.xg_home:.2f}-{r.xg_away:.2f}){'  düşük güven' if low else ''}")


def iyms_listesi(results, esik):
    """Modelin İY/MS 2/1 veya 1/2 adil oranı (1/olasılık) eşiğin altında olan maçlar."""
    def oran(p):
        return 1 / p if p > 0 else float("inf")

    rows = []
    for m, lg, r, low in results:
        o21, o12 = oran(r.htft["2/1"]), oran(r.htft["1/2"])
        if min(o21, o12) < esik:
            rows.append((min(o21, o12), m, lg, r, o21, o12, low))
    print(f"\nİY/MS 2/1 veya 1/2 adil oranı {esik:.2f} altında: {len(rows)} maç")
    for _, m, lg, r, o21, o12, low in sorted(rows, key=lambda x: x[0]):
        print(f"  {tsi(m)} {lg['name']:<18} {r.home} - {r.away}  |  2/1: {o21:.2f}  1/2: {o12:.2f}"
              f"  (xG {r.xg_home:.2f}-{r.xg_away:.2f}){'  düşük güven' if low else ''}")


def write_report(results, date, n, path):
    cards = []
    for m, lg, r, low in results:
        fav = max((r.p_home, "1"), (r.p_draw, "X"), (r.p_away, "2"))[1]
        cells = "".join(
            f'<div class="p{" on" if k == fav else ""}"><small>{k}</small><b>{pct(v)}</b></div>'
            for k, v in (("1", r.p_home), ("X", r.p_draw), ("2", r.p_away)))
        sc = " · ".join(f"{s} {pct(p)}" for s, p in r.top_scores[:3])
        cards.append(f"""<article><header><span>{tsi(m)} TSİ</span><span>{html.escape(lg['country_code'])} · {html.escape(lg['name'])}</span></header>
<div class="t"><span>{html.escape(r.home)}</span><b>{f'{r.xg_home:.1f}'.replace('.', ',')}</b></div>
<div class="t"><span>{html.escape(r.away)}</span><b>{f'{r.xg_away:.1f}'.replace('.', ',')}</b></div>
<div class="ps">{cells}</div>
<footer>2,5 üst {pct(r.over25)} · KG var {pct(r.btts)} · {sc}{' · <em>düşük güven</em>' if low else ''}</footer></article>""")
    nfmt = f"{n:,}".replace(",", ".")
    doc = f"""<!doctype html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Günün Bülteni</title><link href="https://fonts.googleapis.com/css2?family=Anton&display=swap" rel="stylesheet"><style>
:root{{--bg:#1b1340;--card:#251a5c;--line:#4b3c9a;--acc:#a78bfa;--txt:#fff;--mut:#c4b8f5}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--txt);font-family:Inter,system-ui,sans-serif;padding:24px 16px}}
main{{max-width:1100px;margin:auto}}h1{{font-family:Anton,Impact,sans-serif;font-size:clamp(36px,8vw,56px);margin:4px 0}}
.lead{{color:var(--mut);margin:0 0 20px}}.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}}
article{{background:var(--card);border:1.5px solid var(--line);border-radius:14px;padding:14px 16px}}
header{{display:flex;justify-content:space-between;color:var(--mut);font-size:12px;margin-bottom:8px;gap:8px}}
.t{{display:flex;justify-content:space-between;align-items:center;font-weight:700;font-size:17px;padding:3px 0}}
.t b{{font-family:Anton,Impact,sans-serif;font-size:30px;font-weight:400}}
.ps{{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin:10px 0}}
.p{{background:#1b1340;border-radius:8px;text-align:center;padding:6px}}.p small{{color:var(--mut);display:block;font-size:11px}}
.p.on{{background:#7c5cff}}footer{{color:var(--mut);font-size:12px}}em{{color:#fbbf24;font-style:normal}}
</style></head><body><main><div class="lead">MODELİN BEKLENTİSİ · {html.escape(date)}</div><h1>GÜNÜN BÜLTENİ</h1>
<p class="lead">Başlamamış {len(results)} maç · her biri {nfmt} kez oynatıldı · büyük sayılar modelin gol beklentisi (xG notları + ev sahibi avantajı) · kesinlik değil</p>
<div class="grid">{''.join(cards)}</div></main></body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)


if __name__ == "__main__":
    main()
