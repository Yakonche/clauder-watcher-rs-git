"""The Game's dialogue: ./g text (A through messages, quoting them), the screen's settling, Gen 3's text
printers and scripts. A mixin of server.Game (moved out of server.py as it was)."""
import re

import ram
from opreg import GAME

# a box line ending with one of these ends its sentence
SENTENCE_END = tuple(".!?…:;»\"')]」』。！？")
# a line starting with a speaker's name ("ARBITRE: Le vainqueur…", "PROF.ORME: Veux-tu…")
SPEAKER = re.compile(r"^[A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þé.'’ -]*:\s")


def quote_lines(lines):
    """The dialogue lines read (`./g text`'s "lu :") as running text: the games break their sentences over the box's
    lines anywhere ("Le TENTACOOL" / "ennemi est K.O!"; Frontier trainers in capitals: "JE VAIS ETRE" / "INVINCIBLE"),
    so a line goes on after a space; a word cut by a hyphen is joined back ("TOUR CEN-" / "DREE"). " / " only before
    another speaker after a line with no end punctuation ("UNE MAUVIETTE" / "ARBITRE: Le vainqueur…"). (Measured on
    5 000 quotes of the agents: the case of the words did not tell a sentence going on, mostly.)"""
    out = lines[0] if lines else ""
    for prev, nxt in zip(lines, lines[1:]):
        out += line_join(prev, nxt) + nxt
    return out


def line_join(prev, nxt):
    if prev.endswith("-") and prev[-2:-1].isalpha():
        return ""
    if SPEAKER.match(nxt) and not prev.endswith(SENTENCE_END):
        return " / "
    return " "


def new_box_lines(prev, cur):
    """Gen 1/2's message box between two reads (an A press between them): its two lines `cur` against `prev`. The
    same box: nothing new; the same box whose second line printed since: that line. Scrolled up (its first line is
    the second one before): only the second line is new. Else a new box: both lines, even one written the same as
    before ("TOGEPI gagne / 178 Points EXP!" then "FOUINAR gagne / 178 Points EXP!": the second "178 Points EXP!" was
    dropped while lines were compared with the last 4 read, as "lance" in "FOUINETTE / lance / CHARGE!")."""
    if not cur:
        return []
    if not prev:
        return cur
    if cur == prev:
        return []
    if prev[1] and cur[0] == prev[1]:
        return cur[1:]
    if cur[0] == prev[0] and cur[1].startswith(prev[1]):
        return cur[1:]   # (the box's second line printed since the last read)
    # (a new box with the same first line: "JASMINE CHAMPION / veut se battre!" then "JASMINE CHAMPION / envoie")
    return cur


