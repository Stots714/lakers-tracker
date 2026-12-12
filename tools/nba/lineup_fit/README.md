# Lakers lineup fit model (v6)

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
| `run_lineups.ps1` | Weekly runner for the Lineup lab: pulls every team's lineups and publishes `data/lineups/`; `-Schedule` sets up the weekly task. |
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

## Lineup lab: weekly lineup pull for every team

The tracker page's Lineup lab computes its projections in the browser for all 30 teams. Its
"How the projections are doing" check needs real lineup results, which only stats.nba.com has
and which GitHub's machines cannot reach, so they are pulled on the PC once a week. By hand:

```powershell
$repo = "$HOME\nba-tracker"
& "$repo\tools\nba\.venv\Scripts\Activate.ps1"
cd "$repo\tools\nba\lineup_fit"
python pull_lineups.py 2026-27 --all-teams --from 2026-12-07
cd $repo
git add data/lineups
git commit -m "Lineup results, weekly pull"
git pull --rebase
git push
```

**Runs by itself every week (recommended).** `run_lineups.ps1` does the pull and publishes with
`tools/nba/publish.py` (the same safe commit-and-push step the other PC jobs use). Set it up once:

```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\nba-tracker\tools\nba\lineup_fit\run_lineups.ps1" -Schedule
Start-ScheduledTask -TaskName 'Lakers tracker - lineups'     # one run now, to check it
Get-ScheduledTaskInfo -TaskName 'Lakers tracker - lineups'    # LastTaskResult 0 = worked
```

It runs every Monday at 09:50 (change with `-Day Sunday -Time 10:30`), hidden, and keeps the cut
date already in `data/lineups/manifest.json`. Output of the last run: `last_lineups.log` in this
folder. Remove it with `-Remove`. A team NBA.com does not answer keeps last week's file.

It writes `data/lineups/lineups5_<TEAM>_from-<date>.csv` for every team and
`data/lineups/manifest.json` (cut date, when pulled, any team that failed), about one request
every 1.5 seconds. Keep `--from` fixed so the check stays on games the projections never saw;
the page rebuilds its projections from games before that date.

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
