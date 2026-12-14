<#
.SYNOPSIS
  Prove the packaged app works on its own, outside the build environment.

  * copies the app to a new folder whose path contains spaces
  * hides any system-wide Tesseract and strips PATH to Windows system folders
    (no Python, no uv, no development tools reachable)
  * runs the self-test, converts generated scanned / mixed / rotated PDFs,
    checks the results contain searchable text and the originals are unchanged
  * launches the windowed GUI and checks it starts and finds the bundled OCR engine
#>
param([Parameter(Mandatory = $true)][string]$AppDir)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$TempRoot = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { $env:TEMP }
$Base = Join-Path $TempRoot "smoke test äöü"
Remove-Item -Recurse -Force $Base -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Base | Out-Null
$App = Join-Path $Base "Scan Search App"
Copy-Item -Recurse $AppDir $App
Write-Host "App copied to: $App"

# Hide system-wide Tesseract (installed on the build machine) so only the bundled one can work.
$SysTess = Join-Path $env:ProgramFiles "Tesseract-OCR"
if (Test-Path $SysTess) {
    Rename-Item $SysTess "Tesseract-OCR-hidden-for-smoke-test"
    Write-Host "Hid system Tesseract at $SysTess"
}
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
foreach ($v in @("TESSDATA_PREFIX", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PYTHON")) {
    Remove-Item "Env:$v" -ErrorAction SilentlyContinue
}
$env:SCANSEARCH_DATA_DIR = Join-Path $Base "user data"

$Cli = Join-Path $App "ScanSearch-cli.exe"
function Invoke-App {
    param([string[]]$Arguments)
    Write-Host "`n> ScanSearch-cli $($Arguments -join ' ')"
    $ErrorActionPreference = "Continue"  # stderr output from the app is not an error by itself
    $output = & $Cli @Arguments 2>&1 | Out-String
    Write-Host $output
    if ($LASTEXITCODE -ne 0) { throw "ScanSearch-cli $($Arguments -join ' ') failed (exit $LASTEXITCODE)" }
    return $output
}

$doctor = Invoke-App @("doctor")
if ($doctor -notmatch "bundled=True") { throw "The bundled Tesseract was not used" }

Invoke-App @("selftest") | Out-Null

$In = Join-Path $Base "input documents"
$Out = Join-Path $Base "searchable output"
Invoke-App @("sample", "$In\scanned sample.pdf") | Out-Null
Invoke-App @("sample", "$In\sub folder\mixed sample.pdf", "--kind", "mixed") | Out-Null
Invoke-App @("sample", "$In\rotated sample.pdf", "--kind", "rotated") | Out-Null
Invoke-App @("sample", "$In\typed letter.pdf", "--kind", "digital") | Out-Null
$before = Get-ChildItem -Recurse -File $In | ForEach-Object { (Get-FileHash $_.FullName).Hash }

# Two files at once: exercises worker processes inside the frozen executable.
Invoke-App @("convert", $In, "-o", $Out, "--workers", "2", "--report", "$Base\report.json") | Out-Null

Invoke-App @("text", "$Out\scanned sample.pdf", "--contains", "Riverside Historical Society") | Out-Null
Invoke-App @("text", "$Out\sub folder\mixed sample.pdf", "--contains", "boundary stones were missing") | Out-Null
Invoke-App @("text", "$Out\sub folder\mixed sample.pdf", "--contains", "Exhibit 7") | Out-Null
Invoke-App @("text", "$Out\rotated sample.pdf", "--contains", "county archive") | Out-Null
Invoke-App @("text", "$Out\typed letter.pdf", "--contains", "treasurer reported") | Out-Null

$after = Get-ChildItem -Recurse -File $In | ForEach-Object { (Get-FileHash $_.FullName).Hash }
if (Compare-Object $before $after) { throw "Original documents were modified!" }
Write-Host "Originals unchanged."

$report = Get-Content "$Base\report.json" -Raw | ConvertFrom-Json
foreach ($r in $report) {
    Write-Host ("{0,-20} {1,-20} {2}" -f (Split-Path $r.source -Leaf), $r.status, $r.message)
    if ($r.status -eq "failed") { throw "Conversion failed for $($r.source)" }
}

# --- second run: everything unchanged must be skipped, nothing re-converted ------
$mtimes = Get-ChildItem -Recurse -File $Out | ForEach-Object { $_.LastWriteTimeUtc.Ticks }
Invoke-App @("convert", $In, "-o", $Out, "--report", "$Base\report2.json") | Out-Null
$report2 = Get-Content "$Base\report2.json" -Raw | ConvertFrom-Json
foreach ($r in $report2) {
    if ($r.status -ne "skipped") { throw "Expected 'skipped' on second run, got $($r.status) for $($r.source)" }
}
$mtimes2 = Get-ChildItem -Recurse -File $Out | ForEach-Object { $_.LastWriteTimeUtc.Ticks }
if (Compare-Object $mtimes $mtimes2) { throw "Second run modified output files" }
Write-Host "Second run skipped all $($report2.Count) unchanged files."

# --- a duplicate added later reuses the earlier result -----------------------
Copy-Item "$In\scanned sample.pdf" "$In\copy of scanned sample.pdf"
Invoke-App @("convert", $In, "-o", $Out, "--report", "$Base\report3.json") | Out-Null
$dup = (Get-Content "$Base\report3.json" -Raw | ConvertFrom-Json) | Where-Object { $_.source -like "*copy of scanned*" }
if ($dup.status -ne "duplicate") { throw "Expected duplicate, got $($dup.status)" }
Invoke-App @("text", "$Out\copy of scanned sample.pdf", "--contains", "Riverside") | Out-Null

# --- user profile with non-ASCII characters (e.g. C:\Users\José) -------------
$OldTemp = $env:TEMP
$env:TEMP = Join-Path $Base "Temp José Ñandú"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
Invoke-App @("convert", "$In\scanned sample.pdf", "-o", (Join-Path $Base "output José")) | Out-Null
Invoke-App @("text", (Join-Path $Base "output José\scanned sample.pdf"), "--contains", "Riverside") | Out-Null
$env:TEMP = $OldTemp
$env:TMP = $OldTemp

# --- GUI launch -------------------------------------------------------------
Write-Host "`nLaunching GUI..."
$LogFile = Join-Path $env:SCANSEARCH_DATA_DIR "logs\scansearch.log"
$LinesBefore = (Get-Content $LogFile).Count
$gui = Start-Process -FilePath (Join-Path $App "ScanSearch.exe") -PassThru
Start-Sleep -Seconds 15
if ($gui.HasExited) { throw "GUI exited early (exit code $($gui.ExitCode))" }
$gui.Refresh()
Write-Host "GUI is running (window title: '$($gui.MainWindowTitle)')"
Stop-Process -Id $gui.Id -Force
$log = (Get-Content $LogFile | Select-Object -Skip $LinesBefore) -join "`n"
Write-Host "GUI log:`n$log"
if ($log -match "Traceback|ERROR") { throw "Errors found in the application log" }
if ($log -notmatch "Using Tesseract .*bundled=True") { throw "GUI did not find the bundled Tesseract" }

if (Test-Path (Join-Path $env:ProgramFiles "Tesseract-OCR-hidden-for-smoke-test")) {
    Rename-Item (Join-Path $env:ProgramFiles "Tesseract-OCR-hidden-for-smoke-test") "Tesseract-OCR"
}
Write-Host "`nSMOKE TEST PASSED"
