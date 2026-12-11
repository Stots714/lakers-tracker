# Lakers lineup fit model (v3)

Scores every 5-man combination of the Lakers' 10-player rotation, simulates the West
race with Kessler out, and compares the projections with lineups that actually played.
Pure Python standard library, except `pull_lineups.py`, which needs `nba_api` (already
used by the tracker).

## Files

| File | What it does |
|---|---|
| `lineup_fit.py` | Builds the projections from `data/players_2026-27.csv` and `data/starts_2026-27.csv`. Writes `out/projections.csv` plus the JSON files the dashboard reads, including `out/assumptions.json` (pace and spreads for the whole-game odds). |
| `season_sim.py` | Plays out the West's remaining games 20,000 times from `data/west_standings_2026-12-10.csv`, with Kessler out 0-59 games at three value estimates. Writes `out/injury.json`. |
| `pull_lineups.py` | Pulls the Lakers' real 5-man lineups (minutes, possessions, net rating) from NBA.com into `data/actual_lineups_<season>.csv`. Run it on the PC, since stats.nba.com blocks cloud IPs. |
| `compare_lineups.py` | Matches projections to the real lineups. Reports correlation (with what a perfect and a no-skill model would show by chance on the same lineups), slope, average miss, the biggest surprises, and two pooled checks that compare each group with the rest: lineups breaking each fit rule, and lineups with each player. Writes `out/comparison.csv` and the dashboard files `out/actuals.json`, `out/actuals_summary.json`, `out/rules.json` and `out/player_errors.json`. |
| `data/` | Inputs read from Basketball Reference on Dec 10, 2026 (games 1-23). |

## Run (PowerShell, from this folder, with the tracker's .venv active)

```powershell
python lineup_fit.py
python season_sim.py
python pull_lineups.py 2026-27
python compare_lineups.py
```

After a refresh, rerun `pull_lineups.py` and `compare_lineups.py`; the dashboard reads the
four JSON files `compare_lineups.py` writes.

## Read before trusting it

- The fit-rule weights at the top of `lineup_fit.py`, `MODEL_SD`, and the Kessler value
  estimates in `season_sim.py` are judgment calls (Proposed) until `compare_lineups.py`
  has enough possessions to calibrate them.
- A lineup's net rating has a margin of error of about 160 / sqrt(possessions):
  +-16 at 100 possessions, +-7 at 500. Judge the model on pooled results (all lineups
  breaking the same rule), not on single small lineups.
- `pull_lineups.py` follows the nba_api `TeamDashLineups` endpoint (Advanced, Totals) but
  could not be run against NBA.com from the build environment. If a column name differs,
  the error names the result sets it did find.
- To refresh: update `data/players_2026-27.csv` (Basketball Reference advanced + per-game
  rows), `data/starts_2026-27.csv` and the standings file, then rerun.
