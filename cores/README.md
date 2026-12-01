# cores/

The libretro emulator cores, one DLL each. The Game Boy / Game Boy Color emulator (PyBoy) is a Python package and
needs nothing here.

| file | for | from |
|---|---|---|
| `mgba_libretro.dll` | Game Boy Advance games | `mgba_libretro.dll.zip` |
| `melondsds_libretro.dll` | Nintendo DS games (melonDS DS) | `melondsds_libretro.dll.zip` |

Both archives are on <https://buildbot.libretro.com/nightly/windows/x86_64/latest/>: unzip each DLL here, or run

```bat
powershell -ExecutionPolicy Bypass -File build\get_cores.ps1
```

from the project folder (`-Force` replaces the cores already there).

## Nintendo DS console files (optional)

`cores/system/` takes the console's own files, dumped from your own DS, under exactly these names:

| file | what |
|---|---|
| `bios7.bin` | ARM7 BIOS (16 KB) |
| `bios9.bin` | ARM9 BIOS (4 KB) |
| `firmware.bin` | the console's firmware |

Without them the core uses its built-in replacements and the games run all the same. Nothing of this folder is in
the repository.
