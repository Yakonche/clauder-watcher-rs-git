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
  play.py fiche [k | boite [n|nom]]   # Gen 3-5: IVs, EVs, nature, ability, moves' power (the team, or a box)
  play.py poffin [baie]           # Gen 4 Poffin House: picks the berry in the bag screen, stirs the pot to the end
  play.py fouille                 # D/P/Pt Underground: digs the wall faced (or its question / screen) to the end
  play.py state | save <name> | load <name> | speed <n> | quit
  play.py touch x y [n] | drag x1 y1 x2 y2 [n] | stroke "x,y x,y ..." [n]    # DS stylus (bottom screen pixels)
  add --json for raw output
"""
import argparse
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


def shiny_note(e, battle):
    """The ENEMY line's word for a shiny: a wild one is to be caught whatever the Pokédex says (the agents' rule);
    a trainer's cannot be."""
    if not e.get("shiny"):
        return ""
    if battle == 1:
        return " · ★ CHROMATIQUE : à capturer même si l'espèce est déjà prise (ne le mets pas K.O.)"
    return " · chromatique (Pokémon d'un dresseur : ne se capture pas)"


def roamer_text(r):
    """A roaming legendary for `state` (a reader's `roamers()`): "ENTEI N40 sur Route 37 (10:3), PV 98/150 (...)".
    hp None: never met, full HP (Gen 2: its DVs not drawn yet, so whether it is shiny is not known). "status": the
    one it keeps (Gen 3+ keep it between battles, `status_kept`; Gen 2 keeps only the HP)."""
    where = "" if r["map_id"] == "-" else f" ({r['map_id']})"   # ("-": Gen 5's roamer on no route for now)
    s = f"{r['species']} N{r['level']} sur {r['map']}{where}, "
    if r.get("hp") is None:
        return s + "jamais rencontré (PV pleins)"
    s += f"PV {r['hp']}/{r['max_hp']}" + (f" {r['status']}" if r.get("status") else "")
    s += " (gardés d'une rencontre à l'autre" + (", statut compris)" if r.get("status_kept") else ", pas le statut)")
    return s + (" ★ CHROMATIQUE" if r.get("shiny") else "")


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
    if st.get("repel") and op == "state":
        out.append(f"Repousse : {st['repel']} pas restants")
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
        gives = f" · EV : {e['ev']}" if e.get("ev") else ""   # (what beating it gives: Gen 3 to 5)
        out.append(f"  ENEMY {e['species']} ({'/'.join(e['types'])}) L{e['level']} {e['hp']}/{e['max_hp']}"
                   f"{' ' + e['status'] if e['status'] else ''}{caught}{gives}{shiny_note(e, st.get('battle'))}")
    out += st.get("balls") or []   # (a wild battle: each ball's multiplier and chance per throw)
    if st.get("bag") and op == "state":
        out.append("bag: " + ", ".join(f"{name} x{qty}" for name, qty in st["bag"]))
    if st.get("league") and op == "state":
        out.append("league: beaten (Hall of Fame)")
    if st.get("roamers") and op == "state":
        out.append("errants : " + " ; ".join(roamer_text(r) for r in st["roamers"]))
    if st.get("screenshot"):
        out.append("image: " + st["screenshot"] + (" (écran du haut seul)" if st.get("screenshot_part") == "top" else ""))
    if st["screen"]:
        out.append("screen:")
        out += ["  |" + r + "|" for r in st["screen"]]
    if st["grid"]:
        out.append("grid (@=me N=npc #=block):")
        out += ["  " + r for r in st["grid"]]
    return "\n".join(out)


# --- the command line -> the server's command ---------------------------------------------------------------
# argparse sub-commands, one per op that takes arguments; an op not listed (state, map, quit, abort...) goes as it
# is. Two older spellings the agents' notes still use are accepted before parsing: a bare `force` (= --force) and
# flags written inside a quoted name (`type "Zek --fin"`).
FREE_TEXT = {   # op -> (field, sent even when empty): every word after the op, as one text
    "press": ("seq", True), "blend": ("berry", True), "concours": ("arg", True), "box": ("arg", True),
    "dex": ("arg", True), "fiche": ("arg", True), "catch": ("ball", False), "fly": ("place", False), "event": ("name", False),
    "poffin": ("berry", False)}


class Usage(Exception):
    """A command line argparse refused (its message is what `./g` prints)."""


class Parser(argparse.ArgumentParser):
    def error(self, message):   # (no exit from inside parse(): the caller says it)
        raise Usage(f"{self.prog}: {message}")


