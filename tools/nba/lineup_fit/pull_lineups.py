"""Pull the Lakers' actual 5-man lineup results from NBA.com via nba_api (pandas-free).

Run on the PC where nba_api already works for the tracker (stats.nba.com blocks cloud IPs).
Writes data/actual_lineups_<season>.csv with one row per lineup: player shorts, minutes,
possessions, offensive/defensive/net rating.

Usage: python pull_lineups.py [season] [out_csv]
       python pull_lineups.py 2026-27
"""
import csv
import os
import sys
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


def main():
    season = sys.argv[1] if len(sys.argv) > 1 else "2026-27"
    here = os.path.dirname(os.path.abspath(__file__))
    out_csv = sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, "data", f"actual_lineups_{season}.csv")

    ep = teamdashlineups.TeamDashLineups(
        team_id=LAKERS_TEAM_ID, group_quantity=5, season=season,
        season_type_all_star="Regular Season", measure_type_detailed_defense="Advanced",
        per_mode_detailed="Totals", timeout=60)
    rows = result_set(ep.get_dict(), "Lineups")
    time.sleep(1)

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
    print(f"{len(rows)} lineups -> {out_csv}")


if __name__ == "__main__":
    main()
