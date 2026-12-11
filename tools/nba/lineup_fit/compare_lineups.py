"""Compare the model's lineup projections with actual lineup results (pandas-free).

Inputs : out/projections.csv (from lineup_fit.py) and the CSVs pull_lineups.py writes to data/:
           actual_lineups_<season>.csv                 season so far
           actual_lineups_<season>_through-<date>.csv  games behind the projections (in-sample)
           actual_lineups_<season>_from-<date>.csv     games the projections never saw (out-of-sample)
         Each file found is scored as its own window.
Outputs: out/comparison.csv, a printed summary per window, and the dashboard datasets
         out/actuals.json, out/actuals_summary.json, out/rules.json and out/player_errors.json
         (every row carries its window).

How to read it
- A lineup's actual net rating is noisy. Its rough margin of error (1 standard error) is
  about 160 / sqrt(possessions): +-16 at 100 possessions, +-11 at 200, +-7 at 500.
- z = (actual - projected) / standard error. |z| > 2 is a real surprise; smaller gaps are
  within noise.
- The out-of-sample window is the fair test: the player stats behind the projections stop
  before it starts. The in-sample window grades the model on the same games it was built from.
- Pooled checks give no verdict until both sides have MIN_POOL_POSS possessions: a stint of one or
  two possessions can swing a net rating by 200 points, so a single game produces false flags.
- The by-rule table compares lineups that break a fit rule with those that keep it. If the
  rule-breakers beat their projections by more than the rest do, that penalty is too big,
  and vice versa. The by-player table does the same for lineups with and without each player.

Usage: python compare_lineups.py [--season 2026-27] [--min-poss 25] [--projections out/projections.csv]
"""
import argparse
import csv
import datetime as dt
import glob
import json
import math
import os
import random

SE_CONST = 160.0  # per-100 net rating standard error ~ 160 / sqrt(possessions)
RUNS, SEED = 4000, 714
MIN_LINEUPS = 5   # fewer lineups than this with min_poss+ possessions: too thin for correlation and slope
MIN_POOL_POSS = 200  # Proposed: each side of a pooled comparison needs this many possessions (margin of error ~11)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def wcorr(xs, ys, ws):
    sw = sum(ws)
    mx = sum(w * x for x, w in zip(xs, ws)) / sw
    my = sum(w * y for y, w in zip(ys, ws)) / sw
    cov = sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws)) / sw
    vx = sum(w * (x - mx) ** 2 for x, w in zip(xs, ws)) / sw
    vy = sum(w * (y - my) ** 2 for y, w in zip(ys, ws)) / sw
    return cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else float("nan"), cov / vx if vx > 0 else float("nan")


def short_date(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.strftime('%b')} {d.day}"


def find_windows(data_dir, season):
    """(key, label, csv path) for each actual-lineups file present, season first."""
    out = []
    season_csv = os.path.join(data_dir, f"actual_lineups_{season}.csv")
    if os.path.exists(season_csv):
        out.append(("season", "Season so far", season_csv))
    through = sorted(glob.glob(os.path.join(data_dir, f"actual_lineups_{season}_through-*.csv")))
    if through:
        date = os.path.basename(through[-1]).rsplit("_through-", 1)[1][:-4]
        out.append(("before", f"Through {short_date(date)}: games the projections were built from", through[-1]))
    after = sorted(glob.glob(os.path.join(data_dir, f"actual_lineups_{season}_from-*.csv")))
    if after:
        date = os.path.basename(after[-1]).rsplit("_from-", 1)[1][:-4]
        out.append(("after", f"From {short_date(date)}: games the projections never saw", after[-1]))
    return out


def pooled(group):
    sw = sum(m["poss"] for m in group)
    return (sum(m["poss"] * m["error"] for m in group) / sw, SE_CONST / math.sqrt(sw), sw) if sw else (None, None, 0)


