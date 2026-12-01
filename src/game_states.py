"""The Game's save states: load, ./g save (with the pruning of named states), the autosave, ./g event. A mixin of
server.Game (moved out of server.py as it was; to_recycle_bin is still exported by server)."""
import json
import re
import sys
import time
from pathlib import Path

from PIL import Image
from games import ROOT
import legends
from opreg import GAME


def to_recycle_bin(paths):
    """Files to Windows' recycle bin (SHFileOperationW, FOF_ALLOWUNDO, no dialog: nothing comes in front of the
    owner's game; if that fails they stay); deleted elsewhere."""
    paths = [str(Path(p).resolve()) for p in paths]
    if not paths:
        return
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        # FO_DELETE 3; FOF_SILENT 4 | FOF_NOCONFIRMATION 0x10 | FOF_ALLOWUNDO 0x40 | FOF_NOERRORUI 0x400
        op = SHFILEOPSTRUCTW(None, 3, "\0".join(paths) + "\0\0", None, 0x4 | 0x10 | 0x40 | 0x400, False, None, None)
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return
    for p in paths:
        Path(p).unlink(missing_ok=True)


class StatesMixin:
    # states ---------------------------------------------------------------------------------
    def load(self, path, note=True):
        if self.journal and note:  # a state loaded in the middle of a session: kept, the replay loads it too
            self.journal.state_loaded(Path(path).read_bytes())
        self.emu.load_state(path)
        self.tick(2)

    @GAME.op("event", args=lambda c: (str(c.get("name") or ""),))
    def event(self, text):
        """`./g event`: this game's event legendaries and whether each is unlocked; `./g event <name>` unlocks one
        as an Action Replay code does (the reader writes the key item and the flags: `event_unlock`). The memory
        changes between two frames, outside the buttons a recording keeps: the state that results is kept in the
        recording like a loaded state, so a replay goes on from it."""
        rows = legends.events(self.name)
        if not rows:
            out = legends.out_of_reach(self.name)
            return ("event: aucun événement à débloquer dans ce jeu"
                    + (" ; hors de portée ici : " + out if out else ""))
        if not hasattr(self.r, "event_unlock"):
            return "event: pas encore disponible dans ce jeu"

        def line(e, state):
            mark = {True: "débloqué", False: "pas débloqué"}.get(state, "état non lu")
            return f"{e['key']} : {e['pokemon']} ({legends.item(self.name, e)}) — {mark}"
        if not text.strip():
            return ("événements de ce jeu (`./g event <nom>` en débloque un) :\n"
                    + "\n".join(line(e, self.r.event_state(e["key"])) for e in rows))
        e = legends.find(self.name, text)
        if not e:
            return (f"event: « {text} » ne désigne pas un événement de ce jeu (ou en désigne plusieurs) ; ceux du "
                    "jeu : " + ", ".join(r["key"] for r in rows))
        where = f"Ensuite ({e['need']}) : {e['how']}."
        if self.r.event_state(e["key"]):
            return f"event {e['key']}: déjà débloqué. {where}"
        why = self.r.event_unlock(e["key"])
        if why:
            return f"event {e['key']}: pas débloqué : {why}"
        self.tick(2)
        if self.journal:
            tmp = self.states / "event.tmp"
            self.emu.save_state(tmp)
            self.journal.state_loaded(tmp.read_bytes())
            tmp.unlink(missing_ok=True)
        if not self.r.event_state(e["key"]):
            return f"event {e['key']}: écrit, mais le jeu ne le montre pas débloqué : dis-le au propriétaire"
        return f"event {e['key']}: débloqué, {legends.unlocked(self.name, e)}. {where}"

    def save(self, path):
        self.emu.save_state(path)

    # (the named states an agent makes with ./g save: at most this many per game; past it the least useful go to the
    # recycle bin. Emerald's agent had made 2700 of them in a month.)
    STATES_KEPT = 50

    def kept_names(self):
        """The state names memoire.md or ordres.md cite (agent/<game>/): never pruned."""
        text = ""
        for f in ("memoire.md", "ordres.md"):
            try:
                text += (ROOT / "agent" / self.name / f).read_text(encoding="utf-8") + "\n"
            except OSError:
                pass
        return {p.stem for p in self.states.glob("*.state")
                if re.search(r"(?<![\w-])" + re.escape(p.stem) + r"(?![\w-])", text)}

    def state_used(self, name):
        """A named state loaded: when (runtime use, states-used.json beside the states), for prune_states."""
        f = self.states / "states-used.json"
        try:
            used = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            used = {}
        used[name] = time.time()
        f.write_text(json.dumps(used), encoding="utf-8")

    def prune_states(self, just):
        """Past STATES_KEPT named states, the least useful go to the recycle bin: the ones neither cited in
        memoire.md / ordres.md nor just saved, the longest ago saved or loaded first. autosave is no named state.
        Returns the names removed."""
        named = [p for p in self.states.glob("*.state") if p.stem != "autosave"]
        if len(named) <= self.STATES_KEPT:
            return []
        try:
            used = json.loads((self.states / "states-used.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            used = {}
        keep = self.kept_names() | {just}
        last = lambda p: max(p.stat().st_mtime, used.get(p.stem, 0))   # noqa: E731
        spare = sorted((p for p in named if p.stem not in keep), key=last)
        out = spare[:len(named) - self.STATES_KEPT]
        to_recycle_bin(out)
        for _ in range(20):   # (what really went: the last file can still show for a moment after the call)
            if not any(p.exists() for p in out):
                break
            time.sleep(0.05)
        out = [p for p in out if not p.exists()]
        if out:
            for p in out:
                used.pop(p.stem, None)
            (self.states / "states-used.json").write_text(json.dumps(used), encoding="utf-8")
        return [p.stem for p in out]

    @GAME.op("save", args=lambda c: (c["name"],))
    def save_named(self, name):
        """`./g save name`: the state, then the pruning (said in the answer, with how to keep one)."""
        self.save(self.states / f"{name}.state")
        gone = self.prune_states(name)
        if not gone:
            return f"saved {name}"
        shown = ", ".join(gone[:8]) + (f" (+{len(gone) - 8})" if len(gone) > 8 else "")
        return (f"saved {name} ; {self.STATES_KEPT} sauvegardes au plus : retirée(s), les moins utiles (ni citées dans "
                f"memoire.md, ni sauvées ou chargées récemment) : {shown}. Pour en garder une, cite son nom dans "
                "memoire.md")

    @GAME.op("load", args=lambda c: (c["name"],))
    def op_load(self, name):
        """`./g load name`: a named state, noted as used (for prune_states)."""
        self.load(self.states / f"{name}.state")
        self.state_used(name)
        return f"loaded {name}"

    def autosave_now(self):
        """The game's own save point (after every command, and when the emulator stops), with its picture for
        the game menu."""
        if self.rp:
            return
        self.save(self.autosave)
        if self.journal:
            self.journal.autosaved()
        try:
            Image.fromarray(self.rgb()).save(self.states / "resume.webp", "WEBP", lossless=True, quality=80, method=4)
        except Exception:  # noqa: BLE001
            pass
