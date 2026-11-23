# Readies a Windows PC to host the broker, InfluxDB, Grafana and the server
# for the 72 h run: it never sleeps or hibernates while plugged in, closing
# the lid does nothing, and the node can find this PC by name and reach the broker on TCP 8883.
#
# Run once, in PowerShell opened with "Run as administrator", from the repo root:
#   powershell -ExecutionPolicy Bypass -File infra\prep-windows-run-machine.ps1
# Undo after the run with -Undo, which puts back Windows' own defaults
# (sleep after 30 min, hibernate off, lid sleeps) and removes the two firewall rules.
#
# It does not pause Windows Update (Settings > Windows Update > Pause updates
# does that) or sign in by itself after a reboot; see infra/README.md,
# "The 72 h run machine".
param([switch]$Undo)

$ErrorActionPreference = 'Stop'

$admin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  Write-Error 'prep: run this in PowerShell opened with "Run as administrator"'
}

$ruleName = 'heimdall broker (MQTT over TLS, 8883)'
$mdnsRuleName = 'heimdall mDNS (UDP 5353), so the node finds this PC by name'

if ($Undo) {
  powercfg /change standby-timeout-ac 30
  powercfg /change hibernate-timeout-ac 0
  powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 1
  powercfg /setactive SCHEME_CURRENT
  Remove-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
  Remove-NetFirewallRule -DisplayName $mdnsRuleName -ErrorAction SilentlyContinue
  Write-Output 'prep: undone; sleep after 30 min on power, lid sleeps, firewall rules removed'
  exit 0
}

# Never sleep or hibernate on mains power. The screen may still turn off.
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
# Lid closed on mains power: do nothing (0), instead of sleep.
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
powercfg /setactive SCHEME_CURRENT

# Let the node reach the broker on any network profile: a campus network
# usually comes up as Public, where Windows blocks inbound connections.
if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
  New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP `
    -LocalPort 8883 -Action Allow -Profile Any | Out-Null
}
# The node looks this PC up by its .local name (mDNS), which Windows answers
# on UDP 5353; Public networks block that by default too.
if (-not (Get-NetFirewallRule -DisplayName $mdnsRuleName -ErrorAction SilentlyContinue)) {
  New-NetFirewallRule -DisplayName $mdnsRuleName -Direction Inbound -Protocol UDP `
    -LocalPort 5353 -Action Allow -Profile Any | Out-Null
}

Write-Output 'prep: no sleep or hibernate on power, lid does nothing, inbound TCP 8883 and UDP 5353 allowed'
Write-Output 'prep: keep the PC plugged in for the whole run'
