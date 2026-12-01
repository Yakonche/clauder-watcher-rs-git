"""Gen 3 reader, text and windows: the text printers, Ruby / Sapphire's windows, yes / no questions, the
message box, the menu cursor, ROM strings and the START menu's labels."""
import games
import numpy as np

from ram3_base import decode
from ram3_layouts import MENU, POKEMON, RS_MENU, RS_WINDOW, TASK, TEXT_PRINTER, WINDOW


class TextMixin:
    # text and menus --------------------------------------------------------------------------
    def texts(self, finished=False):
        """Strings of the text printers (dialogue, battle messages, menus): (window, active, text)."""
        if self.lay.get("static"):
            return self.texts_rs()
        out, seen = [], set()
        field = self.callback2() == self.s("CB2_OVERWORLD") & ~1
        call = "EXECUTEMATCHCALL" in self.active_tasks()   # (the call's window covers the message box)
        # a finished call's printers: number -> where it pointed once the call was over (None: not seen since)
        dead = self.__dict__.setdefault("_call_printers", {})
        # sTextPrinters[window] keeps the last string printed letter by letter in each window. Texts
        # printed at once (menus, prompts) go through a temporary printer that is not kept: they are
        # only on the screenshot.
        printers = self.bus.bytes(self.s("sTextPrinters"), 32 * TEXT_PRINTER.size)
        for i in range(32):
            ptr = TEXT_PRINTER.get(printers, "currentChar", TEXT_PRINTER.size * i)
            if not (0x02000000 <= ptr < 0x0A000000) or ptr in seen:
                continue
            seen.add(ptr)
            p = TEXT_PRINTER.read(printers, TEXT_PRINTER.size * i)
            active, window = p["active"], p["windowId"]
            if window == 0 and call:
                continue
            if self._dead_call_printer(dead, i, ptr, call):
                continue  # a finished call's printer: its window number is someone else's now
            if not self.window_visible(window):
                continue  # closed message box, or a window of another screen
            w = WINDOW.read(self.bus.bytes(self.s("gWindows") + WINDOW.size * window, WINDOW.size))
            if p["currentX"] > 8 * w["width"] or p["currentY"] >= 8 * w["height"]:
                continue  # its pen is out of the window: an older window of that number (a call's, under a menu)
            if not active and not field and not self.in_battle() and not finished and not self.mart_goods():
                continue   # (a Poké Mart's finished messages are shown on its goods screen)
            text = self.string_at(ptr, active)
            if text and not active and not field and ptr < 0x08000000 and text[0].islower():
                continue  # (a finished RAM text cut at its start: its buffer was reused, FRLG's item PC screen)
            if text and window == 0 and not active:
                text = self.script_message(text)
            if text:
                out.append((window, active, text))
        # two printers can point into the same buffer: keep a text only if no other one contains it
        return [t for t in out if not any(t[2] != o[2] and t[2] in o[2] for o in out)]

    @staticmethod
    def _dead_call_printer(dead, i, ptr, call):
        """texts: printer i is a finished PokéNav call's (still where it pointed once the call was over). Keeps `dead`
        (printer number -> that address, None: not seen since) up to date."""
        if call:
            dead[i] = None
            return False
        if i not in dead:
            return False
        if dead[i] is None:
            dead[i] = ptr
        if dead[i] == ptr:
            return True
        del dead[i]   # (printing again)
        return False

    def script_message(self, text):
        """The message box's finished `text`, or the whole ROM text it ends when the waiting script printed that one
        just before calling a special (its buffer was reused since: the PC menu's "PC de <player>")."""
        try:
            ptr = self.bus.u32(self.s("sGlobalScriptContext") + 8)
        except KeyError:
            return text
        if not 0x08000000 <= ptr < 0x0A000000:
            return text
        b = self.bus.bytes(ptr - 10, 10)
        if b[0] != 0x67 or b[5] != 0x66 or b[6] != 0x25 or b[9] != 0x27:
            return text
        full = self.rom_text(int.from_bytes(b[1:5], "little"))
        full = full.strip() if full else ""
        return full if full != text and full.endswith(text) else text

    def string_at(self, ptr, active):
        """The string a printer is at: from the previous terminator to currentChar, plus the rest of it
        while still printing (a finished printer's currentChar is past the terminator)."""
        try:
            back = self.bus.bytes(max(ptr - 400, ptr & 0xFF000000), min(400, ptr & 0xFFFFFF))
            tail = self.bus.bytes(ptr, 300) if active else b""
        except ValueError:
            return ""
        end = ptr
        if back.endswith(b"\xff"):
            back, end = back[:-1], ptr - 1
        head = back[back.rfind(b"\xff") + 1:]
        if 0x08000000 <= ptr < 0x0A000000 and head:
            # a ROM string after other data (no terminator before it: the PokéNav call's "…………" follows a table)
            # starts where a ROM pointer points: the farthest such address
            refs = self.rom_refs()
            i = int(np.searchsorted(refs, end - len(head)))
            if i < len(refs) and refs[i] <= end:
                head = head[int(refs[i]) - (end - len(head)):]
        # a RAM buffer may follow other data instead of a terminator: three 0x00 (spaces) in a row never
        # happen in a message, so the string starts after the last such run
        gap = head.rfind(b"\x00\x00\x00")
        if gap >= 0:
            head = head[gap + 3:]
        # a paragraph break (0xFB) clears the message box: what came before is no longer on screen. A printer that
        # stopped right after one (waiting for A) still shows the paragraph it ends; a printing one shows the rest of
        # its own paragraph, not the next ones
        if head.endswith(b"\xfb"):
            head, tail = head[:-1], b""
        elif b"\xfb" in tail:
            tail = tail[:tail.index(b"\xfb")]
        head = head[head.rfind(b"\xfb") + 1:]
        return decode(head + tail).strip()

    def rom_refs(self):
        """Sorted ROM addresses some aligned ROM word points to (where the ROM's strings start, among others)."""
        if not hasattr(self, "_rom_refs"):
            rom = self.rom_bytes()
            u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4")
            self._rom_refs = np.unique(u[(u >= 0x08000000) & (u < 0x08000000 + len(rom))])
        return self._rom_refs

    def active_tasks(self):
        names = []
        tasks = self.bus.bytes(self.s("gTasks"), 16 * TASK.size)
        for i in range(16):
            if TASK.get(tasks, "isActive", TASK.size * i):
                f = TASK.get(tasks, "func", TASK.size * i) & ~1
                names.append(self.funcs.get(f, f"{f:#x}"))
        return names

    def battle_yes_no(self):
        """A battle script's yes / no box (the same commands at gBattlescriptCurrInstr in R/S, E and FRLG): `yesnobox`
        0x67 ("Will AA change POKéMON?") once it reads input (gBattleCommunication[0] = 1); `yesnoboxlearnmove` 0x5A
        ("Delete a move to make room for EMBER?") and `yesnoboxstoplearningmove` 0x5B while their box shows (on the
        battle screen: its YES / NO text drawn). The cursor is gBattleCommunication[1]. None otherwise."""
        try:
            p, comm = self.bus.u32(self.s("gBattlescriptCurrInstr")), self.s("gBattleCommunication")
        except KeyError:
            return None
        op = self.bus.u8(p) if 0x08000000 <= p < 0x0A000000 else 0
        k, names = self.bus.u8(comm + 1), self.yes_no_labels() or ["YES", "NO"]
        if op == 0x67 and self.bus.u8(comm) == 1:
            pass
        elif not (op in (0x5A, 0x5B) and self.callback2() == self.s("BattleMainCB2") & ~1 and any(
                t.upper().split("\n") == [n.upper() for n in names] for _, _, t in self.texts())):
            return None
        return f"yes_no (cursor {k + 1}/2 = {names[k]} ; {' / '.join(names)})" if k < 2 else None

    def rs_forget_move(self):
        """Ruby / Sapphire: the summary screen in its select move mode (a fifth move to learn): its struct at 0x02018000
        {party +0, monIndex +9, mode +0xB = 2, selectedMoveIndex +0x79}, the new move gMoveToLearn:
        `forget_move (cursor 1/5 = SCRATCH ; SCRATCH / ... / EMBER ; ...)`. None in the other modes."""
        s = 0x02018000
        mons = self.bus.u32(s)
        if self.bus.u8(s + 0xB) != 2 or not 0x02000000 <= mons < 0x03008000:
            return None
        m, new = self.pokemon(mons + POKEMON.size * self.bus.u8(s + 9)), self.bus.u16(self.s("gMoveToLearn"))
        if not m or not 0 < new < len(self.moves):
            return None
        labels, k = [mv["name"] for mv in m["moves"]] + [self.local(self.moves[new])], self.bus.u8(s + 0x79)
        if k >= len(labels):
            return None
        return (f"forget_move (cursor {k + 1}/{len(labels)} = {labels[k]} ; {' / '.join(labels)} ; press \"a\" : "
                f"oublier ce move (le dernier : ne pas apprendre {labels[-1]}), \"b\" : ne pas l'apprendre)")

    def battle_controller(self):
        return self.funcs.get(self.bus.u32(self.s("gBattlerControllerFuncs")) & ~1, "")

    # field message box, menus / intro speech, battle text
    RS_WINDOWS = ("gFieldMessageBoxWindow", "gMenuWindow", "gWindowTemplate_Contest_MoveDescription")
    RS_WAIT_BUTTON = 8  # struct Window state (u8 +0x16): 0 unused, 1-3 / 5... printing, 8 waits for A

    def rs_windows(self):
        """Ruby / Sapphire: (index, address) of each text window that has a text and some tile of its area drawn."""
        out = []
        battle = self.in_battle()
        for i, sym in enumerate(self.RS_WINDOWS):
            if battle and i < 2:  # the field windows keep their last text under the battle screen
                continue
            try:
                w = self.s(sym)
            except KeyError:
                continue
            win = RS_WINDOW.read(self.bus.bytes(w, RS_WINDOW.size))
            ptr, tpl = win["text"], win["template"]
            if not (0x02000000 <= ptr < 0x0A000000 and 0x02000000 <= tpl < 0x0A000000):
                continue
            bg = self.bus.u8(tpl)   # (its WindowTemplate's background)
            left, top, width, height = win["tilemapLeft"], win["tilemapTop"], win["width"], win["height"]
            # the window often spans the whole screen (the message box is its bottom rows): any drawn row
            if any(self.area_drawn(bg, left, row, width, 1) for row in range(top, top + height)):
                # the menu window: its last text's row (the pen, left / top in pixels), a closed yes / no box's
                # "NO" is not read under the next message
                x, y = win["left"] // 8, win["top"] // 8
                if i == 1 and x < 30 and y < 20 and not self.area_drawn(bg, x, y, 3, 1):
                    continue
                out.append((i, w))
        return out

    def rs_state(self, w):
        """'wait' (A wanted), 'print' (still drawing) or '' (done / unused) for an RS window."""
        win = RS_WINDOW.read(self.bus.bytes(w, RS_WINDOW.size))
        state = win["state"] & 0xFF   # (its low byte)
        if state == self.RS_WAIT_BUTTON:
            return "wait"
        if not state:
            return ""
        try:
            at = self.bus.u8(win["text"] + win["textIndex"])
        except ValueError:
            return ""
        return "" if at == 0xFF else "print"

    def text_printing(self):
        """Some text is still being drawn."""
        if self.lay.get("static"):
            return any(self.rs_state(w) == "print" for _, w in self.rs_windows())
        printers = self.bus.bytes(self.s("sTextPrinters"), 32 * TEXT_PRINTER.size)
        for i in range(32):
            p = TEXT_PRINTER.size * i
            # active, state 0 = handle char
            if TEXT_PRINTER.get(printers, "active", p) and TEXT_PRINTER.get(printers, "state", p) == 0:
                return True
        return False

    def text_waiting(self):
        """A text printer / window waits for A."""
        if self.lay.get("static"):
            return any(self.rs_state(w) == "wait" for _, w in self.rs_windows())
        printers = self.bus.bytes(self.s("sTextPrinters"), 32 * TEXT_PRINTER.size)
        for i in range(32):
            p = TEXT_PRINTER.size * i
            if TEXT_PRINTER.get(printers, "active", p) and TEXT_PRINTER.get(printers, "state", p) != 0:
                return True
        return False

    def message_box_visible(self):
        if self.lay.get("static"):
            return any(i == 0 for i, _ in self.rs_windows())
        return self.window_visible(0)  # window 0 = message box

    def rs_question(self):
        """Ruby / Sapphire, a yes / no box up outside the scripts (the clock's "Is this the correct time?"): the
        question was printed in the menu window, then the box's labels over its pointer; it is left only in the
        tiles. The code that gave the running task its function keeps, in the same literal pool as that function's
        address, the question's address: a ROM text ending with "?" near the word (task function | 1). None when
        there is none, or when a window already shows a question."""
        mc = self.menu_cursor()
        if not mc or mc[1] != 2:
            return None
        rom = self.rom_bytes()
        if not rom:
            return None
        if not hasattr(self, "_rs_questions"):
            self._rs_questions = {}
        tasks = self.bus.bytes(self.s("gTasks"), 16 * TASK.size)
        for i in range(16):
            if not TASK.get(tasks, "isActive", TASK.size * i):
                continue
            f = TASK.get(tasks, "func", TASK.size * i) & ~1
            if f not in self._rs_questions:
                self._rs_questions[f] = self._rs_task_question(rom, f)
            if self._rs_questions[f]:
                return self._rs_questions[f]
        # else the field box's buffer (the save's "Would you like to save the game?": copied there, then printed
        # through the menu window; the field box's own index is left from its last text)
        try:
            raw = self.bus.bytes(self.bus.u32(self.s("gFieldMessageBoxWindow") + RS_WINDOW.offset("text")), 300)
        except (KeyError, ValueError):
            return None
        end = raw.find(b"\xff")
        text = decode(raw[raw.rfind(b"\xfb", 0, max(end, 0)) + 1:end]).replace("\n", " ").strip() if end > 0 else ""
        return text if text.endswith("?") and len(text) > 8 else None

    def _rs_task_question(self, rom, f):
        """rs_question's search for a task function f: the question text (a ROM text ending with "?") among the words
        near an aligned copy of (f | 1) in the ROM; None when there is none."""
        key = (f | 1).to_bytes(4, "little")
        k = rom.find(key)
        while k >= 0:
            at, k = k, rom.find(key, k + 1)
            if at % 4:
                continue
            for j in range(max(0, at - 0x20), min(len(rom) - 4, at + 0x20), 4):
                v = int.from_bytes(rom[j:j + 4], "little")
                text = self.rom_text(v) if 0x08000000 <= v < 0x08000000 + len(rom) else None
                if text and text.rstrip().endswith("?") and len(text) > 8:
                    return text.replace("\n", " ").strip()
        return None

    def yes_no_labels(self):
        """The yes / no box's two labels: the ROM's "YES\\nNO" text (French "OUI\\nNON") that the code points to
        (other copies are not used); [] when not found."""
        if hasattr(self, "_yes_no"):
            return self._yes_no
        self._yes_no = []
        rom = self.rom_bytes()

        def enc(s):   # (capitals and a line break: the Gen 3 charset)
            return bytes(0xBB + ord(c) - 65 if c != "\n" else 0xFE for c in s) + b"\xff"
        for word in ("OUI\nNON", "YES\nNO"):
            e = enc(word)
            i = rom.find(e)
            while i >= 0:
                if (0x08000000 + i).to_bytes(4, "little") in rom:
                    self._yes_no = word.split("\n")
                    return self._yes_no
                i = rom.find(e, i + 1)
        return self._yes_no

    def rs_yes_no(self):
        return self.rs_labels(2)

    def rs_labels(self, count):
        """Ruby / Sapphire, a small menu box (yes / no, the intro's boy / girl and names): its labels, top
        first. Each label is printed alone in the menu window, the last one stays its text (its index just past
        it), and the box's labels follow each other in the ROM: the `count` strings ending with that one.
        [] when not known."""
        try:
            w = self.s("gMenuWindow")
        except KeyError:
            return []
        win = RS_WINDOW.read(self.bus.bytes(w, RS_WINDOW.size))
        p, idx = win["text"], win["textIndex"]
        rom = self.rom_bytes()
        o = p - 0x08000000
        if not 2 <= o < len(rom) or rom[o - 1] != 0xFF:
            return []
        last = self.rom_text(p)
        if not last or idx != rom.index(b"\xff", o) - o + 1:
            return []
        out, end = [last], o - 1
        while len(out) < count:
            start = rom.rfind(b"\xff", max(0, end - 24), end) + 1
            if start <= 0:
                return []
            t = self.rom_text(0x08000000 + start)
            if not t:
                return []
            out.insert(0, t)
            end = start - 1
        if any(len(t) > 14 or "\n" in t for t in out):
            return []
        return out

    def texts_rs(self):
        """Ruby / Sapphire: struct Window (RS_WINDOW: state, textIndex, text, template...) of the field message box, the
        menu window and the battle text box; the template gives the background, the window its tilemap area."""
        out = self.texts_rs_windows()
        # a question left only in the tiles (the clock's): it replaces the field box's stale text under that screen
        if not any(t.rstrip().endswith("?") for _, _, t in out):
            q = self.rs_question()
            if q:
                field = self.callback2() == self.s("CB2_OVERWORLD") & ~1
                out = [(0, 1, q)] + [x for x in out if x[0] != 0 or field]
        return out

    def texts_rs_windows(self):
        out = []
        for i, w in self.rs_windows():
            win = RS_WINDOW.read(self.bus.bytes(w, RS_WINDOW.size))
            ptr, idx = win["text"], win["textIndex"]
            try:
                full = self.bus.bytes(ptr, 600)
            except ValueError:
                continue
            end = full.find(b"\xff")
            end = len(full) if end < 0 else end
            # the paragraph being printed (0xFB clears the box): from the previous break to the next one
            start = full.rfind(b"\xfb", 0, min(idx, end)) + 1
            stop = full.find(b"\xfb", min(idx, end))
            text = decode(full[start:stop if 0 <= stop < end else end]).strip()
            # a window left pointing at a reused buffer (the menu window on the field) reads as noise
            ink = [ch for ch in text if not ch.isspace()]
            plain = sum(ch.isalnum() or ch in ".,!?'’…-:/()" for ch in ink)
            if ink and idx <= end + 1 and plain >= 0.85 * len(ink) and "     " not in text:
                out.append((i, int(win["state"] != 0), text))
        return out

    def area_drawn(self, bg, left, top, width, height):
        """Some tile of this area of the background's tilemap is drawn (a closed box is cleared)."""
        if bg > 3 or not width or not self.bus.u16(0x04000000) >> (8 + bg) & 1:  # DISPCNT: background enabled?
            return False
        sbb = (self.bus.u16(0x04000008 + 2 * bg) >> 8) & 0x1F  # BGxCNT: screen base block
        row = self.bus.bytes(0x06000000 + sbb * 0x800 + 2 * (32 * (top + height // 2) + left), 2 * width)
        return any(int.from_bytes(row[i:i + 2], "little") & 0x3FF for i in range(0, len(row), 2))

    def window_exists(self, window):
        return window < 32 and self.bus.u32(self.s("gWindows") + WINDOW.size * window + WINDOW.offset("tileData")) != 0

    def window_visible(self, window):
        """The window exists and its area of the background tilemap is drawn (a closed message box keeps
        its window but its tiles are cleared). Window template: bg, tilemapLeft, tilemapTop, width, height."""
        if not self.window_exists(window):
            return False
        w = WINDOW.read(self.bus.bytes(self.s("gWindows") + WINDOW.size * window, WINDOW.size))
        bg, left, top, width, height = w["bg"], w["tilemapLeft"], w["tilemapTop"], w["width"], w["height"]
        if bg > 3 or not self.bus.u16(0x04000000) >> (8 + bg) & 1:  # DISPCNT: background enabled?
            return False
        sbb = (self.bus.u16(0x04000008 + 2 * bg) >> 8) & 0x1F  # BGxCNT: screen base block
        y = top + height // 2
        row = self.bus.bytes(0x06000000 + sbb * 0x800 + 2 * (32 * y + left), 2 * width)
        drawn = [(left + i // 2, int.from_bytes(row[i:i + 2], "little") & 0x3FF) for i in range(0, len(row), 2)]
        drawn = [(x, tile) for x, tile in drawn if tile]
        if not drawn:
            return False
        # (columns another existing window of this background covers, its frame included, are its tiles unless they
        # are this window's own (baseBlock +6, one tile each): the mailbox's mail list over the closed message box's
        # middle row; a PokéNav call's window is drawn over the message box's area)
        base = w["baseBlock"]
        table = self.bus.bytes(self.s("gWindows"), WINDOW.size * 32)
        for k, t in enumerate(WINDOW.read_array(table, 32)):
            if k == window or not t["tileData"]:
                continue
            if t["bg"] == bg and t["tilemapTop"] - 1 <= y <= t["tilemapTop"] + t["height"]:
                drawn = [(x, tile) for x, tile in drawn
                         if not t["tilemapLeft"] - 1 <= x <= t["tilemapLeft"] + t["width"]
                         or base <= tile < base + width * height]
                if not drawn:
                    return False
        return True

    def menu_cursor(self):
        """Standard menus (yes/no, multichoice, start menu...) share sMenu {left, top, cursorPos,
        minCursorPos, maxCursorPos, windowId, ...}; one is open while its window exists.
        Returns (cursor, number of options) or None."""
        try:
            m = self.s("gMenu" if self.lay.get("static") else "sMenu")
        except KeyError:
            return None
        menu_layout = RS_MENU if self.lay.get("static") else MENU
        menu = menu_layout.read(self.bus.bytes(m, menu_layout.size))
        if self.lay.get("static"):  # Ruby / Sapphire: struct Menu {left, top, cursorPos, min, max, width, height}
            left, top, width, height = menu["left"], menu["top"], menu["width"], menu["height"]
            # yes / no boxes leave width and height at 0: their top-left corner then
            if not self.area_drawn(0, left, top, max(width, 1), max(height, 1)):
                return None
            # gMenu stays after its box is gone: a box is there when its left border is (the same tile at its
            # first two rows, not the one beside it); the trainer card drew its own text there ("choice")
            if not self.rs_frame(left, top):
                return None
        else:
            window = menu["windowId"]
            if window == 0 or not self.window_visible(window):
                return None
        cursor, lo, hi = menu["cursorPos"], menu["minCursorPos"], menu["maxCursorPos"]
        if not (0 <= lo <= cursor <= hi < 16):
            return None
        return cursor - lo, hi - lo + 1

    def screen_black(self):
        """The backgrounds' palette is all black (a fade: the battle's transition, a door): a menu box still in the
        tilemap is not on screen (Sapphire's first battle: the starter's YES / NO read as a choice on black)."""
        return not any(self.bus.bytes(0x05000000, 0x200))

    def rs_frame(self, left, top):
        """Ruby / Sapphire: BG0's tiles at (left, top), (left, top + 1), (left + 1, top) look like a box's left
        border (the start menu, yes / no: tile 0x25E twice, then a letter)."""
        if left > 30 or top > 18:
            return False
        sbb = (self.bus.u16(0x04000008) >> 8) & 0x1F

        def tile(x, y):
            return self.bus.u16(0x06000000 + sbb * 0x800 + 2 * (32 * y + x)) & 0x3FF
        t = tile(left, top)
        return bool(t) and tile(left, top + 1) == t and tile(left + 1, top) != t

    def rom_bytes(self):
        if not hasattr(self, "_rom"):
            try:
                self._rom = games.rom_path(self.name).read_bytes()
            except OSError:
                self._rom = b""
        return self._rom

    def rom_text(self, v):
        """A text of the ROM at the address v (0x08...), decoded; None when there is none."""
        rom = self.rom_bytes()
        o = v - 0x08000000
        if not 0 <= o < len(rom):
            return None
        e = rom.find(b"\xff", o, o + 64)
        return decode(rom[o:e + 1]) if e > 0 else None

    def menu_actions(self, first, second):
        """Address of a ROM table of {text, function} (8 bytes an entry) whose first two texts are `first` and
        `second` (compared without accents, in capitals); 0 when there is none."""
        rom = self.rom_bytes()
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4")
        ptr = (u >= 0x08000000) & (u < 0x08000000 + len(rom))
        odd = (u & 1) == 1
        cand = np.flatnonzero(ptr[:-3] & ptr[1:-2] & odd[1:-2] & ptr[2:-1] & ptr[3:] & odd[3:]).tolist()

        def plain(s):
            return (s or "").upper().replace("É", "E").replace("é", "E")
        for c in cand:
            if plain(self.rom_text(int(u[c]))) == first and plain(self.rom_text(int(u[c + 2]))) == second:
                return 0x08000000 + 4 * c
        return 0

    def start_menu_labels(self):
        """The start menu's entries, top first ([] when not known): the game keeps the actions it shows (their
        numbers) in RAM; their texts are in a ROM table {text, function} found by its first two texts (POKéDEX,
        POKéMON); an empty text is the player's name."""
        fr = self.lay.get("badge1") == 0x820   # (FireRed / LeafGreen: their own names)
        try:
            n = self.bus.u8(self.s("sNumStartMenuItems" if fr else "sNumStartMenuActions"))
            at = self.s("sStartMenuOrder" if fr else "sCurrentStartMenuActions")
        except KeyError:
            return []
        if not 0 < n <= 10:
            return []
        if not hasattr(self, "_start_table"):
            self._start_table = self.menu_actions("POKEDEX", "POKEMON")
        if not self._start_table:
            return []
        out = []
        for a in self.bus.bytes(at, n):
            if a > 12:
                return []
            t = self.rom_text(int.from_bytes(self.rom_bytes()[self._start_table - 0x08000000 + 8 * a:][:4], "little"))
            out.append(t if t else decode(self.bus.bytes(self.sb2(), 8)) if t == "" else "?")
        return out
