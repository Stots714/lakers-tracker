"""Pull the Lakers' actual 5-man lineup results from NBA.com via nba_api (pandas-free).

Run on the PC where nba_api works (stats.nba.com blocks cloud IPs). Writes one CSV per window
with one row per lineup: player shorts, minutes, possessions, offensive/defensive/net rating.

Usage:
  python pull_lineups.py 2026-27                      season so far -> data/actual_lineups_2026-27.csv
  python pull_lineups.py 2026-27 --all-teams --from 2026-12-07
                                                      every team, games from the date on, for the tracker's
                                                      Lineup lab -> <repo>/data/lineups/ (+ manifest.json)
  python pull_lineups.py 2026-27 --split 2026-12-07   season so far, plus games before and from the date:
                                                      ..._through-2026-12-06.csv and ..._from-2026-12-07.csv
  python pull_lineups.py 2026-27 --from 2026-12-07    one window (also --to; dates are YYYY-MM-DD)

The split date should be the day after the last game in data/players_2026-27.csv, so the
"from" window holds only games the projections never saw.
"""
import argparse
import csv
import datetime as dt
import json
import os
import time
import unicodedata

from nba_api.stats.endpoints import teamdashlineups

LAKERS_TEAM_ID = 1610612747
# Last name on NBA.com (accents removed, lower case) -> short name used in players_2026-27.csv
SHORTS = {
    "doncic": "Doncic", "reaves": "Reaves", "kessler": "Kessler", "grimes": "Grimes",
    "laravia": "LaRavia", "thybulle": "Thybulle", "williams": "Williams",
    "mamukelashvili": "Mamukelashvili", "sexton": "Sexton", "vanderbilt": "Vanderbilt",
}


def plain(s):
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)).lower()


def to_shorts(group_name):
    """'L. Doncic - A. Reaves - ...' -> (['Doncic', 'Reaves', ...], [unmatched names])"""
    shorts, other = [], []
    for part in group_name.split(" - "):
        last = plain(part.split(". ", 1)[-1]).replace(" jr.", "").replace(" ", "")
        (shorts if last in SHORTS else other).append(SHORTS.get(last, part.strip()))
    return shorts, other


def result_set(payload, name):
    for rs in payload.get("resultSets", []):
        if rs.get("name") == name:
            return [dict(zip(rs["headers"], row)) for row in rs["rowSet"]]
    raise KeyError(f"result set {name!r} not found; got {[r.get('name') for r in payload.get('resultSets', [])]}")


def nba_date(iso):
    """YYYY-MM-DD -> MM/DD/YYYY, the form stats.nba.com takes for DateFrom/DateTo."""
    return dt.date.fromisoformat(iso).strftime("%m/%d/%Y")


def pull(season, date_from=None, date_to=None, team_id=LAKERS_TEAM_ID):
    ep = teamdashlineups.TeamDashLineups(
        team_id=team_id, group_quantity=5, season=season,
        season_type_all_star="Regular Season", measure_type_detailed_defense="Advanced",
        per_mode_detailed="Totals",
        date_from_nullable=nba_date(date_from) if date_from else "",
        date_to_nullable=nba_date(date_to) if date_to else "",
        timeout=60)
    return result_set(ep.get_dict(), "Lineups")


def write(rows, out_csv):
    os.makedirs(os.path.dirname(out_csv), exist_ok=True)
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["lineup", "unmodeled_players", "group_name", "gp", "min", "poss",
                    "off_rating", "def_rating", "net_rating"])
        for r in rows:
            shorts, other = to_shorts(r["GROUP_NAME"])
            w.writerow(["|".join(sorted(shorts)) if not other else "",
                        "|".join(other), r["GROUP_NAME"], r.get("GP"), r.get("MIN"), r.get("POSS"),
                        r.get("OFF_RATING"), r.get("DEF_RATING"), r.get("NET_RATING")])
    minutes = sum(float(r.get("MIN") or 0) for r in rows)
    print(f"{len(rows)} lineups, {minutes:.0f} minutes (about {minutes / 48:.1f} games) -> {out_csv}")
    return minutes


