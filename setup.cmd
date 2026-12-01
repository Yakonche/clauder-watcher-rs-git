@echo off
rem First setup, from a fresh copy of the repository:
rem   1. the Python environment (.venv) with the engine's packages (PyBoy, libretro.py, PyInstaller...)
rem   2. the emulator cores into cores\ (mGBA, melonDS DS: build\get_cores.ps1)
rem   3. the build: ClaudePokemon.exe (the window) and engine\ (the game engine)
rem Needs Python 3.11 (the "py" launcher) and Rust (stable, MSVC toolchain: https://rustup.rs).
rem Put your own ROMs in rom\ before or after; nothing of the games is downloaded.
setlocal
cd /d "%~dp0"

py -3.11 -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo Python 3.11 was not found ^(py -3.11^). Install it from https://www.python.org/downloads/ and run setup again.
    exit /b 1
)
where cargo >nul 2>nul
if errorlevel 1 (
    echo Rust was not found ^(cargo^). Install it from https://rustup.rs ^(stable, MSVC toolchain^) and run setup again.
    exit /b 1
)

if not exist .venv\Scripts\python.exe (
    echo Creating the Python environment...
    py -3.11 -m venv .venv || goto :error
)
echo Installing the Python packages...
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt || goto :error

echo.
echo Installing the emulator cores...
powershell -NoProfile -ExecutionPolicy Bypass -File build\get_cores.ps1 || goto :error

echo.
echo Building ^(the first Rust build takes several minutes^)...
call build\build_exe.cmd || goto :error

echo.
echo Done. Put your ROMs in rom\ and start ClaudePokemon.exe.
echo Optional: build\get_models.ps1 ^(translation of the feed, about 900 MB^).
exit /b 0

:error
echo.
echo Setup failed: see the message above.
exit /b 1
