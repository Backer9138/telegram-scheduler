# Add targeted Inbound BLOCK rules for TelegramScheduler executables.
#
# This script does not disable Windows Firewall and does not change any global
# notification settings. The scheduler itself needs no network access, so an
# explicit inbound block rule silences the Windows Firewall prompt for these
# executables while keeping the firewall enabled.
#
# Run in an elevated PowerShell window (right-click -> Run as administrator).
# Use -WhatIf to preview without creating or removing rules.
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
  [string]$DistDir = '',
  [switch]$Remove
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $DistDir) {
  if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'TelegramScheduler.exe')) {
    $DistDir = $PSScriptRoot
  } else {
    $DistDir = Join-Path $repoRoot 'dist\TelegramScheduler'
  }
}
$DistDir = [System.IO.Path]::GetFullPath($DistDir)
$guiExe = Join-Path $DistDir 'TelegramScheduler.exe'
$cliExe = Join-Path $DistDir 'cli\TelegramSchedulerCLI.exe'
$ruleGui = 'TelegramScheduler Inbound Block (GUI)'
$ruleCli = 'TelegramScheduler Inbound Block (CLI)'

function Test-Administrator {
  $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
  $principal = New-Object Security.Principal.WindowsPrincipal($identity)
  return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if ($Remove) {
  $existing = @(Get-NetFirewallRule -ErrorAction SilentlyContinue |
    Where-Object { $_.DisplayName -like 'TelegramScheduler Inbound Block*' })
  if ($existing.Count -eq 0) {
    Write-Host 'No TelegramScheduler Inbound Block rules were found.'
    exit 0
  }
  if (-not $WhatIfPreference -and -not (Test-Administrator)) {
    throw 'Administrator rights are required. Right-click PowerShell and choose Run as administrator.'
  }
  if ($PSCmdlet.ShouldProcess('TelegramScheduler Inbound Block rules', 'Remove')) {
    $existing | Remove-NetFirewallRule
  }
  Write-Host 'Removed TelegramScheduler Inbound Block rules.'
  exit 0
}

if (-not (Test-Path -LiteralPath $guiExe)) {
  throw "GUI executable not found: $guiExe"
}
if (-not (Test-Path -LiteralPath $cliExe)) {
  throw "CLI executable not found: $cliExe"
}
if (-not $WhatIfPreference -and -not (Test-Administrator)) {
  throw 'Administrator rights are required. Right-click PowerShell and choose Run as administrator.'
}

$existing = @(Get-NetFirewallRule -ErrorAction SilentlyContinue |
  Where-Object { $_.DisplayName -like 'TelegramScheduler Inbound Block*' })
if ($existing.Count -gt 0) {
  if ($PSCmdlet.ShouldProcess('Existing TelegramScheduler Inbound Block rules', 'Replace')) {
    $existing | Remove-NetFirewallRule
  }
}

$rules = @(
  @{ DisplayName = $ruleGui; Program = $guiExe },
  @{ DisplayName = $ruleCli; Program = $cliExe }
)
foreach ($rule in $rules) {
  if ($PSCmdlet.ShouldProcess($rule.DisplayName, "Create Inbound Block rule for $($rule.Program)")) {
    New-NetFirewallRule -DisplayName $rule.DisplayName `
      -Description 'TelegramScheduler requires no network access; block inbound connections silently.' `
      -Direction Inbound -Action Block -Enabled True -Profile Any -Protocol Any `
      -Program $rule.Program | Out-Null
  }
}
Write-Host 'Created TelegramScheduler Inbound Block rules.'
Write-Host "GUI: $guiExe"
Write-Host "CLI: $cliExe"
