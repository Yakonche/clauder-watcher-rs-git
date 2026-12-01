"""Client for server.py. Starts the server if needed, sends one command, prints compact state.

  play.py press "a a up*3 start wait60"   # + "reset": Game Boy power off / on at that frame (cartridge save kept)
  play.py walk <dx> <dy>          # dx>0 right, dy>0 down
  play.py text [n]                # press A through dialogue, stops at menus
  play.py catch [ball]            # wild battle: throws the ball named ("hyper", "filet"...), else the best value
  play.py use <k> [m]             # Mystery Dungeon: the bag's item k, for the team's member m
  play.py type "Name" [--add] [--fin]   # Mystery Dungeon Sky: types the name on the name keyboard
  play.py fly [lieu]              # Gen 3: Vol vers ce lieu (un bout du nom) ; sans nom : les destinations
  play.py event [nom]             # event legendaries: lists them; with a name, unlocks one (as an Action Replay code)
  play.py blend [baie]            # Gen 3: the Berry Blender played by the engine (berry pouch open, or spinning)
  play.py voltorbe [n]            # HG/SS: n rounds of Voltorb Flip played by the engine (from its menu or a round)
  play.py concours [etat]         # Gen 3 Hoenn: a Pokémon Contest played by the engine (etat: its state, read only)
  play.py box [n|all]             # the PC's boxes as text (the current one, box n, a line per box)
  play.py box goto <place>        # storage screen: the cursor moved to that place of the box (or: goto equipe <k>)
  play.py poffin [baie]           # Gen 4 Poffin House: picks the berry in the bag screen, stirs the pot to the end
  play.py fouille                 # D/P/Pt Underground: digs the wall faced (or its question / screen) to the end
  play.py state | save <name> | load <name> | speed <n> | quit
  play.py touch x y [n] | drag x1 y1 x2 y2 [n] | stroke "x,y x,y ..." [n]    # DS stylus (bottom screen pixels)
  add --json for raw output
"""
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from games import FROZEN, HOST, ROOT, hide_foes, server_alive, server_port  # noqa: E402


