# Lakers lineup fit model (v4)

Scores every 5-man combination of the Lakers' 10-player rotation, simulates the West
race with Kessler out, and compares the projections with lineups that actually played.
Pure Python standard library, except `pull_lineups.py`, which needs `nba_api` (already
used by the tracker).

## Files

| File | What it does |
|---|---|
| `lineup_fit.py` | Builds the projections from `data/players_2026-27.csv` and `data/starts_2026-27.csv`. Writes `out/projections.csv` plus the JSON files the dashboard reads, including `out/assumptions.json` (pace and spreads for the whole-game odds). |
| `season_sim.py` | Plays out the West's remaining games 20,000 times from `data/west_standings_2026-12-10.csv`, with Kessler out 0-59 games at three value estimates. Writes `out/injury.json`. |
| `pull_lineups.py` | Pulls the Lakers' real 5-man lineups (minutes, possessions, net rating) from NBA.com. `--split YYYY-MM-DD` writes three files: the season so far, games before the date, and games from it. Run it on the PC, since stats.nba.com blocks cloud IPs. |
| `compare_lineups.py` | Scores every window it finds in `data/` (season, before, after) separately. Reports correlation (with what a perfect and a no-skill model would show by chance on the same lineups), slope, average miss, the biggest surprises, and two pooled checks that compare each group with the rest: lineups breaking each fit rule, and lineups with each player. Writes `out/comparison.csv` and the dashboard files `out/actuals.json`, `out/actuals_summary.json`, `out/rules.json` and `out/player_errors.json`. |
| `data/` | Inputs read from Basketball Reference on Dec 10, 2026 (games 1-23). |

## Run (PowerShell, from this folder, with the tracker's .venv active)

```powershell
python lineup_fit.py
python season_sim.py
python pull_lineups.py 2026-27 --split 2026-12-07
python compare_lineups.py
```

The split date is the day after the last game in `data/players_2026-27.csv` (Dec 6), so the
"from" file holds only games the projections never saw: the fair test. Keep that date fixed
on every refresh until the player stats are updated; then move it to the day after their
last game. `pull_lineups.py` checks that the two windows add up to the season and warns if
they don't.

## Read before trusting it

- The fit-rule weights at the top of `lineup_fit.py`, `MODEL_SD`, and the Kessler value
  estimates in `season_sim.py` are judgment calls (Proposed) until `compare_lineups.py`
  has enough possessions to calibrate them.
- A lineup's net rating has a margin of error of about 160 / sqrt(possessions):
  +-16 at 100 possessions, +-7 at 500. Judge the model on pooled results (all lineups
  breaking the same rule), not on single small lineups.
- `pull_lineups.py` uses the nba_api `TeamDashLineups` endpoint (Advanced, Totals). The
  date filter (`DateFrom`/`DateTo`) is new in v4 and untested against NBA.com; the
  add-up check after `--split` is there to catch it if NBA.com ignores the dates.
- To refresh: update `data/players_2026-27.csv` (Basketball Reference advanced + per-game
  rows), `data/starts_2026-27.csv` and the standings file, then rerun.
