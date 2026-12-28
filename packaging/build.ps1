<#
Builds the Windows application and its installer into dist\.
    powershell -ExecutionPolicy Bypass -File packaging\build.ps1
Needs Python 3.10 or newer. The installer also needs Inno Setup 6.
#>
param([string]$Python = "", [switch]$SkipInstaller)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

function Invoke-Checked([string]$Step, [string]$Program, [string[]]$Arguments) {
    Write-Host "== $Step"
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit code $LASTEXITCODE)." }
}

# A separate environment keeps the OCR libraries out of the application.
$environment = Join-Path $root "build\venv"
$buildPython = Join-Path $environment "Scripts\python.exe"
if (-not (Test-Path $buildPython)) {
    if (-not $Python) {
        $local = Join-Path $root ".venv\Scripts\python.exe"
        $Python = if (Test-Path $local) { $local } else { "python" }
    }
    Invoke-Checked "Creating the build environment" $Python @("-m", "venv", $environment)
}
Invoke-Checked "Installing libraries" $buildPython @(
    "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
    "-r", "requirements-app.txt", "-r", "packaging\requirements-build.txt"
)
Invoke-Checked "Building the application" $buildPython @(
    "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
    "--distpath", "dist", "--workpath", "build\pyinstaller", "packaging\pdf_studio.spec"
)

Write-Host "== Testing the built application"
$report = Join-Path $root "build\self-test.json"
if (Test-Path $report) { Remove-Item $report }
$test = Start-Process (Join-Path $root "dist\PDF Studio\PDF Studio.exe") `
    -ArgumentList "--self-test", "`"$report`"" -PassThru
$null = $test.Handle  # Keeps the exit code available.
if (-not $test.WaitForExit(120000)) { $test.Kill(); throw "The self-test did not finish." }
if (Test-Path $report) { Get-Content $report -Encoding UTF8 }
if ($test.ExitCode -ne 0) { throw "The self-test failed." }

if (-not $SkipInstaller) {
    $compiler = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $compiler) { throw "Inno Setup 6 was not found. Use -SkipInstaller to build without it." }
    $version = & $buildPython -c "import sys; sys.path.insert(0, 'src'); from version import __version__; print(__version__)"
    Invoke-Checked "Building the installer" $compiler @("/Qp", "/DAppVersion=$version", "packaging\installer.iss")
}
Write-Host "Done. See the dist folder."
