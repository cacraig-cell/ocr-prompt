<#
.SYNOPSIS
  Build the portable Windows version of ScanSearch.

.DESCRIPTION
  1. Freezes the Python app with PyInstaller (one-folder build).
  2. Copies Tesseract OCR (UB Mannheim build) next to the executables,
     keeping only the needed language data.
  3. Collects third-party licenses.
  4. Creates dist\ScanSearch-<version>-windows-x64.zip and a .sha256 file.

  Run from the repository root in PowerShell 7 (pwsh):
    uv sync --frozen --no-dev --group build
    pwsh packaging\build_windows.ps1
#>
param(
    [string]$TesseractDir = "$env:ProgramFiles\Tesseract-OCR",
    [string[]]$Languages = @("eng", "osd")
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    Write-Host "> $Exe $($Arguments -join ' ')"
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit code $LASTEXITCODE" }
}

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Version = (& uv run --no-sync python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])").Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) { throw "Could not read version from pyproject.toml" }
Write-Host "Building ScanSearch $Version"

# --- check Tesseract source -------------------------------------------------
$TessExe = Join-Path $TesseractDir "tesseract.exe"
if (-not (Test-Path $TessExe)) {
    throw "Tesseract not found at $TessExe. Install it (choco install tesseract) or pass -TesseractDir."
}
foreach ($lang in $Languages) {
    if (-not (Test-Path (Join-Path $TesseractDir "tessdata\$lang.traineddata"))) {
        throw "Tesseract language data '$lang' is missing in $TesseractDir\tessdata"
    }
}
Invoke-Native $TessExe @("--version")

# --- freeze -----------------------------------------------------------------
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
Invoke-Native "uv" @("run", "--no-sync", "pyinstaller", "packaging/scansearch.spec", "--noconfirm", "--clean")
$App = Join-Path $Root "dist\ScanSearch"

# --- bundle Tesseract -------------------------------------------------------
$TessOut = Join-Path $App "tesseract"
New-Item -ItemType Directory -Force -Path (Join-Path $TessOut "tessdata") | Out-Null
Copy-Item $TessExe $TessOut
Copy-Item (Join-Path $TesseractDir "*.dll") $TessOut
foreach ($lang in $Languages) {
    Copy-Item (Join-Path $TesseractDir "tessdata\$lang.traineddata") (Join-Path $TessOut "tessdata")
}
foreach ($sub in @("configs", "tessconfigs")) {
    $src = Join-Path $TesseractDir "tessdata\$sub"
    if (Test-Path $src) { Copy-Item -Recurse $src (Join-Path $TessOut "tessdata\$sub") }
}
$pdfTtf = Join-Path $TesseractDir "tessdata\pdf.ttf"
if (Test-Path $pdfTtf) { Copy-Item $pdfTtf (Join-Path $TessOut "tessdata") }

# --- docs and licenses ------------------------------------------------------
Invoke-Native "uv" @("run", "--no-sync", "python", "packaging/collect_licenses.py", $App)
Copy-Item (Join-Path $Root "packaging\README-Windows.txt") (Join-Path $App "README.txt")
Copy-Item (Join-Path $Root "LICENSE") (Join-Path $App "licenses\ScanSearch-LICENSE.txt")

# --- quick check that the bundled copy runs ---------------------------------
Invoke-Native (Join-Path $App "ScanSearch-cli.exe") @("doctor")

# --- zip + checksum ---------------------------------------------------------
$ZipName = "ScanSearch-$Version-windows-x64.zip"
$Zip = Join-Path $Root "dist\$ZipName"
Compress-Archive -Path $App -DestinationPath $Zip -CompressionLevel Optimal -Force
$Hash = (Get-FileHash -Algorithm SHA256 $Zip).Hash.ToLower()
"$Hash  $ZipName" | Set-Content -Encoding ascii "$Zip.sha256"

$SizeMB = [math]::Round((Get-ChildItem -Recurse $App | Measure-Object -Sum Length).Sum / 1MB, 1)
$ZipMB = [math]::Round((Get-Item $Zip).Length / 1MB, 1)
Write-Host "Built $App ($SizeMB MB unpacked), $ZipName ($ZipMB MB), SHA256 $Hash"
