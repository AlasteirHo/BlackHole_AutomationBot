# Creates .venv in the project folder (if missing) and installs requirements.txt into it.
# Re-installs only when requirements.txt has changed since the last install, so it is fast
# enough to run before every launch. Use -Force to reinstall anyway.
param([switch]$Force)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
$req = Join-Path $root 'requirements.txt'
$stamp = Join-Path $venv '.requirements-installed'

function Find-BasePython {
    # 1) the py launcher, 2) python on PATH (skipping the Microsoft Store stub), 3) common install folders
    if (Get-Command py -ErrorAction SilentlyContinue) {
        # The launcher may exist with no Python registered; its stderr must not stop the script.
        $exe = try { & cmd /c "py -3 -c ""import sys; print(sys.executable)"" 2>nul" } catch { $null }
        if ($LASTEXITCODE -eq 0 -and $exe) { return "$exe".Trim() }
    }
    $onPath = Get-Command python -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike '*\WindowsApps\*' } | Select-Object -First 1
    if ($onPath) { return $onPath.Source }
    $candidates = @(
        "$env:USERPROFILE\miniconda3\python.exe",
        "$env:USERPROFILE\anaconda3\python.exe",
        "$env:LOCALAPPDATA\miniconda3\python.exe"
    ) + (Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | ForEach-Object { $_.FullName })
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    return $null
}

if (-not (Test-Path $py)) {
    $base = Find-BasePython
    if (-not $base) {
        Write-Error "No Python 3 installation found. Install Python 3.10+ from https://www.python.org/downloads/ and try again."
    }
    Write-Host "Creating virtual environment with $base ..."
    & $base -m venv $venv
    if ($LASTEXITCODE -ne 0) { Write-Error "Failed to create the virtual environment." }
    $Force = $true
}

$stale = $Force -or -not (Test-Path $stamp) -or
    ((Get-Item $req).LastWriteTime -gt (Get-Item $stamp).LastWriteTime)
if ($stale) {
    Write-Host "Installing packages from requirements.txt (first run can take a minute)..."
    & $py -m pip install --disable-pip-version-check -q -r $req
    if ($LASTEXITCODE -ne 0) { Write-Error "pip install failed." }
    Set-Content -Path $stamp -Value (Get-Date -Format o) -Encoding utf8
    Write-Host "Environment ready."
} else {
    Write-Host "Environment up to date."
}
