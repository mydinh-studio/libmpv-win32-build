<#
uia_stress.ps1 -ProcessId <pid> [-Minutes 10] [-MaxDepth 12] [-Log <path>]

Walks a Flutter window's UI Automation tree over and over, the way a screen
reader or another accessibility client does, until the process exits or the
time runs out. Every walk asks each element for its children
(RawViewWalker: FirstChild / NextSibling), which reaches the engine's
FlutterPlatformNodeDelegate::ChildAtIndex. Elements that vanish mid-walk are
expected and only counted.

Writes one summary line per 30 s and a final result line:
  RESULT crashed=<bool> seconds=<n> walks=<n> elements=<n> vanished=<n>
Reads only; it never clicks, types or changes the window.
#>
param(
  [Parameter(Mandatory = $true)][int]$ProcessId,
  [double]$Minutes = 10,
  [int]$MaxDepth = 12,
  [string]$Log = ''
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

function Say([string]$line) {
  $stamped = '{0:HH:mm:ss.fff} {1}' -f (Get-Date), $line
  Write-Output $stamped
  if ($Log) { Add-Content -Path $Log -Value $stamped }
}

$proc = Get-Process -Id $ProcessId
$hwnd = $proc.MainWindowHandle
if ($hwnd -eq [IntPtr]::Zero) { throw "process $ProcessId has no main window (is it hidden in the tray?)" }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
$walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
Say "start pid=$ProcessId window='$($root.Current.Name)' minutes=$Minutes depth=$MaxDepth"

$script:elements = 0
$script:vanished = 0
function Walk($element, [int]$depth) {
  if ($depth -gt $MaxDepth) { return }
  try { $child = $walker.GetFirstChild($element) }
  catch { $script:vanished++; return }
  while ($null -ne $child) {
    $script:elements++
    try { $null = $child.Current.Name } catch { $script:vanished++ }
    Walk $child ($depth + 1)
    try { $child = $walker.GetNextSibling($child) }
    catch { $script:vanished++; break }
  }
}

$start = Get-Date
$deadline = $start.AddMinutes($Minutes)
$walks = 0
$nextReport = $start.AddSeconds(30)
$crashed = $false
while ((Get-Date) -lt $deadline) {
  $proc.Refresh()
  if ($proc.HasExited) { $crashed = $true; break }
  try { Walk $root 0 } catch { $script:vanished++ }
  $walks++
  if ((Get-Date) -ge $nextReport) {
    Say "walks=$walks elements=$($script:elements) vanished=$($script:vanished)"
    $nextReport = (Get-Date).AddSeconds(30)
  }
}
$proc.Refresh()
if ($proc.HasExited) { $crashed = $true }
$seconds = [int]((Get-Date) - $start).TotalSeconds
$exit = if ($crashed) { try { $proc.ExitCode } catch { 'unknown' } } else { '' }
Say "RESULT crashed=$crashed exitCode=$exit seconds=$seconds walks=$walks elements=$($script:elements) vanished=$($script:vanished)"
