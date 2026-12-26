# PyInstaller spec of the game engine: engine\ClaudePokemonEngine.exe + engine\_internal\.
# Built by build\build_exe.cmd. The engine runs the emulators (PyBoy, mGBA), the RAM readers and the game
# commands; the window is ClaudePokemon.exe (Rust, watcher\). games.ROOT = the folder above engine\.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

HERE = Path(SPECPATH)
ROOT = HERE.parent
datas, binaries, hidden = [], [], []
# packages that load parts of themselves dynamically (PyBoy's Cython modules, libretro.py drivers,
# PortAudio's DLL, resvg's Rust module for the drawn box art, truststore for HTTPS with the Windows certificates, moderngl for a DS's
# 3D graphics drawn by the graphics card)
for pkg in ("pyboy", "libretro", "sounddevice", "_sounddevice_data", "resvg_py", "truststore", "moderngl", "glcontext"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hidden += h
hidden += ["server", "replay", "journal", "play", "games", "emu", "gl_video", "ram", "ram3", "audio", "icons", "game_options", "pokedex", "forms", "boxes", "boxmon", "blender", "poffin", "voltorb", "contest", "dig", "damage", "damage12", "damage_ds", "fiche", "agent", "mapart", "covers", "yaml",
           "icons_shiny3", "icons_shiny4", "icons_shiny5"]   # (icons.SHINY_MODULES: imported by name)
# PyBoy ships the C sources of its compiled modules (~100 MB): not needed to run
datas = [(src, dest) for src, dest in datas if not src.endswith((".c", ".h", ".pxd", ".pyx"))]

a = Analysis(
    [str(ROOT / "src" / "claude_pokemon.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "textual", "rich"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ClaudePokemonEngine",
    console=True,  # its output is read by the agents' ./g and by the window (started without a window)
    icon=str(HERE / "claude_pokemon.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="engine")
