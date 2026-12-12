<#
Weekly lineup pull for the tracker's Lineup lab: every team's five-man lineups from NBA.com, then publishes
data\lineups to GitHub with tools\nba\publish.py. stats.nba.com does not answer GitHub's machines, so this one
step runs on the PC even while the GitHub job writes everything else (data_writer "cloud").

  -Schedule   create or update the weekly Windows scheduled task 'Lakers tracker - lineups', then stop
  -Day/-Time  when the weekly task runs (default Monday 09:50, local time; follows daylight saving)
  -Remove     delete the weekly task
  -From       first game date to include, YYYY-MM-DD (default: the cut date already in data\lineups\manifest.json)
  -Season     default 2026-27
  -NoPush     pull only; do not publish

Needs the PC on, signed in (a locked screen is fine) and online. If it is off or asleep at that time, the task
starts as soon as the PC is back on. Runs on battery too. Output of the last run: tools\nba\lineup_fit\last_lineups.log

Examples:
  powershell -ExecutionPolicy Bypass -File $HOME\nba-tracker\tools\nba\lineup_fit\run_lineups.ps1 -Schedule
  Start-ScheduledTask -TaskName 'Lakers tracker - lineups'      (one run now, the way the schedule runs it)
#>
param([switch]$Schedule, [string]$Day = 'Monday', [string]$Time = '09:50', [switch]$Remove,
      [string]$From, [string]$Season = '2026-27', [switch]$NoPush)

# Native tools (git, python) report through exit codes, checked after each call.
$ErrorActionPreference = 'Continue'
$Here = $PSScriptRoot
$Nba = (Resolve-Path (Join-Path $Here '..')).Path
$Repo = (Resolve-Path (Join-Path $Here '..\..\..')).Path
$TaskName = 'Lakers tracker - lineups'

if ($Remove) {
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed the scheduled task '$TaskName'."
  } else { Write-Host "There is no scheduled task named '$TaskName'." }
  exit 0
}

if ($Schedule) {
  $TaskArgs = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + (Join-Path $Here 'run_lineups.ps1') + '"'
  if ($NoPush) { $TaskArgs += ' -NoPush' }
  $Action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $TaskArgs -WorkingDirectory $Repo
  $Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $Time
  # A start time without a UTC offset is read as local time, so the task follows daylight saving (as in schedule_task.ps1)
  $Trigger.StartBoundary = (Get-Date $Time).ToString('s')
  # Laptop-friendly: run a missed week as soon as the PC is back on, on battery too
  $Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
  Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Description "Pulls every team's five-man lineups from NBA.com for the Lineup lab and pushes them to GitHub." -Force | Out-Null
  Write-Host "Scheduled '$TaskName' every $Day at $Time (local time; follows daylight saving; runs hidden)."
  Write-Host "Run it once now:  Start-ScheduledTask -TaskName '$TaskName'"
  Write-Host "Last result:      Get-ScheduledTaskInfo -TaskName '$TaskName'   (output: tools\nba\lineup_fit\last_lineups.log)"
  exit 0
}

Start-Transcript -Path (Join-Path $Here 'last_lineups.log') | Out-Null
function Stop-Run([string]$Message) {
  Write-Host "STOPPED: $Message" -ForegroundColor Red
  Stop-Transcript | Out-Null
  exit 1
}
function Step([string]$Text) { Write-Host ''; Write-Host "== $Text" -ForegroundColor Cyan }
# A PC that just woke up can take a minute or two to get back online: wait up to 10 minutes for GitHub
function Wait-GitHub([int]$Minutes = 10) {
  $until = (Get-Date).AddMinutes($Minutes)
  while ($true) {
    try { [void][System.Net.Dns]::GetHostAddresses('github.com'); return $true } catch { }
    if ((Get-Date) -ge $until) { return $false }
    Write-Host 'No network yet (github.com not found); trying again in 30 seconds.'
    Start-Sleep -Seconds 30
  }
}

Set-Location $Repo
Step "Updating the repository ($Repo)"
# A run interrupted mid-rebase leaves the folder unable to pull: undo it first
if ((Test-Path (Join-Path $Repo '.git\rebase-merge')) -or (Test-Path (Join-Path $Repo '.git\rebase-apply'))) { git rebase --abort }
$Online = Wait-GitHub
git pull --ff-only
if ($LASTEXITCODE -ne 0) {
  if (-not $Online) { Stop-Run 'No network: github.com could not be reached for 10 minutes. The next run tries again.' }
  Stop-Run 'git pull failed (the message above says why). If it mentions local changes, commit or discard them in this folder, then run again.'
}

$Py = Join-Path $Nba '.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { Stop-Run 'The Python environment (tools\nba\.venv) is missing. Run tools\nba\run_update.ps1 once to set it up, then run this again.' }
& $Py -c 'import nba_api' 2>$null
if ($LASTEXITCODE -ne 0) {
  Step 'Installing nba_api'
  # As in run_update.ps1: nba_api without pandas, which Windows Smart App Control can block
  & $Py -m pip install --quiet --disable-pip-version-check -r (Join-Path $Nba 'requirements.txt')
  & $Py -m pip install --quiet --disable-pip-version-check --no-deps 'nba_api==1.12.0'
  if ($LASTEXITCODE -ne 0) { Stop-Run 'Installing nba_api failed (see the messages above).' }
}

if (-not $From) {
  $Manifest = Join-Path $Repo 'data\lineups\manifest.json'
  if (Test-Path $Manifest) { $From = (Get-Content $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json).cut }
  if (-not $From) { Stop-Run 'No cut date on file: run with -From YYYY-MM-DD (the day after the last game the projections should use).' }
}
Step "Pulling every team's lineups from NBA.com, games from $From on (about a minute)"
& $Py (Join-Path $Here 'pull_lineups.py') $Season --all-teams --from $From
if ($LASTEXITCODE -eq 2) { Stop-Run 'No team came back from NBA.com, so nothing was published. The next run tries again.' }
if ($LASTEXITCODE -ne 0) { Stop-Run "pull_lineups.py ended with code $LASTEXITCODE (see the messages above)." }

if (-not $NoPush) {
  Step 'Publishing to GitHub'
  if (Get-Command gh -ErrorAction SilentlyContinue) { gh auth setup-git 2>$null | Out-Null }
  # The shared publish step: one publish at a time, undoes a half-done rebase, retries a refused push, logs failures
  & $Py (Join-Path $Nba 'publish.py') --message ('Lineup results, weekly pull ' + (Get-Date -Format 'yyyy-MM-dd')) data/lineups
  if ($LASTEXITCODE -ne 0) { Stop-Run 'Publishing failed; details in tools\nba\git_failures.log. The next run tries again.' }
  Write-Host 'The Lineup lab picks up the new results in a minute or two: https://stots714.github.io/lakers-tracker/' -ForegroundColor Green
}
Stop-Transcript | Out-Null
exit 0
