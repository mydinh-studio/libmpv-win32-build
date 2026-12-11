<#
run_churn_proof.ps1 -Exe <app.exe> -Label <name> -Attempts 3 -Minutes 3 -OutDir <dir>

Starts the app, waits for its window, walks it with uia_walker.exe (native
UI Automation and MSAA; the managed System.Windows.Automation client never
reaches Flutter's semantics tree), and records whether it crashed. After a crash, the Application Error event (id
1000) names the faulting module and offset. Writes <OutDir>\<Label>.json.
#>
param(
  [Parameter(Mandatory = $true)][string]$Exe,
  [Parameter(Mandatory = $true)][string]$Label,
  [int]$Attempts = 3,
  [double]$Minutes = 3,
  [Parameter(Mandatory = $true)][string]$OutDir,
  [Parameter(Mandatory = $true)][string]$Walker
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$results = @()
for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
  $since = Get-Date
  $proc = Start-Process -FilePath $Exe -PassThru
  $waited = 0
  while ($proc.MainWindowHandle -eq [IntPtr]::Zero -and $waited -lt 60) {
    Start-Sleep -Milliseconds 500; $waited += 0.5; $proc.Refresh()
  }
  if ($proc.MainWindowHandle -eq [IntPtr]::Zero) { throw "$Label attempt ${attempt}: no window after 60 s" }
  Start-Sleep -Seconds 2
  $log = Join-Path $OutDir "$Label-$attempt.log"
  & $Walker $proc.Id ([int]($Minutes * 60)) $log | Out-Host
  if ($LASTEXITCODE -ne 0) { throw "$Label attempt ${attempt}: walker setup failed: $(Get-Content $log -Raw)" }
  $proc.Refresh()
  $crashed = $proc.HasExited
  if (-not $crashed) { Stop-Process -Id $proc.Id -Force; Start-Sleep -Seconds 1 }
  $fault = $null
  if ($crashed) {
    Start-Sleep -Seconds 5
    $event = Get-WinEvent -FilterHashtable @{ LogName = 'Application'; Id = 1000; StartTime = $since } -ErrorAction SilentlyContinue |
      Where-Object { $_.Message -match [regex]::Escape([IO.Path]::GetFileName($Exe)) } | Select-Object -First 1
    if ($event) {
      $p = $event.Properties
      # Application Error 1000: [3] module, [6] exception code, [7] fault offset
      $fault = @{ module = "$($p[3].Value)"; code = "$($p[6].Value)"; offset = "$($p[7].Value)" }
    }
  }
  $resultLine = (Get-Content $log | Where-Object { $_ -match 'RESULT' } | Select-Object -Last 1)
  $results += [ordered]@{ attempt = $attempt; crashed = $crashed; result = "$resultLine"; fault = $fault }
  Write-Output "$Label attempt ${attempt}: crashed=$crashed fault=$($fault | ConvertTo-Json -Compress)"
}
$summary = [ordered]@{ label = $Label; exe = $Exe; attempts = $results; crashes = @($results | Where-Object { $_.crashed }).Count }
$summary | ConvertTo-Json -Depth 5 | Set-Content -Path (Join-Path $OutDir "$Label.json")
Write-Output "$Label crashes=$($summary.crashes) of $Attempts"