def send(cmd, timeout=300):  # long commands at real speed (goto across a map, battles)
    with socket.create_connection((HOST, server_port()), timeout=timeout) as s:
        s.sendall((json.dumps(cmd) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    if not data.strip():
        sys.exit("ERROR the emulator closed the connection without an answer (it stopped or is restarting): "
                 "run the command once more; if it fails again, end the step and say so")
    return json.loads(data)


def server_up():
    """A server of this install runs (its lock) and its port answers."""
    if not server_alive():
        return False
    try:
        socket.create_connection((HOST, server_port()), timeout=3).close()
        return True
    except OSError:
        return False


def ensure_server(owner=None):
    # a running server (it holds the lock) can be busy or still starting: wait for it, never spawn a second one
    # (server.py also refuses to start twice, see single_instance)
    if server_alive():
        for _ in range(80):
            if server_up():
                return
            if not server_alive():
                break  # it stopped meanwhile: start one
            time.sleep(0.25)
        else:
            sys.exit("ERROR the emulator runs but does not answer")
    # the built program starts itself in server mode; from sources, the venv's windowless python
    args = [sys.executable, "--server"] if FROZEN else [str(ROOT / ".venv" / "Scripts" / "pythonw.exe"),
                                                         str(ROOT / "src" / "server.py")]
    args += ["--owner", str(owner)] if owner else []
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # no console window
    try:  # leave the watcher's kill-on-close job: the emulator outlives the watcher
        subprocess.Popen(args, cwd=ROOT,
                         creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except OSError:  # parent job forbids breakaway (or no job at all on some setups)
        subprocess.Popen(args, cwd=ROOT, creationflags=flags)
    for _ in range(60):
        time.sleep(0.25)
        if server_up():
            return
    sys.exit("ERROR the emulator did not start")


def fmt(st, op="state"):
    """The state as the agent reads it. The bag and the League line only for `state` (each command printed them:
    ~600 characters a command, read again at every later call of the step)."""
    if "error" in st:
        return "ERROR " + st["error"]
    if "map" not in st:
        return json.dumps(st)
    if st.get("blind"):  # played from the picture: at most the team is read from memory
        out = [f"{st['map']} (lis le fichier de la ligne image:)"
               + (f" | ${st['money']} badges={len(st['badges'])}" if st.get("player") else "")]
    else:
        out = [f"{st['map']} ({st['map_id']}) x={st['x']} y={st['y']} facing {st['facing']} | "
               f"${st['money']} badges={len(st['badges'])} dex={st['dex_owned']} battle={st['battle']}"]
    if st.get("menu"):
        out.append("menu: " + st["menu"])
    if st["msg"]:
        out.append(">> " + st["msg"])
    for m in st["party"]:
        moves = ", ".join(f"{mv['name']} {mv['pp']}/{mv['max_pp']}" for mv in m["moves"])
        # (the gender and the held item read in memory: no summary screens to open for them)
        sex = {0: " ♂", 1: " ♀"}.get(m.get("gender"), "")
        item = f" objet {m['item']}" if m.get("item") else ""
        # (the species only when the nickname is not it already: "ELECSPRINT (ELECTRIC)")
        species = "" if m["nick"].casefold() == m["species"].casefold() else m["species"] + " "
        out.append(f"  {m['nick']} ({species}{'/'.join(m['types'])}){sex} L{m['level']} {m['hp']}/{m['max_hp']}"
                   f"{' ' + m['status'] if m['status'] else ''}{item} | {moves}")
    for e in st.get("enemies") or ([st["enemy"]] if "enemy" in st else []):  # two in a double battle
        caught = "" if "owned" not in e else " · déjà capturé" if e["owned"] else " · JAMAIS CAPTURÉ"
        out.append(f"  ENEMY {e['species']} ({'/'.join(e['types'])}) L{e['level']} {e['hp']}/{e['max_hp']}"
                   f"{' ' + e['status'] if e['status'] else ''}{caught}")
    out += st.get("balls") or []   # (a wild battle: each ball's multiplier and chance per throw)
    if st.get("bag") and op == "state":
        out.append("bag: " + ", ".join(f"{name} x{qty}" for name, qty in st["bag"]))
    if st.get("league") and op == "state":
        out.append("league: beaten (Hall of Fame)")
    if st.get("screenshot"):
        out.append("image: " + st["screenshot"])
    if st["screen"]:
        out.append("screen:")
        out += ["  |" + r + "|" for r in st["screen"]]
    if st["grid"]:
        out.append("grid (@=me N=npc #=block):")
        out += ["  " + r for r in st["grid"]]
    return "\n".join(out)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # box-drawing chars, even when piped
    raw = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if not argv:
        sys.exit(__doc__)
    op, args = argv[0], argv[1:]
    cmd = {"op": op}
    if op == "press":
        cmd["seq"] = " ".join(args)
    elif op in ("walk", "goto"):
        cmd["dx"], cmd["dy"] = int(args[0]), int(args[1])
    elif op in ("save", "load"):
        cmd["name"] = args[0]
    elif op == "run":
        if any(a in ("force", "--force") for a in args):   # (a wild one never caught: refused without it, see server)
            cmd["force"] = True
    elif op in ("speed", "tick", "text", "fight"):
        if op == "fight" and any(a in ("force", "--force") for a in args):   # (a wild one never caught: see server)
            cmd["force"] = True
            args = [a for a in args if a not in ("force", "--force")]
        if args:
            cmd["n"] = int(args[0])
        if op == "fight" and len(args) > 1:   # fight k t (Gen 4 double battles: the move's target)
            cmd["target"] = int(args[1])
    elif op == "catch":  # catch [ball]: a ball's name, English or French, a part of it is enough
        if args:
            cmd["ball"] = " ".join(args)
    elif op == "type":   # type "Name" [--add] [--fin]  (Mystery Dungeon Sky: the name keyboard)
        if not args:   # (not the text "": ./g type "" erases the name on purpose; stdout: UTF-8, stderr is not)
            print('ERROR type: le nom manque : ./g type "Nom" [--add] [--fin] (./g type "" efface le nom écrit)')
            sys.exit(1)
        # the flags are words, inside a quoted name too (./g type "Zek --fin"); the other spaces stay as written
        words = " ".join(args).split(" ")
        cmd["add"], cmd["fin"] = "--add" in words, "--fin" in words
        cmd["text"] = " ".join(w for w in words if w not in ("--add", "--fin"))
    elif op == "use":    # use k [team member]  (Mystery Dungeon)
        if args:
            cmd["n"] = int(args[0])
        if len(args) > 1:
            cmd["who"] = int(args[1])
    elif op == "fly":    # fly <place>  (Gen 3: a part of the name, accents and case ignored)
        if args:
            cmd["place"] = " ".join(args)
    elif op == "blend":  # blend [berry]: the Berry Blender (a berry's name, any language, a part is enough)
        cmd["berry"] = " ".join(args)
    elif op == "voltorbe":   # voltorbe [n]: n rounds of Voltorb Flip (1 by default)
        if args:
            cmd["n"] = args[0]
    elif op == "concours":  # concours [etat]: a Pokémon Contest (R/S/E), played to its end or read
        cmd["arg"] = " ".join(args)
        send.__defaults__ = (900,)   # (a whole contest takes minutes: wait longer than the usual 5 for the answer)
    elif op == "box":    # box [n|all|goto <place>|goto equipe <k>]: the PC's boxes
        cmd["arg"] = " ".join(args)
    elif op == "dex":    # dex [national|regional] [pris]: the Pokédex as text
        cmd["arg"] = " ".join(args)
    elif op == "event":  # event [name]: an event legendary of this game (its key, its Pokémon, its item)
        if args:
            cmd["name"] = " ".join(args)
    elif op == "poffin":  # poffin [berry]: a berry's name, French or English, a part of it is enough
        if args:
            cmd["berry"] = " ".join(args)
    elif op == "touch":  # touch x y [frames held]
        cmd["x"], cmd["y"] = int(args[0]), int(args[1])
        if len(args) > 2:
            cmd["n"] = int(args[2])
    elif op == "drag":  # drag x1 y1 x2 y2 [frames]
        cmd["x"], cmd["y"], cmd["x2"], cmd["y2"] = (int(a) for a in args[:4])
        if len(args) > 4:
            cmd["n"] = int(args[4])
    elif op == "stroke":  # stroke "x,y x,y x,y" [frames per segment]
        n = args[-1] if len(args) > 1 and args[-1].isdigit() else None
        cmd["points"] = " ".join(args[:-1] if n else args)
        if n:
            cmd["n"] = int(n)
    ensure_server()
    st = hide_foes(send(cmd))  # speed/sound answer with a full peek: same rule as the server's replies
    if not raw and ": pas fait :" in str(st.get("msg") or ""):
        # a refusal (fight / run against a species never caught) on stderr: a `| grep` on the output does not hide
        # it (seen: `fight 2 | grep -E "ENEMY|menu"` dropped it, the agent thought its move had missed)
        sys.stderr.reconfigure(encoding="utf-8")
        print(">> " + st["msg"], file=sys.stderr)
        st = {**st, "msg": ""}
    print(json.dumps(st, indent=1) if raw else fmt(st, op))


if __name__ == "__main__":
    main(sys.argv[1:])
