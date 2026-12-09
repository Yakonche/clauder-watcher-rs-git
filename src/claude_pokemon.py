"""The game engine: engine\\ClaudePokemonEngine.exe once built (or `python src\\claude_pokemon.py`).

The window (ClaudePokemon.exe, Rust, watcher\\) runs it for everything that touches the games:
  --server ...      the emulator server (server.py), started by the window or by play.py
                    (--replay GAME: plays that game's recording again, states\\GAME\\replay\\)
  --replay-index GAME --owner PID   a recording's keyframes for the replay's jumps (replay.py), started by the replay
  --play OP ...     one game command (play.py), what the agents' ./g runs
  --prepare GAME    writes agent\\GAME\\ (CLAUDE.md from data\\agent_template.md, memoire.md, ./g)
  --games           the game menu as JSON (titles, ROM present, where each game stands)
  --covers [--claude PATH]  box art for the game menu (covers.py; log in runtime\covers.log)
  --selftest        headless check: every game's emulator, RAM reader and icons (prints OK / the error)
"""
import json
import sys


def selftest():
    import agent
    import games
    import server
    for name in games.GAMES:
        if not games.rom_path(name).exists():
            print(f"{name}: no ROM, skipped")
            continue
        g = server.Game(name, record=False)
        g.speed = g.pace = 0
        g.autosave = g.states / "__selftest__.state"  # never touch the real saves
        g.tick(120)
        st = g.peek(True)
        mons = ", ".join(f"{m['name_fr']}/{m['name_en']}{'' if m['icon'] else ' (sans icône)'}" for m in st["party"])
        print(f"{name}: {st['map']} · son {g.emu.sample_rate} Hz · {mons}")
        g.shm.close()
    print(f"menu: {len(agent.games_menu())} jeux")
    print("OK")


def main():
    args = sys.argv[1:]
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    if args[:1] == ["--server"]:
        import server
        server.serve()
        return
    if args[:1] == ["--replay-index"]:
        import replay
        replay.index_main(args[1:])
        return
    if args[:1] == ["--play"]:
        import play
        play.main(args[1:])
        return
    if args[:1] == ["--prepare"]:
        import agent
        print(agent.agent_dir(args[1]))
        return
    if args[:1] == ["--games"]:
        import agent
        print(json.dumps(agent.games_menu(), ensure_ascii=False))
        return
    if args[:1] == ["--covers"]:
        import covers
        covers.main(args[1:])
        return
    if args[:1] == ["--selftest"]:
        selftest()
        return
    sys.exit(__doc__)


if __name__ == "__main__":
    main()
