"""Lakers lineup fit model (pandas-free).

Projects a net rating (points per 100 possessions better than an average lineup) for every
5-man combination of the rotation, as Talent + Fit:

  Talent = sum of each player's Box Plus/Minus (BPM), blended with last season and
           anchored so the roster's minute-weighted total matches the team's net rating.
  Fit    = penalties when a lineup is missing a job nobody else on the floor covers:
           shooting, a primary ball handler, enough creation, a defensive rebounder,
           a rim protector. The weights are judgment calls (PROPOSED) until they are
           calibrated against real lineup results (see compare_lineups.py).

Also checks how stable each lineup's rank is when the settings change, and how well a
season of real lineup data could confirm the model even if it were exactly right.

Usage: python lineup_fit.py [players.csv] [starts.csv] [out_dir]
"""
import csv
import itertools
import json
import math
import os
import random
import sys

# ---- Settings (PROPOSED: tune these once real lineup data is in) ----
PRIOR_WEIGHT = 0.5        # a minute from last season counts half a minute from this season
TEAM_NET_RATING = 5.8     # Lakers 2026-27 Net Rtg (Basketball Reference team page)
SHOOTER_3PA36 = 4.0       # a "shooter" takes at least 4 threes per 36 minutes...
SHOOTER_3PPCT = 0.340     # ...and makes at least 34%
SHOOTERS_NEEDED = 3
PEN_PER_MISSING_SHOOTER = 1.5
HANDLER_AST = 18.0        # someone must have AST% >= 18
PEN_NO_HANDLER = 2.0
USAGE_FLOOR = 90.0        # lineup's summed USG% below this means too few creators
PEN_PER_USAGE_POINT = 0.10
USAGE_CEILING = 120.0     # above this, creators overlap
PEN_PER_OVERLAP_POINT = 0.05
GLASS_DRB = 20.0          # someone must have DRB% >= 20
PEN_NO_GLASS = 1.5
RIM_BLK = 5.0             # someone must have BLK% >= 5
PEN_NO_RIM = 1.5
SE_CONST = 160.0          # a lineup's net rating has a standard error of about 160/sqrt(possessions)
GAME_SD = 12.0            # game-to-game swing in a final margin, points
MODEL_SD = 4.0            # PROPOSED: how far a projection may be off, points per 100 possessions
PACE = 98.2               # Lakers 2026-27 possessions per 48 minutes (Basketball Reference)
DISPLAY = {"Doncic": "Dončić"}


def load_players(path, prior_weight=PRIOR_WEIGHT):
    players = []
    for r in csv.DictReader(open(path, newline="", encoding="utf-8")):
        f = lambda k: float(r[k]) if r[k] not in ("", None) else None
        p = {k: r[k] for k in ("player", "short", "source")}
        for k in ("g", "mp", "mpg", "tpa_pg", "tp_pct", "ts", "orb_pct", "drb_pct", "ast_pct",
                  "stl_pct", "blk_pct", "tov_pct", "usg_pct", "obpm", "dbpm", "bpm",
                  "prior_bpm", "prior_mp"):
            p[k] = f(k)
        p["tpa36"] = p["tpa_pg"] / p["mpg"] * 36 if p["mpg"] else 0.0
        w_prior = (p["prior_mp"] or 0) * prior_weight
        p["bpm_blend"] = ((p["bpm"] * p["mp"] + (p["prior_bpm"] or 0) * w_prior)
                          / (p["mp"] + w_prior))
        p["shooter"] = p["tpa36"] >= SHOOTER_3PA36 and (p["tp_pct"] or 0) >= SHOOTER_3PPCT
        p["handler"] = p["ast_pct"] >= HANDLER_AST
        p["glass"] = p["drb_pct"] >= GLASS_DRB
        p["rim"] = p["blk_pct"] >= RIM_BLK
        players.append(p)
    # Anchor: minute-weighted sum of (bpm_blend + c) over 5 court slots = team net rating
    total_mp = sum(p["mp"] for p in players)
    weighted = sum(p["bpm_blend"] * p["mp"] for p in players) / (total_mp / 5)
    c = (TEAM_NET_RATING - weighted) / 5
    for p in players:
        p["talent"] = p["bpm_blend"] + c
    return players, c


