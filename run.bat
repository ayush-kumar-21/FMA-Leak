@echo off
rem Runs the whole project on Windows (tests, probes, oracle, ZivSnap, checker; then the UI).
rem Installs anything missing first (MSYS2, make, GCC, MPFR, Python 3.13+), then runs run.sh
rem inside the MSYS2 MinGW64 shell, which is the environment the Makefiles are written for.
rem   run.bat            checks, then the live UI
rem   run.bat --no-ui    checks only
rem   run.bat --graph    checks, then the UI in a browser
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\win\setup.ps1"
if errorlevel 1 exit /b 1

set "MSYS="
for %%D in (C:\msys64 %SystemDrive%\msys64 %USERPROFILE%\msys64) do if exist "%%D\usr\bin\bash.exe" if not defined MSYS set "MSYS=%%D"
set MSYSTEM=MINGW64
set CHERE_INVOKING=1
"%MSYS%\usr\bin\bash.exe" -lc "./run.sh %*"
exit /b %errorlevel%
