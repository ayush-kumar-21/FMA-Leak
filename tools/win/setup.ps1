# Installs everything the project needs on Windows, only what is missing:
#   MSYS2 (via winget), then inside it: make, GCC, MPFR/GMP, Python 3.11+.
#   uv (optional, only for the native-window UI) is installed best-effort.
# Idempotent: re-running with everything present changes nothing.
$ErrorActionPreference = 'Continue'  # native stderr must not abort; failures exit explicitly

function Fail($m) { Write-Host "FAIL: $m" -ForegroundColor Red; exit 1 }

function Find-Msys {
    foreach ($d in 'C:\msys64', "$env:SystemDrive\msys64", "$env:USERPROFILE\msys64") {
        if (Test-Path "$d\usr\bin\bash.exe") { return $d }
    }
    return $null
}

$msys = Find-Msys
if (-not $msys) {
    Write-Host 'MSYS2 not found: installing with winget...'
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail 'winget is unavailable. Install MSYS2 from https://www.msys2.org then re-run.'
    }
    winget install -e --id MSYS2.MSYS2 --silent --accept-package-agreements --accept-source-agreements
    $msys = Find-Msys
    if (-not $msys) { Fail 'MSYS2 install did not produce C:\msys64. Install it from https://www.msys2.org and re-run.' }
}
Write-Host "MSYS2: $msys"

$pkgs = 'make', 'mingw-w64-x86_64-gcc', 'mingw-w64-x86_64-mpfr', 'mingw-w64-x86_64-python'
$bash = "$msys\usr\bin\bash.exe"
$env:MSYSTEM = 'MINGW64'
$env:CHERE_INVOKING = '1'

$missing = @()
foreach ($p in $pkgs) {
    & $bash -lc "pacman -Q $p" *> $null
    if ($LASTEXITCODE -ne 0) { $missing += $p }
}
if ($missing.Count) {
    Write-Host "Installing into MSYS2: $($missing -join ' ')"
    & $bash -lc "pacman -Sy --needed --noconfirm $($missing -join ' ')"
    if ($LASTEXITCODE -ne 0) { Fail 'pacman failed. Close any open MSYS2 windows and re-run.' }
} else {
    Write-Host 'MSYS2 packages: all present.'
}

# Python must be >= 3.11 (the oldest the whole test suite is verified on).
$ver = & $bash -lc "python -c 'import sys;print(sys.version_info >= (3,11))'"
if ($ver -notmatch 'True') { Fail 'MSYS2 Python is older than 3.11; run: pacman -Syu in an MSYS2 shell, then re-run.' }

# Optional: Node (only for the UI smoke test), best-effort.
& $bash -lc 'pacman -Q mingw-w64-x86_64-nodejs' *> $null
if ($LASTEXITCODE -ne 0) { & $bash -lc 'pacman -S --needed --noconfirm mingw-w64-x86_64-nodejs' }

# Optional, large (~450 MB): clang + LLVM development files for the dp-bound LLVM pass (`make llvmcheck`).
# Set FMA_LLVM=1 before running run.bat to install them; without it that target reports a skip.
if ($env:FMA_LLVM -eq '1') {
    & $bash -lc 'pacman -S --needed --noconfirm mingw-w64-x86_64-clang mingw-w64-x86_64-llvm'
}

# Optional: uv enables `make app` (native window). The UI falls back to the browser without it.
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    try {
        winget install -e --id astral-sh.uv --silent --accept-package-agreements --accept-source-agreements
    } catch { Write-Host 'uv not installed (optional): the UI will open in your browser.' }
}
Write-Host 'Dependencies ready.'
