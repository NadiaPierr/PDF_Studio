<#
Sets up reading of scanned pages (OCR) for the installed PDF Studio.
    -UsePython <path>   use a Python that already has the OCR libraries
#>
param([string]$UsePython = "")

$ErrorActionPreference = "Stop"
$home_ = Join-Path $env:LOCALAPPDATA "PDF Studio"
$pointer = Join-Path $home_ "ocr-python.txt"

function Test-Ocr([string]$Program) {
    & $Program -c "import fitz, docx, numpy, PIL, paddle, paddleocr"
    return $LASTEXITCODE -eq 0
}

try {
    New-Item -ItemType Directory -Force $home_ | Out-Null
    if ($UsePython) {
        $python = (Resolve-Path $UsePython).Path
    } else {
        Write-Host "PDF Studio: set up reading of scanned pages"
        Write-Host ""
        Write-Host "This needs an NVIDIA graphics card with current drivers, Python 3.10 to 3.13,"
        Write-Host "and several GB of downloads and disk space."
        if ((Read-Host "Continue? (y/n)") -notmatch "^[yY]") { exit }

        $starter = $null
        foreach ($version in "3.11", "3.12", "3.13", "3.10") {
            if (Get-Command py -ErrorAction SilentlyContinue) {
                $found = & py "-$version" -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $found) { $starter = $found; break }
            }
        }
        if (-not $starter) { throw "Python was not found. Install Python 3.11 from python.org, then try again." }

        $environment = Join-Path $home_ "ocr"
        $python = Join-Path $environment "Scripts\python.exe"
        if (-not (Test-Path $python)) {
            & $starter -m venv $environment
            if ($LASTEXITCODE -ne 0) { throw "Could not create the OCR environment." }
        }
        & $python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot "requirements-ocr.txt")
        if ($LASTEXITCODE -ne 0) { throw "The download did not finish. Run this again to continue." }
    }
    Write-Host "Checking the libraries..."
    if (-not (Test-Ocr $python)) { throw "This Python cannot load the OCR libraries: $python" }
    # Written last, so an unfinished setup never looks ready.
    [IO.File]::WriteAllText($pointer, $python)
    Write-Host "Ready. Open 'Convert to Word' again in PDF Studio."
} catch {
    Write-Host ""
    Write-Host "Not set up: $_" -ForegroundColor Red
    if ($UsePython) { exit 1 }
}
if (-not $UsePython) { Read-Host "Press Enter to close" | Out-Null }
