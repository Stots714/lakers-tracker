"""Compare the model's lineup projections with actual lineup results (pandas-free).

Inputs : out/projections.csv (from lineup_fit.py) and data/actual_lineups_<season>.csv
         (from pull_lineups.py).
Outputs: out/comparison.csv, a printed summary, and the dashboard datasets
         out/actuals.json, out/actuals_summary.json and out/rules.json.

How to read it
- A lineup's actual net rating is noisy. Its rough margin of error (1 standard error) is
  about 160 / sqrt(possessions): +-16 at 100 possessions, +-11 at 200, +-7 at 500.
- z = (actual - projected) / standard error. |z| > 2 is a real surprise; smaller gaps are
  within noise.
- The by-rule table compares lineups that break a fit rule with those that keep it. If the
  rule-breakers beat their projections by more than the rest do, that penalty is too big,
  and vice versa. The by-player table does the same for lineups with and without each player.

Usage: python compare_lineups.py [projections.csv] [actual.csv] [min_poss]
"""
import csv
import json
import math
import os
import random
import sys

SE_CONST = 160.0  # per-100 net rating standard error ~ 160 / sqrt(possessions)
RUNS, SEED = 4000, 714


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


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    proj_csv = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "out", "projections.csv")
    act_csv = sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, "data", "actual_lineups_2026-27.csv")
    min_poss = float(sys.argv[3]) if len(sys.argv) > 3 else 25.0

    proj = {r["lineup"]: r for r in csv.DictReader(open(proj_csv, newline="", encoding="utf-8"))}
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
        matched.append({**{k: p[k] for k in ("lineup", "display", "rank", "projection", "talent", "fit", "jobs_covered", "missing")},
                        "min": a["min"], "poss": poss, "actual_net": net, "error": round(net - pr, 1),
                        "se": round(se, 1), "z": round((net - pr) / se, 2),
                        **{k: p[k] for k in p if k.startswith("fit_")}})

    out = os.path.join(here, "out", "comparison.csv")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if matched:
        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(matched[0].keys()))
            w.writeheader()
            w.writerows(sorted(matched, key=lambda r: -r["poss"]))

    use = [m for m in matched if m["poss"] >= min_poss]
    print(f"Possessions covered by modeled lineups: {total_poss - unmodeled_poss:.0f} of {total_poss:.0f}")
    print(f"Lineups matched: {len(matched)}; with >= {min_poss:.0f} possessions: {len(use)}")
    if len(use) < 5:
        print("Too few lineups with enough possessions to judge the model yet.")
        return
    xs = [float(m["projection"]) for m in use]
    ys = [m["actual_net"] for m in use]
    ws = [m["poss"] for m in use]
    r, slope = wcorr(xs, ys, ws)
    bias = sum(w * (y - x) for x, y, w in zip(xs, ys, ws)) / sum(ws)

    # Noise-only error bars (they ignore real lineup-to-lineup differences the model misses,
    # so they are the smallest the uncertainty could be).
    mx = sum(w * x for x, w in zip(xs, ws)) / sum(ws)
    sxx = sum(w * (x - mx) ** 2 for x, w in zip(xs, ws))
    slope_se = SE_CONST * math.sqrt(sxx) / sxx
    bias_se = SE_CONST / math.sqrt(sum(ws))

    # Same lineups, same possessions: what correlation would a perfect model, and a model with
    # no skill at all, produce from chance alone?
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

    print(f"Possession-weighted correlation (projected vs actual): {r:.2f}")
    print(f"  a perfect model would show {perfect[RUNS // 2]:.2f} (80% of runs {perfect[RUNS // 10]:.2f} to "
          f"{perfect[RUNS * 9 // 10]:.2f}); a no-skill model reaches {r:.2f} by chance in {100 * p_noskill:.0f}% of runs")
    print(f"Slope of actual on projected: {slope:.2f} (+-{slope_se:.2f}; 1.0 = projections spread about right)")
    print(f"Average error (actual - projected, possession-weighted): {bias:+.1f} (+-{bias_se:.1f}) per 100")

    def pooled(group):
        sw = sum(m["poss"] for m in group)
        return (sum(m["poss"] * m["error"] for m in group) / sw, SE_CONST / math.sqrt(sw), sw) if sw else (None, None, 0)

    # Pooled checks use every matched lineup (weighting by possessions discounts tiny ones) and
    # compare each group with the rest, so the overall offset (bias) cancels out.
    rules = []
    print("\nBy fit rule: lineups that break it vs lineups that keep it (actual - projected):")
    for rule in [k for k in matched[0] if k.startswith("fit_")]:
        broke = [m for m in matched if float(m[rule]) < 0]
        kept = [m for m in matched if float(m[rule]) >= 0]
        (eb, sb, pb), (ek, sk, _) = pooled(broke), pooled(kept)
        if eb is None or ek is None:
            continue
        diff, dse = eb - ek, math.hypot(sb, sk)
        verdict = ("within noise, keep" if abs(diff) < 2 * dse
                   else "penalty too big" if diff > 0 else "penalty too small")
        rules.append({"rule": rule[4:], "lineups": len(broke), "poss": round(pb), "avg_error": round(eb, 1),
                      "rest_error": round(ek, 1), "diff": round(diff, 1), "diff_se": round(dse, 1), "verdict": verdict})
        print(f"  {rule[4:]:9s} {len(broke):3d} lineups, {pb:5.0f} poss: {eb:+.1f} vs {ek:+.1f} for the rest,"
              f" gap {diff:+.1f} (+-{dse:.1f}) -> {verdict}")

    players_out = []
    for name in sorted({x for m in matched for x in m["lineup"].split("|")}):
        on = [m for m in matched if name in m["lineup"].split("|")]
        off = [m for m in matched if name not in m["lineup"].split("|")]
        (eo, so, po), (ef, sf, _) = pooled(on), pooled(off)
        if eo is None or ef is None:
            continue
        diff, dse = eo - ef, math.hypot(so, sf)
        verdict = ("within noise" if abs(diff) < 2 * dse
                   else "model underrates him" if diff > 0 else "model overrates him")
        players_out.append({"player": "Dončić" if name == "Doncic" else name, "short": name, "lineups": len(on),
                            "poss": round(po), "on_error": round(eo, 1), "off_error": round(ef, 1),
                            "diff": round(diff, 1), "diff_se": round(dse, 1), "verdict": verdict})
    players_out.sort(key=lambda r: -r["diff"])
    print("\nBy player: lineups with him vs without him (lineups overlap and 10 players are tested,"
          " so treat a flag as a lead, not proof):")
    for pr in players_out:
        print(f"  {pr['short']:15s} {pr['poss']:5d} poss: {pr['on_error']:+.1f} vs {pr['off_error']:+.1f},"
              f" gap {pr['diff']:+.1f} (+-{pr['diff_se']:.1f}) -> {pr['verdict']}")
    print("\nBiggest surprises (|z| > 2):")
    for m in sorted(use, key=lambda m: -abs(m["z"])):
        if abs(m["z"]) >= 1.995:
            print(f"  {m['lineup']}: projected {m['projection']}, actual {m['actual_net']:+.1f}"
                  f" over {m['poss']:.0f} poss (z {m['z']:+.1f})")
    print(f"\nDetails -> {out}")

    code = open(os.path.abspath(__file__), encoding="utf-8").read()
    meta = [{"label": "compare_lineups.py", "value": code, "type": "code", "lang": "python"},
            {"label": "Input", "value": f"{os.path.basename(proj_csv)} (lineup_fit.py) and {os.path.basename(act_csv)} "
             "(pull_lineups.py: NBA.com TeamDashLineups, Lakers, 5-man, Advanced, Totals, Regular Season)"}]
    summary = {"lineups_matched": len(matched), "matched_poss": round(total_poss - unmodeled_poss),
               "total_poss": round(total_poss), "min_poss": round(min_poss), "n_used": len(use),
               "r": round(r, 2), "r_perfect_median": round(perfect[RUNS // 2], 2),
               "r_perfect_low": round(perfect[RUNS // 10], 2), "r_perfect_high": round(perfect[RUNS * 9 // 10], 2),
               "p_noskill": round(100 * p_noskill), "p_perfect": round(100 * p_perfect),
               "slope": round(slope, 2), "slope_se": round(slope_se, 2), "bias": round(bias, 1), "bias_se": round(bias_se, 1)}
    rows = [{k: m[k] for k in ("lineup", "display", "rank", "missing", "min", "poss", "actual_net", "error", "se", "z")}
            | {"projection": float(m["projection"]), "rank": int(m["rank"]), "min": float(m["min"])}
            for m in sorted(matched, key=lambda m: -m["poss"])]
    for name, data in (("actuals", rows), ("actuals_summary", [summary]), ("rules", rules),
                       ("player_errors", players_out)):
        json.dump({"rows": data, "meta": meta}, open(os.path.join(here, "out", f"{name}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