def fit_terms(five, scale=1.0):
    t = {}
    shooters = sum(p["shooter"] for p in five)
    t["shooting"] = -PEN_PER_MISSING_SHOOTER * max(0, SHOOTERS_NEEDED - shooters)
    t["handler"] = 0.0 if any(p["handler"] for p in five) else -PEN_NO_HANDLER
    usg = sum(p["usg_pct"] for p in five)
    t["creation"] = (-PEN_PER_USAGE_POINT * (USAGE_FLOOR - usg) if usg < USAGE_FLOOR
                     else -PEN_PER_OVERLAP_POINT * (usg - USAGE_CEILING) if usg > USAGE_CEILING
                     else 0.0)
    t["glass"] = 0.0 if any(p["glass"] for p in five) else -PEN_NO_GLASS
    t["rim"] = 0.0 if any(p["rim"] for p in five) else -PEN_NO_RIM
    return {k: v * scale for k, v in t.items()}, shooters, usg


def key(names):
    return "|".join(sorted(names))


def display(k):
    return " · ".join(DISPLAY.get(n, n) for n in k.split("|"))


def score_all(players, scale=1.0):
    out = []
    for five in itertools.combinations(players, 5):
        terms, shooters, usg = fit_terms(five, scale)
        talent = sum(p["talent"] for p in five)
        out.append((key([p["short"] for p in five]), talent, terms, shooters, usg))
    out.sort(key=lambda x: -(x[1] + sum(x[2].values())))
    return out


def stability(players_csv):
    """Rank of every lineup under 9 settings: prior weight 0 / 0.5 / 1 x fit penalties 0 / 1 / 2."""
    ranks = {}
    for pw in (0.0, 0.5, 1.0):
        players, _ = load_players(players_csv, pw)
        for scale in (0.0, 1.0, 2.0):
            for i, row in enumerate(score_all(players, scale), 1):
                ranks.setdefault(row[0], []).append(i)
    return ranks


def wcorr(xs, ys, ws):
    sw = sum(ws)
    mx = sum(x * w for x, w in zip(xs, ws)) / sw
    my = sum(y * w for y, w in zip(ys, ws)) / sw
    cov = sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws)) / sw
    vx = sum(w * (x - mx) ** 2 for x, w in zip(xs, ws)) / sw
    vy = sum(w * (y - my) ** 2 for y, w in zip(ys, ws)) / sw
    return cov / math.sqrt(vx * vy)