class TextMixin:
    def tiles(self):
        return self.r.tiles()

    def settle(self, quiet=20, max_frames=600):
        """Tick until the tile buffer stops changing for `quiet` frames (Gen 3: until text stops printing)."""
        if self.gen == 3:
            self.tick(quiet)
            self.wait_printing(max_frames)
            return
        # (the ▼ of a box waiting for A blinks every 16 frames (0xEE <-> the border or a blank): not a change, else
        # every page of text waited the whole max_frames, 10 s; seen 2026-11-30 in Crystal)
        same = lambda a, b: a == b or all(x == y or x == 0xEE or y == 0xEE for x, y in zip(a, b))  # noqa: E731
        last, still = self.tiles(), 0
        for _ in range(max_frames // 2):
            self.tick(2)
            cur = self.tiles()
            still = still + 2 if same(cur, last) else 0
            last = cur
            if still >= quiet:
                return

    def has_text(self):
        rows = self.r.screen_text()
        # the bottom message box with something in it (short lines like "Okay..." count too)
        box = rows[12].startswith("┌") and rows[17].startswith("└")
        return ram.has_text(rows) or (box and sum(ch.isalnum() for r in rows[13:17] for ch in r[1:19]) >= 2)

    @GAME.op("text", args=lambda c: (int(c.get("n", 20)),))
    def advance_text(self, n):
        """Press A through dialogue; the result also quotes what was said (the agent only sees the end)."""
        self.said, self.box_rows = [], None
        res = self.advance_text3(n) if self.gen == 3 else self.advance_text12(n)
        if self.gen == 3 and res.startswith("menu/choice visible"):
            self.note_text(final=True)   # (the question above the menu: its printer has finished)
        if self.said:
            quote = quote_lines(self.said)
            res += " | lu : " + (quote if len(quote) < 700 else "…" + quote[-700:])
        return res

    def note_text(self, final=False):
        """Remember the dialogue lines on screen, once each, in order (for advance_text)."""
        lines = self.printer_lines3(final) if self.gen == 3 else self.new_box_lines12()
        for ln in lines:
            if "│" in ln or "▶" in ln:  # a menu box (FIGHT/ITEM...), not dialogue
                continue
            ln = ln.replace("·", " ").strip(" ▼")
            # (Gen 3 keeps every line of a scrolling message in the printer: compare with all of them; Gen 1/2's
            # lines are already only the new ones of the box)
            if sum(ch.isalnum() for ch in ln) < 2 or (self.gen == 3 and ln in self.said):
                continue
            if self.said and ln.startswith(self.said[-1]):  # the same line, read while it was printing
                self.said[-1] = ln
            else:
                self.said.append(ln)

    def printer_lines3(self, final):
        """Gen 3: the text printers' lines. Active printers; finished ones too while their box waits for A (a
        message's last paragraph: a field script's message box (window 0), a PokéNav call) or a menu waits under
        them (`final`: its question)."""
        call = "EXECUTEMATCHCALL" in self.r.active_tasks()
        box = final or call or (self.r.callback2() == self.r.s("CB2_OVERWORLD") & ~1 and self.script_running())
        texts = self.r.texts(finished=True) if final and not self.r.lay.get("static") else self.r.texts()
        return [ln.strip() for window, active, text in texts
                if active or (box and (call or window == 0)) for ln in text.split("\n") if ln.strip()]

    def new_box_lines12(self):
        """Gen 1/2: the lines of the message box (rows 14 and 16) not read yet, from what the box showed at the last
        read (`box_rows`, one read per A press)."""
        cur = self.box_lines12()
        prev, self.box_rows = getattr(self, "box_rows", None), cur
        return new_box_lines(prev, cur)

    def box_lines12(self, rows=None):
        """Gen 1/2: the message box's two lines (rows 14 and 16, between the borders; full charset: "'s" is one
        tile), None when no box starts on row 12."""
        rows, t = rows or self.r.screen_text(), self.r.tiles()
        if not rows[12].startswith("┌"):
            return None
        if self.r.jp:  # one char per tile, ゛/゜ taken from the row above
            cur = [rows[r][1:19] for r in (14, 16)]
        else:
            cur = ["".join(self.r.chars.get(t[r * 20 + c], "·") for c in range(1, 19)) for r in (14, 16)]
        return [ln.replace("·", " ").strip(" ▼") for ln in cur]

    def field_message12(self):
        """Gen 1/2, walking: a message box open over the field (the Repel wore off, a trainer saw the player, a phone
        call, a poisoned Pokémon fainted): its text once printed ("" when it shows none), None without a box. walk
        pressed on into it, and every goto after it waited its whole time out (~17 s) to say "stopped at": an agent's
        chain of goto / walk looked hung (seen 2026-12-05 in Crystal, "Effet du REPOUSSE terminé.")."""
        rows = self.r.screen_text()
        if not (rows[12].startswith("┌") and rows[17].startswith("└")):
            return None
        for _ in range(6):   # (Yellow, Green: the box opens empty, its letters come some frames later)
            self.settle()
            said = quote_lines([ln for ln in self.box_lines12() or [] if sum(ch.isalnum() for ch in ln) >= 2])
            if said:
                break
            self.tick(4)
        return said

    def advance_text12(self, n):
        """Press A through dialogue up to n times; stop at menus (cursor ▶) or when the box closes."""
        # (Gen 2's PC box list has a sprite for its cursor: no ▶, but A there opens a Pokémon's menu)
        menu = lambda: 0xED in self.tiles() or bool(getattr(self.r, "storage_cursor", lambda: None)())  # noqa: E731
        for i in range(n):
            self.settle()
            self.note_text()
            if menu():
                return f"menu/choice visible after {i} presses"
            if not self.has_text():
                # may be a fade/transition between boxes: give it time before giving up
                self.tick(120)
                self.settle()
                if menu():
                    return f"menu/choice visible after {i} presses"
                if not self.has_text():
                    return f"no text after {i} presses"
            self.press("a", hold=6, after=6)
        self.settle()
        return f"pressed A {n} times"

    def wait_printing(self, max_frames=400):
        """Until no text printer is still drawing characters (state 0 = handle char)."""
        for _ in range(max_frames // 4):
            if not self.r.text_printing():
                return
            self.tick(4)

    def script_running(self):
        try:  # Ruby / Sapphire: sScriptContext1Status
            sym = "sScriptContext1Status" if self.r.lay.get("static") else "sGlobalScriptContextStatus"
            v = self.r.bus.u8(self.r.s(sym))
        except (KeyError, ValueError):
            return False
        return v in (0, 1)  # running / waiting (2 = shut down)

    def waiting_text(self):
        """A printer waits for A (active, not drawing), or a script runs with a message on screen (the
        end of a message waits in the script). A script without message (clock, naming screen...) is
        left alone: A there would answer for the player."""
        if self.r.text_waiting():
            return True
        # Emerald's PokéNav calls (a trainer calls while the player walks): their printer is not kept, the
        # call's task waits for A after each part, then closes the box
        if self.gen == 3 and "EXECUTEMATCHCALL" in self.r.active_tasks():
            return True
        if self.gen == 3 and self.r.shop_message():   # (a Poké Mart's message on its goods screen: its task waits)
            return True
        on_field = self.r.callback2() == self.r.s("CB2_OVERWORLD") & ~1
        return on_field and self.script_running() and self.r.message_box_visible()

    def advance_text3(self, n):
        for i in range(n):
            self.wait_printing()
            self.tick(6)
            menu = self.r.menu()
            if menu:
                self.tick(6)   # (a yes / no ignores input its first 5 frames)
                menu = self.r.menu() or menu
                return f"menu/choice visible ({menu}) after {i} presses"
            if self.r.in_battle() and not self.waiting_text():
                self.await_battle_text()
                menu = self.r.menu()
                if menu:
                    return f"menu/choice visible ({menu}) after {i} presses"
            if not self.waiting_text() and not self.r.in_battle():
                self.await_script_text()
                self.wait_printing()
                menu = self.r.menu()
                if menu:
                    self.tick(6)   # (a yes / no ignores input its first 5 frames)
                    menu = self.r.menu() or menu
                    return f"menu/choice visible ({menu}) after {i} presses"
                if not self.waiting_text():
                    return f"no text after {i} presses"
            self.note_text()
            self.press("a", hold=4, after=10)
        self.wait_printing()
        return f"pressed A {n} times"

    def await_battle_text(self):
        """advance_text3, in a battle with no text up: between battle messages the action menu shows up a few frames
        after the text (an A pressed then would pick FIGHT for the player): up to 30 × 4 frames for a text or a menu."""
        for _ in range(30):
            self.tick(4)
            if self.waiting_text() or self.r.menu():
                break

    def await_script_text(self):
        """advance_text3, no text up out of battle: a transition between two messages, or a cutscene (someone walks
        up): while a script runs, up to 6 s for the next message or menu; then a Waterfall climb's end."""
        for _ in range(36):
            self.tick(10)
            if self.waiting_text() or self.r.menu() or not (self.script_running() or _ < 9):
                break
        # Waterfall: the script has ended, the climb goes on (~40 frames a tile)
        for _ in range(300):
            if not (self.gen == 3 and "USEWATERFALL" in " ".join(self.r.active_tasks())):
                break
            self.tick(4)