def build_parser():
    p = Parser(prog="./g", description="Sends one command to the game engine and prints the state.")
    ops = p.add_subparsers(dest="op", parser_class=Parser)
    for op, (field, _) in FREE_TEXT.items():
        ops.add_parser(op).add_argument(field, nargs=argparse.REMAINDER)
    for op in ("walk", "goto"):
        s = ops.add_parser(op)
        s.add_argument("dx", type=int)
        s.add_argument("dy", type=int)
    for op in ("save", "load"):
        s = ops.add_parser(op)
        s.add_argument("name")
    for op in ("speed", "tick", "text"):
        s = ops.add_parser(op)
        s.add_argument("n", type=int, nargs="?")
    s = ops.add_parser("run", help="wild battle: flee (--force: also from a species never caught)")
    s.add_argument("--force", action="store_true")
    s = ops.add_parser("fight", help="move n [target t in a double battle]")
    s.add_argument("--force", action="store_true")
    s.add_argument("n", type=int, nargs="?")
    s.add_argument("target", type=int, nargs="?")
    s = ops.add_parser("use", help="Mystery Dungeon: bag item n [for team member who]")
    s.add_argument("n", type=int, nargs="?")
    s.add_argument("who", type=int, nargs="?")
    s = ops.add_parser("type", help="Mystery Dungeon Sky: the name keyboard")
    s.add_argument("--add", action="store_true")
    s.add_argument("--fin", action="store_true")
    s.add_argument("text")
    s = ops.add_parser("voltorbe", help="HG/SS: n rounds of Voltorb Flip")
    s.add_argument("n", nargs="?")
    s = ops.add_parser("touch", help="DS stylus: x y [frames held]")
    for k in ("x", "y"):
        s.add_argument(k, type=int)
    s.add_argument("n", type=int, nargs="?")
    s = ops.add_parser("drag", help="DS stylus: x1 y1 x2 y2 [frames]")
    for k in ("x", "y", "x2", "y2"):
        s.add_argument(k, type=int)
    s.add_argument("n", type=int, nargs="?")
    s = ops.add_parser("stroke", help='DS stylus: "x,y x,y ..." [frames per segment]')
    s.add_argument("points", nargs="*")
    p.ops = set(ops.choices)   # (the ops that take arguments)
    return p


PARSER = build_parser()


def legacy(op, args):
    """The older spellings, rewritten for argparse."""
    if op in ("run", "fight"):
        return ["--force" if a == "force" else a for a in args]
    if op == "type":
        if not args:   # (not the text "": ./g type "" erases the name on purpose; stdout: UTF-8, stderr is not)
            print('ERROR type: le nom manque : ./g type "Nom" [--add] [--fin] (./g type "" efface le nom écrit)')
            sys.exit(1)
        # the flags are words, inside a quoted name too; the other spaces stay as written
        words = " ".join(args).split(" ")
        flags = [w for w in words if w in ("--add", "--fin")]
        return flags + ["--", " ".join(w for w in words if w not in ("--add", "--fin"))]
    return args


def parse(op, args):
    """The server's command for `./g op args...` (raises Usage when argparse refuses the line)."""
    if op not in PARSER.ops:
        return {"op": op}
    args = list(args)
    if op in FREE_TEXT:   # (text as written, a word starting with "-" too: argparse would take it for an option)
        field, always = FREE_TEXT[op]
        return {"op": op, **({field: " ".join(args)} if args or always else {})}
    if op in ("save", "load"):   # (the name as written, "-x" or "--" too)
        if not args:
            raise Usage(f"./g {op}: the following arguments are required: name")
        return {"op": op, "name": args[0]}
    ns, extra = PARSER.parse_known_args([op] + legacy(op, args))
    # extra plain words are ignored as before; an unknown option is said, not dropped
    unknown = [w for w in extra if w.startswith("-") and not w.lstrip("-").replace(".", "", 1).isdigit()]
    if unknown:
        raise Usage(f"./g {op}: unrecognized arguments: {' '.join(unknown)}")
    ns = vars(ns)
    if op == "stroke":   # (a last word that is a number: the frames per segment)
        pts = ns.pop("points")
        n = pts[-1] if len(pts) > 1 and pts[-1].isdigit() else None
        ns.update(points=" ".join(pts[:-1] if n else pts), **({"n": int(n)} if n else {}))
    if op in ("run", "fight") and not ns.get("force"):
        ns.pop("force", None)
    return {k: v for k, v in ns.items() if v is not None}


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # box-drawing chars, even when piped
    raw = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if not argv or argv[0] in ("-h", "--help"):
        sys.exit(__doc__)
    try:
        cmd = parse(argv[0], argv[1:])
    except Usage as e:
        print(f"ERROR {e}")
        sys.exit(2)
    if cmd["op"] == "concours":
        send.__defaults__ = (900,)   # (a whole contest takes minutes: wait longer than the usual 5 for the answer)
    ensure_server()
    st = hide_foes(send(cmd))  # speed/sound answer with a full peek: same rule as the server's replies
    if not raw and ": pas fait :" in str(st.get("msg") or ""):
        # a refusal (fight / run against a species never caught) on stderr: a `| grep` on the output does not hide
        # it (seen: `fight 2 | grep -E "ENEMY|menu"` dropped it, the agent thought its move had missed)
        sys.stderr.reconfigure(encoding="utf-8")
        print(">> " + st["msg"], file=sys.stderr)
        st = {**st, "msg": ""}
    print(json.dumps(st, indent=1) if raw else fmt(st, cmd["op"]))


if __name__ == "__main__":
    main(sys.argv[1:])
