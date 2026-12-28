# Shared agent budget, the counterpart of agent-budget.sh. auto-omp.ps1 dot-sources it and provides $StateDir, Test-Live,
# Read-Text and Read-Settings.
#
# The budget is AUTO_AGENT_BUDGET if set, else the number in ~/.config/auto-omp/budget, else 4. Every run records how many
# agents it can use at once (AGENTS= in its .env). A run only starts if the live runs plus the new one fit in the budget.
# A run is live while its psmux session is up and it isn't marked done or failed.

function Get-AgentBudget {
  $file = Join-Path $HOME '.config' 'auto-omp' 'budget'
  if ($env:AUTO_AGENT_BUDGET) { return $env:AUTO_AGENT_BUDGET }
  if (Test-Path -LiteralPath $file) { return (Read-Text $file).Trim() }
  '4'
}

function Get-LiveRuns {
  if (-not (Test-Path -LiteralPath $StateDir)) { return }
  foreach ($file in Get-ChildItem -LiteralPath $StateDir -Filter *.env -File) {
    $name = $file.BaseName; $s = Join-Path $StateDir $name
    if ((Test-Path -LiteralPath "$s.done") -or (Test-Path -LiteralPath "$s.failed") -or -not (Test-Live $name)) { continue }
    $agents = (Read-Settings $file.FullName).AGENTS
    [pscustomobject]@{ Agents = [int]($agents ? $agents : 4); Name = $name }
  }
}

# <agents wanted> <run to ignore, e.g. the one being restarted>
function Test-Budget($want, $skip) {
  $budget = Get-AgentBudget
  if ($budget -notmatch '^[0-9]{1,9}$') {
    [Console]::Error.WriteLine("agent budget: '$budget' is not a number (AUTO_AGENT_BUDGET, or ~/.config/auto-omp/budget)")
    return $false
  }
  $live = @(Get-LiveRuns)
  $used = 0
  foreach ($run in $live) { if ($run.Name -ne $skip) { $used += $run.Agents } }
  if ($used + [int]$want -le [int]$budget) { return $true }
  [Console]::Error.WriteLine("agent budget: $used of $budget agents already in use, and this run needs $want. Live runs:")
  foreach ($run in $live) { [Console]::Error.WriteLine("  $($run.Agents) $($run.Name)") }
  $false
}