def pull_all(season, date_from):
    """Every team's 5-man lineups from date_from on, written for the tracker page (data/lineups/), whole files only."""
    from nba_api.stats.static import teams as static_teams
    repo = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
    out_dir = os.path.join(repo, "data", "lineups")
    os.makedirs(out_dir, exist_ok=True)
    # Keep last run's file for a team that fails this time (same cut date only), so the page still has it
    files, failed = {}, []
    try:
        old = json.load(open(os.path.join(out_dir, "manifest.json"), encoding="utf-8"))
        if old.get("cut") == date_from:
            files = {k: v for k, v in (old.get("teams") or {}).items() if os.path.exists(os.path.join(out_dir, v))}
    except (OSError, ValueError):
        pass
    written = 0
    for i, t in enumerate(sorted(static_teams.get_teams(), key=lambda t: t["abbreviation"])):
        abbr = t["abbreviation"]
        if i:
            time.sleep(1.5)  # be polite to stats.nba.com
        rows = None
        for attempt in range(3):
            try:
                rows = pull(season, date_from, None, team_id=t["id"])
                break
            except Exception as e:  # a timeout or refusal: wait and try again, then move on
                if attempt == 2:
                    failed.append(f"{abbr}: {type(e).__name__}")
                else:
                    time.sleep(5)
        if rows is None:
            continue
        name = f"lineups5_{abbr}_from-{date_from}.csv"
        path, tmp = os.path.join(out_dir, name), os.path.join(out_dir, name + ".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["group_id", "group_name", "gp", "min", "poss", "off_rating", "def_rating", "net_rating"])
            for r in rows:
                w.writerow([r.get("GROUP_ID"), r.get("GROUP_NAME"), r.get("GP"), r.get("MIN"), r.get("POSS"),
                            r.get("OFF_RATING"), r.get("DEF_RATING"), r.get("NET_RATING")])
        os.replace(tmp, path)
        files[abbr] = name
        written += 1
        print(f"{abbr}: {len(rows)} lineups")
    manifest = {"cut": date_from, "season": season, "pulled": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "source": "stats.nba.com TeamDashLineups (5-man, Advanced, Totals, Regular Season), via nba_api on the PC",
                "teams": files, "failed": failed}
    tmp = os.path.join(out_dir, "manifest.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    os.replace(tmp, os.path.join(out_dir, "manifest.json"))
    print(f"{written} teams written to {out_dir}" + (f"; failed, last week's file kept where there is one: {', '.join(failed)}" if failed else ""))
    return written


def main():
    ap = argparse.ArgumentParser(description="Pull the Lakers' 5-man lineup results from NBA.com.")
    ap.add_argument("season", nargs="?", default="2026-27")
    ap.add_argument("--from", dest="date_from", help="first game date, YYYY-MM-DD")
    ap.add_argument("--to", dest="date_to", help="last game date, YYYY-MM-DD")
    ap.add_argument("--split", help="YYYY-MM-DD: write the season, games before this date, and games from it")
    ap.add_argument("--out", help="output CSV (single window only)")
    ap.add_argument("--all-teams", action="store_true", help="every team from --from on, into the tracker's data/lineups/")
    a = ap.parse_args()
    if a.all_teams:
        if not a.date_from:
            raise SystemExit("--all-teams needs --from YYYY-MM-DD (the day after the last game the projections should use)")
        raise SystemExit(0 if pull_all(a.season, a.date_from) else 2)  # 2: no team came back, nothing to publish
    data = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    base = f"actual_lineups_{a.season}"

    if a.split:
        cut = dt.date.fromisoformat(a.split)
        last = (cut - dt.timedelta(days=1)).isoformat()
        jobs = [(None, None, os.path.join(data, f"{base}.csv")),
                (None, last, os.path.join(data, f"{base}_through-{last}.csv")),
                (a.split, None, os.path.join(data, f"{base}_from-{a.split}.csv"))]
    else:
        name = base + (f"_from-{a.date_from}" if a.date_from else "") + (f"_through-{a.date_to}" if a.date_to else "")
        jobs = [(a.date_from, a.date_to, a.out or os.path.join(data, f"{name}.csv"))]

    minutes = []
    for i, (date_from, date_to, out_csv) in enumerate(jobs):
        if i:
            time.sleep(2)  # be polite to stats.nba.com
        minutes.append(write(pull(a.season, date_from, date_to), out_csv))
    if a.split:
        season_min, before_min, after_min = minutes
        if abs(before_min + after_min - season_min) > 0.02 * season_min:
            print(f"WARNING: the two windows add up to {before_min + after_min:.0f} minutes, not {season_min:.0f}."
                  " The date filter may not have worked; send this output before trusting the split.")
        else:
            print("Check passed: the two windows add up to the season.")


if __name__ == "__main__":
    main()
