"""What a Walker Kessler absence does to the Lakers' playoff seeding (pandas- and numpy-free).

Plays out every Western Conference team's remaining games many times. Each team's strength is
its schedule-adjusted margin (SRS), pulled toward average, with some uncertainty about its true
level. OKC gets stronger after about 12 more games, when Holmgren and Jalen Williams return.
For the Lakers, the first N remaining games are played without Kessler, which lowers their
strength by his estimated value: low 1.25, central 2.0 or high 2.6 points per game
(his Box Plus/Minus edge over a backup, over his 31.6 minutes a game).

Usage: python season_sim.py [standings.csv] [out_dir]
Writes out/injury.json: one row per impact level and number of games missed.
"""
import bisect
import csv
import json
import math
import os
import random
import sys

GAME_SD = 12.0       # game-to-game swing in final margin, points
HOME_COURT = 2.5     # points
REGRESS = 0.7        # keep 70% of each team's SRS (23 games is a small sample)
RATING_SD = 2.0      # uncertainty about each team's true strength, points
SIMS = 20000
SEED = 714
IMPACT = {"low": 1.25, "central": 2.0, "high": 2.6}
OKC_RETURN_AFTER = 12    # games until Holmgren and Jalen Williams are back
OKC_HEALTHY = 6.0        # OKC strength once healthy, points per game
GAMES_PER_WEEK = 3.5


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def p_win(rating):
    """Average of home and away win chances against an average opponent."""
    return 0.5 * (phi((rating + HOME_COURT) / GAME_SD) + phi((rating - HOME_COURT) / GAME_SD))


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    standings_csv = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "data", "west_standings_2026-12-10.csv")
    out_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, "out")
    os.makedirs(out_dir, exist_ok=True)
    teams = [{"team": r["team"], "w": int(r["w"]), "l": int(r["l"]), "srs": float(r["srs"])}
             for r in csv.DictReader(open(standings_csv, newline="", encoding="utf-8"))]
    lal = next(t for t in teams if t["team"] == "LAL")
    others = [t for t in teams if t["team"] != "LAL"]
    lal_rem = 82 - lal["w"] - lal["l"]

    rng = random.Random(SEED)
    sums = {k: [[0.0] * 4 for _ in range(lal_rem + 1)] for k in IMPACT}  # wins, top1, top4, top6

    for _ in range(SIMS):
        other_wins = []
        for t in others:
            rem = 82 - t["w"] - t["l"]
            true = REGRESS * t["srs"] + rng.gauss(0, RATING_SD)
            if t["team"] == "OKC":
                a = min(OKC_RETURN_AFTER, rem)
                p1, p2 = p_win(true), p_win(true - REGRESS * t["srs"] + OKC_HEALTHY)
                w = sum(rng.random() < p1 for _ in range(a)) + sum(rng.random() < p2 for _ in range(rem - a))
            else:
                p = p_win(true)
                w = sum(rng.random() < p for _ in range(rem))
            other_wins.append(t["w"] + w)
        other_wins.sort()
        n_others = len(other_wins)

        lal_true = REGRESS * lal["srs"] + rng.gauss(0, RATING_SD)
        u = [rng.random() for _ in range(lal_rem)]   # same luck in every scenario of this run
        for label, impact in IMPACT.items():
            p_out, p_in = p_win(lal_true - impact), p_win(lal_true)
            without = [0] * (lal_rem + 1)             # wins in the first N games without Kessler
            for i in range(lal_rem):
                without[i + 1] = without[i] + (u[i] < p_out)
            with_k = [0] * (lal_rem + 1)              # wins from game N on with Kessler
            for i in range(lal_rem - 1, -1, -1):
                with_k[i] = with_k[i + 1] + (u[i] < p_in)
            for n in range(lal_rem + 1):
                wins = lal["w"] + without[n] + with_k[n]
                ahead = n_others - bisect.bisect_right(other_wins, wins)
                tied = bisect.bisect_right(other_wins, wins) - bisect.bisect_left(other_wins, wins)
                acc = sums[label][n]
                acc[0] += wins
                for j, seed in ((1, 1), (2, 4), (3, 6)):   # ties broken at random
                    acc[j] += min(1.0, max(0.0, (seed - ahead) / (tied + 1)))

    rows = []
    for label, impact in IMPACT.items():
        for n in range(lal_rem + 1):
            w, t1, t4, t6 = (x / SIMS for x in sums[label][n])
            rows.append({"impact": label, "points_per_game": impact, "games_out": n,
                         "weeks_out": round(n / GAMES_PER_WEEK, 1), "wins": round(w, 1),
                         "top1": round(100 * t1, 1), "top4": round(100 * t4, 1), "top6": round(100 * t6, 1)})
    code = open(os.path.abspath(__file__), encoding="utf-8").read()
    meta = [{"label": "season_sim.py", "value": code, "type": "code", "lang": "python"},
            {"label": "Input", "value": "west_standings_2026-12-10.csv (Basketball Reference standings and SRS, "
             "read Dec 10, 2026, Lakers 18-5)"}]
    json.dump({"rows": rows, "meta": meta}, open(os.path.join(out_dir, "injury.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    for r in rows:
        if r["impact"] == "central" and r["games_out"] in (0, 7, 14, 21, 28, 42, lal_rem):
            print(r)


if __name__ == "__main__":
    main()
