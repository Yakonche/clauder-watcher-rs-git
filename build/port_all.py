"""Writes data/ported/<game>.sym for the ROMs that have no disassembly (games.GAMES[...]["ported_from"]): the
reference's symbols carried over by port_gb.py; the text tables are found by their first entry in the target's
language. Run again after adding such a ROM:   .venv\\Scripts\\python.exe build\\port_all.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import games  # noqa: E402
import ram  # noqa: E402

# first entry of each text table, by language (Gen 2: species in Pokédex order; Gen 1: internal order, Rhydon)
FIRST = {
    ("F", 2): {"PokemonNames": "BULBIZARREHERBIZARRE", "MoveNames": "ECRAS'FACE@", "ItemNames": "MASTER BALL@"},
    ("F", 1): {"MonsterNames": "RHINOFEROS", "MoveNames": "ECRAS'FACE@", "ItemNames": "MASTER BALL@"},
}


def encode(name, s):
    inv = {}
    for k, v in ram.charset(name).items():
        inv.setdefault(v, k)
    return "".join("50" if c == "@" else f"{inv[c]:02x}" for c in s)


def main():
    out_dir = games.DATA / "ported"
    out_dir.mkdir(exist_ok=True)
    for name, g in games.GAMES.items():
        ref_name = g.get("ported_from")
        if not ref_name or not games.rom_path(name).exists() or not games.rom_path(ref_name).exists():
            continue
        first = FIRST.get((g["lang"], g["gen"]), {})
        names = {k: encode(name, v) for k, v in first.items()}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(names, f)
        out = games.DATA / g["sym"]
        print(f"{name} <- {ref_name}:", flush=True)
        subprocess.run([sys.executable, str(ROOT / "build" / "port_gb.py"), str(games.rom_path(ref_name)),
                        str(games.DATA / games.GAMES[ref_name]["sym"]), str(games.rom_path(name)), str(out),
                        "--names", f.name], check=True)
        Path(f.name).unlink()


if __name__ == "__main__":
    main()
