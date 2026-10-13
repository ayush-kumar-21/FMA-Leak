@echo off
setlocal enabledelayedexpansion
rem Reproduces the whole project on Windows: progress, day-0 probes
rem (F1/F2/F3/F5), and the signed-error thesis gate.
rem Requires: MSYS2/MinGW-w64 GCC (contracts by default, like Linux GCC) +
rem make on PATH, and Python 3.13+ (for math.fma). MSVC/AppleClang-style
rem toolchains will not reproduce this -- only GCC/Clang-with-contraction do.
cd /d "%~dp0"

if "%GCC%"=="" (
  where gcc >nul 2>nul
  if errorlevel 1 (
    echo FAIL: no gcc found on PATH. Install MSYS2 ^(https://www.msys2.org^) and run:
    echo   pacman -S mingw-w64-ucrt-x86_64-gcc make python
    exit /b 1
  )
  set "GCC=gcc"
)
echo using GCC: %GCC%
%GCC% --version | findstr /i "clang" >nul
if not errorlevel 1 (
  echo FAIL: %GCC% looks like clang-based, not GCC. Contraction defaults differ; install real MinGW-w64 GCC.
  exit /b 1
)
echo.

where uv >nul 2>nul
if not errorlevel 1 (set "PY=uv run") else (set "PY=python")

echo == PLAN.md progress ==
%PY% tools\progress.py
echo.

echo == experiments\00_probe (F1, F2, F3, F5) ==
where make >nul 2>nul
if errorlevel 1 (
  where mingw32-make >nul 2>nul
  if errorlevel 1 (
    echo FAIL: no make found on PATH ^(MSYS2: pacman -S make^)
    exit /b 1
  )
  set "MAKE=mingw32-make"
) else (
  set "MAKE=make"
)
%MAKE% -C experiments\00_probe GCC=%GCC% clean all
if errorlevel 1 exit /b 1
echo.

echo == signed-error check (the thesis gate) ==
if "%PY%"=="uv run" (
  uv run --python ">=3.13" experiments\00_probe\signed_error.py
) else (
  where python3.13 >nul 2>nul
  if not errorlevel 1 (
    python3.13 experiments\00_probe\signed_error.py
  ) else (
    python experiments\00_probe\signed_error.py
  )
)
if errorlevel 1 exit /b 1
echo.

echo All checks passed.