def score_window(key, label, act_csv, proj, min_poss):
    matched, unmodeled_poss, total_poss = [], 0.0, 0.0
    for a in csv.DictReader(open(act_csv, newline="", encoding="utf-8")):
        poss, net = num(a["poss"]), num(a["net_rating"])
        if poss is None or net is None or poss <= 0:  # zero-possession stints carry no information
            continue
        total_poss += poss
        p = proj.get(a["lineup"])
        if not p:
            unmodeled_poss += poss
            continue
        se = SE_CONST / math.sqrt(poss)
        pr = float(p["projection"])
        matched.append({"window": key, "lineup": p["lineup"], "display": p["display"], "rank": int(p["rank"]),
                        "missing": p["missing"], "projection": pr, "min": float(a["min"] or 0), "poss": poss,
                        "actual_net": net, "error": round(net - pr, 1), "se": round(se, 1), "z": round((net - pr) / se, 2),
                        **{k: float(p[k]) for k in p if k.startswith("fit_")}})
    matched.sort(key=lambda m: -m["poss"])

    print(f"\n=== {label} ({os.path.basename(act_csv)}) ===")
    print(f"Possessions covered by modeled lineups: {total_poss - unmodeled_poss:.0f} of {total_poss:.0f}")
    use = [m for m in matched if m["poss"] >= min_poss]
    print(f"Lineups matched: {len(matched)}; with >= {min_poss:.0f} possessions: {len(use)}")

    summary = {"window": key, "label": label, "lineups_matched": len(matched),
               "matched_poss": round(total_poss - unmodeled_poss), "total_poss": round(total_poss),
               "min_poss": round(min_poss), "n_used": len(use), "r": None, "r_perfect_median": None,
               "r_perfect_low": None, "r_perfect_high": None, "p_noskill": None, "p_perfect": None,
               "slope": None, "slope_se": None, "bias": None, "bias_se": None}
    if len(use) < MIN_LINEUPS:
        print(f"Too few lineups with {min_poss:.0f}+ possessions to judge correlation or slope yet.")
    else:
        xs = [m["projection"] for m in use]
        ys = [m["actual_net"] for m in use]
        ws = [m["poss"] for m in use]
        r, slope = wcorr(xs, ys, ws)
        bias = sum(w * (y - x) for x, y, w in zip(xs, ys, ws)) / sum(ws)
        # Noise-only error bars: they ignore real lineup differences the model misses, so they
        # are the smallest the uncertainty could be.
        mx = sum(w * x for x, w in zip(xs, ws)) / sum(ws)
        sxx = sum(w * (x - mx) ** 2 for x, w in zip(xs, ws))
        slope_se = SE_CONST * math.sqrt(sxx) / sxx
        bias_se = SE_CONST / math.sqrt(sum(ws))
        # Same lineups, same possessions: what would a perfect model, and one with no skill,
        # produce from chance alone?
        rng = random.Random(SEED)
        ses = [SE_CONST / math.sqrt(w) for w in ws]
        my = sum(w * y for y, w in zip(ys, ws)) / sum(ws)
        perfect, noskill = [], []
        for _ in range(RUNS):
            perfect.append(wcorr(xs, [x + bias + rng.gauss(0, se) for x, se in zip(xs, ses)], ws)[0])
            noskill.append(wcorr(xs, [my + rng.gauss(0, se) for se in ses], ws)[0])
        perfect.sort()
        p_noskill = sum(1 for v in noskill if v >= r) / RUNS
        p_perfect = sum(1 for v in perfect if v <= r) / RUNS
        summary.update({"r": round(r, 2), "r_perfect_median": round(perfect[RUNS // 2], 2),
                        "r_perfect_low": round(perfect[RUNS // 10], 2), "r_perfect_high": round(perfect[RUNS * 9 // 10], 2),
                        "p_noskill": round(100 * p_noskill), "p_perfect": round(100 * p_perfect),
                        "slope": round(slope, 2), "slope_se": round(slope_se, 2),
                        "bias": round(bias, 1), "bias_se": round(bias_se, 1)})
        print(f"Possession-weighted correlation (projected vs actual): {r:.2f}")
        print(f"  a perfect model would show {perfect[RUNS // 2]:.2f} (80% of runs {perfect[RUNS // 10]:.2f} to "
              f"{perfect[RUNS * 9 // 10]:.2f}); a no-skill model reaches {r:.2f} by chance in {100 * p_noskill:.0f}% of runs")
        print(f"Slope of actual on projected: {slope:.2f} (+-{slope_se:.2f}; 1.0 = projections spread about right)")
        print(f"Average error (actual - projected, possession-weighted): {bias:+.1f} (+-{bias_se:.1f}) per 100")

    # Pooled checks use every matched lineup (weighting by possessions discounts tiny ones) and
    # compare each group with the rest, so an overall offset cancels out.
    rules = []
    if matched:
        print("\nBy fit rule: lineups that break it vs lineups that keep it (actual - projected):")
    for rule in [k for k in (matched[0] if matched else {}) if k.startswith("fit_")]:
        broke = [m for m in matched if m[rule] < 0]
        kept = [m for m in matched if m[rule] >= 0]
        (eb, sb, pb), (ek, sk, pk) = pooled(broke), pooled(kept)
        if eb is None or ek is None:
            continue
        if min(pb, pk) < MIN_POOL_POSS:
            rules.append({"window": key, "rule": rule[4:], "lineups": len(broke), "poss": round(pb),
                          "avg_error": None, "rest_error": None, "diff": None, "diff_se": None,
                          "verdict": "too few possessions yet"})
            print(f"  {rule[4:]:9s} {len(broke):3d} lineups, {pb:5.0f} poss vs {pk:.0f} for the rest -> too few possessions yet")
            continue
        diff, dse = eb - ek, math.hypot(sb, sk)
        verdict = ("within noise, keep" if abs(diff) < 2 * dse
                   else "penalty too big" if diff > 0 else "penalty too small")
        rules.append({"window": key, "rule": rule[4:], "lineups": len(broke), "poss": round(pb),
                      "avg_error": round(eb, 1), "rest_error": round(ek, 1), "diff": round(diff, 1),
                      "diff_se": round(dse, 1), "verdict": verdict})
        print(f"  {rule[4:]:9s} {len(broke):3d} lineups, {pb:5.0f} poss: {eb:+.1f} vs {ek:+.1f} for the rest,"
              f" gap {diff:+.1f} (+-{dse:.1f}) -> {verdict}")

    players = []
    for name in sorted({x for m in matched for x in m["lineup"].split("|")}):
        on = [m for m in matched if name in m["lineup"].split("|")]
        off = [m for m in matched if name not in m["lineup"].split("|")]
        (eo, so, po), (ef, sf, pf) = pooled(on), pooled(off)
        if eo is None or ef is None:
            continue
        if min(po, pf) < MIN_POOL_POSS:
            players.append({"window": key, "player": "Dončić" if name == "Doncic" else name, "short": name,
                            "lineups": len(on), "poss": round(po), "on_error": None, "off_error": None,
                            "diff": None, "diff_se": None, "verdict": "too few possessions yet"})
            continue
        diff, dse = eo - ef, math.hypot(so, sf)
        verdict = ("within noise" if abs(diff) < 2 * dse
                   else "model underrates him" if diff > 0 else "model overrates him")
        players.append({"window": key, "player": "Dončić" if name == "Doncic" else name, "short": name,
                        "lineups": len(on), "poss": round(po), "on_error": round(eo, 1), "off_error": round(ef, 1),
                        "diff": round(diff, 1), "diff_se": round(dse, 1), "verdict": verdict})
    players.sort(key=lambda r: (r["diff"] is None, -(r["diff"] or 0)))
    if players:
        print("\nBy player: lineups with him vs without him (lineups overlap and 10 players are tested,"
              " so treat a flag as a lead, not proof):")
    for pr in players:
        if pr["diff"] is None:
            print(f"  {pr['short']:15s} {pr['poss']:5d} poss -> {pr['verdict']}")
            continue
        print(f"  {pr['short']:15s} {pr['poss']:5d} poss: {pr['on_error']:+.1f} vs {pr['off_error']:+.1f},"
              f" gap {pr['diff']:+.1f} (+-{pr['diff_se']:.1f}) -> {pr['verdict']}")

    surprises = [m for m in sorted(use, key=lambda m: -abs(m["z"])) if abs(m["z"]) >= 1.995]
    if surprises:
        print("\nBiggest surprises (|z| > 2):")
    for m in surprises:
        print(f"  {m['lineup']}: projected {m['projection']}, actual {m['actual_net']:+.1f}"
              f" over {m['poss']:.0f} poss (z {m['z']:+.1f})")
    return matched, summary, rules, players


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="Compare lineup projections with real lineup results.")
    ap.add_argument("--season", default="2026-27")
    ap.add_argument("--min-poss", type=float, default=25.0)
    ap.add_argument("--projections", default=os.path.join(here, "out", "projections.csv"))
    a = ap.parse_args()

    windows = find_windows(os.path.join(here, "data"), a.season)
    if not windows:
        raise SystemExit(f"No data/actual_lineups_{a.season}*.csv found; run pull_lineups.py first.")
    proj = {r["lineup"]: r for r in csv.DictReader(open(a.projections, newline="", encoding="utf-8"))}

    all_rows, summaries, rules, players = [], [], [], []
    for key, label, path in windows:
        m, s, r, p = score_window(key, label, path, proj, a.min_poss)
        all_rows += m
        summaries.append(s)
        rules += r
        players += p

    out_dir = os.path.join(here, "out")
    os.makedirs(out_dir, exist_ok=True)
    out_csv = os.path.join(out_dir, "comparison.csv")
    if all_rows:
        with open(out_csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(all_rows[0].keys()))
            w.writeheader()
            w.writerows(all_rows)
    print(f"\nDetails -> {out_csv}")

    code = open(os.path.abspath(__file__), encoding="utf-8").read()
    files = ", ".join(os.path.basename(p) for _, _, p in windows)
    meta = [{"label": "compare_lineups.py", "value": code, "type": "code", "lang": "python"},
            {"label": "Input", "value": f"{os.path.basename(a.projections)} (lineup_fit.py) and {files} "
             "(pull_lineups.py: NBA.com TeamDashLineups, Lakers, 5-man, Advanced, Totals, Regular Season)"}]
    rows = [{k: m[k] for k in ("window", "lineup", "display", "rank", "missing", "projection", "min", "poss",
                               "actual_net", "error", "se", "z")} for m in all_rows]
    for name, data in (("actuals", rows), ("actuals_summary", summaries), ("rules", rules), ("player_errors", players)):
        json.dump({"rows": data, "meta": meta}, open(os.path.join(out_dir, f"{name}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