def power_check(projections, runs=2000, seed=7):
    """If the projections were exactly right, how well would real lineup data agree with them?
    Assumes one team's typical spread of possessions across lineups (one heavy starting unit,
    a few regulars, a long tail) drawn from the model's top 60, and counts lineups with 25+."""
    rng = random.Random(seed)
    poss_now = [520, 160, 120, 90, 70, 55, 45, 40, 35, 30] + [25] * 6 + [15] * 10 + [8] * 15
    rows = []
    for label, games in (("Now (23 games)", 23), ("End of season (82 games)", 82)):
        rs = []
        for _ in range(runs):
            idx = rng.sample(range(60), len(poss_now))
            sel = []
            for i, p in zip(idx, poss_now):
                poss = p * games / 23
                if poss >= 25:
                    x = projections[i]
                    sel.append((x, x + rng.gauss(0, SE_CONST / math.sqrt(poss)), poss))
            rs.append(wcorr(*zip(*sel)))
        rs.sort()
        rows.append({"when": label, "median_r": round(rs[runs // 2], 2),
                     "low_r": round(rs[runs // 10], 2), "high_r": round(rs[runs * 9 // 10], 2)})
    return rows


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    players_csv = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "data", "players_2026-27.csv")
    starts_csv = sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, "data", "starts_2026-27.csv")
    out_dir = sys.argv[3] if len(sys.argv) > 3 else os.path.join(here, "out")
    os.makedirs(out_dir, exist_ok=True)
    code = open(os.path.abspath(__file__), encoding="utf-8").read()
    meta = [{"label": "lineup_fit.py", "value": code, "type": "code", "lang": "python"},
            {"label": "Input", "value": "players_2026-27.csv (Basketball Reference player and team pages, "
             "read Dec 10, 2026) and starts_2026-27.csv (Basketball Reference starting lineups, games 1-23)"}]

    players, c = load_players(players_csv)
    starts_raw = list(csv.DictReader(open(starts_csv, newline="", encoding="utf-8")))
    starts = {}
    for r in starts_raw:
        k = key(r["starters"].split("|"))
        s = starts.setdefault(k, {"games": 0, "w": 0, "margin_sum": 0})
        m = int(r["lal"]) - int(r["opp_pts"])
        s["games"] += 1
        s["w"] += m > 0
        s["margin_sum"] += m

    ranks = stability(players_csv)
    rows = []
    for i, (k, talent, terms, shooters, usg) in enumerate(score_all(players), 1):
        st = starts.get(k)
        rk = ranks[k]
        rows.append({
            "lineup": k, "display": display(k), "rank": i,
            "projection": round(talent + sum(terms.values()), 1), "talent": round(talent, 1),
            "fit": round(sum(terms.values()), 1),
            **{f"fit_{t}": round(v, 1) for t, v in terms.items()},
            "missing": ", ".join(t for t, v in terms.items() if v < 0) or "none",
            "jobs_covered": sum(v == 0 for v in terms.values()),
            "shooters": shooters, "usage_sum": round(usg, 1),
            "started_games": st["games"] if st else 0,
            "started_record": f'{st["w"]}-{st["games"] - st["w"]}' if st else "",
            "started_avg_margin": round(st["margin_sum"] / st["games"], 1) if st else None,
            "rank_best": min(rk), "rank_worst": max(rk),
            "top10_settings": sum(x <= 10 for x in rk),
        })

    proj_by_key = {r["lineup"]: r for r in rows}
    start_rows = []
    for r in starts_raw:
        k = key(r["starters"].split("|"))
        p = proj_by_key.get(k)
        m = int(r["lal"]) - int(r["opp_pts"])
        start_rows.append({"game": int(r["game"]), "date": r["date"], "opp": r["opp"],
                           "result": f'{"W" if m > 0 else "L"} {r["lal"]}-{r["opp_pts"]}', "margin": m,
                           "lineup": k, "display": display(k),
                           "rank": p["rank"] if p else None,
                           "projection": p["projection"] if p else None})

    player_rows = [{
        "player": DISPLAY.get(p["short"], p["short"]), "short": p["short"],
        "talent": round(p["talent"], 1), "bpm": p["bpm"], "prior_bpm": p["prior_bpm"],
        "bpm_blend": round(p["bpm_blend"], 1), "minutes": int(p["mp"]),
        "threes_per36": round(p["tpa36"], 1),
        "three_pct": round(p["tp_pct"] * 100, 1) if p["tp_pct"] is not None else None,
        "ast_pct": p["ast_pct"], "usg_pct": p["usg_pct"], "drb_pct": p["drb_pct"],
        "blk_pct": p["blk_pct"],
        "jobs": ", ".join(j for j, flag in (("shooter", p["shooter"]), ("handler", p["handler"]),
                                            ("glass", p["glass"]), ("rim", p["rim"])) if flag) or "none",
    } for p in sorted(players, key=lambda p: -p["talent"])]

    power_rows = power_check([r["projection"] for r in rows])
    noise_rows = [{"possessions": n, "margin_of_error": round(SE_CONST / math.sqrt(n), 1)}
                  for n in (100, 200, 500, 1000)]

    assumption_rows = [
        {"name": "game_sd", "value": GAME_SD, "note": "Game-to-game swing in a final margin, points"},
        {"name": "model_sd", "value": MODEL_SD, "note": "How far a projection may be off, points per 100 possessions (judgment call)"},
        {"name": "pace", "value": PACE, "note": "Lakers possessions per 48 minutes, 2026-27"},
    ]
    for name, data in (("lineups", rows), ("starts", start_rows), ("players", player_rows),
                       ("power", power_rows), ("noise", noise_rows), ("assumptions", assumption_rows)):
        json.dump({"rows": data, "meta": meta}, open(os.path.join(out_dir, f"{name}.json"), "w",
                                                     encoding="utf-8"), ensure_ascii=False)
    with open(os.path.join(out_dir, "projections.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} lineups scored; anchor offset {c:+.2f} per player")
    print("power:", power_rows)


if __name__ == "__main__":
    main()
