@echo off
rem Builds the program into the project folder (next to rom\, states\, data\...):
rem   ClaudePokemon.exe          the window (Rust, watcher\)
rem   engine\                    the game engine (Python, src\, PyInstaller): emulators, game commands
rem Close the window first: a running program cannot be replaced.
setlocal
cd /d "%~dp0.."
.venv\Scripts\python.exe build\make_icon.py || goto :error
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --distpath build\dist --workpath build\work build\claude_pokemon.spec || goto :error
if exist engine rmdir /s /q engine
robocopy build\dist\engine engine /e /njh /njs /nfl /ndl >nul
if errorlevel 8 goto :error
rmdir /s /q build\work build\dist
pushd watcher
rem the user's folder (and so the Windows user name) out of the paths the compiler writes into the program
rem (the crates' panic locations): %USERPROFILE% becomes ~ (left as it is when it holds a space)
if "%USERPROFILE: =%"=="%USERPROFILE%" set "RUSTFLAGS=--remap-path-prefix=%USERPROFILE%=~"
cargo build --release || (popd & goto :error)
popd
copy /y watcher\target\release\ClaudePokemon.exe ClaudePokemon.exe >nul || goto :error
echo.
echo ClaudePokemon.exe pret dans %cd%
exit /b 0
:error
echo Echec du build.
exit /b 1
