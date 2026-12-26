"""Messages nobody asked for (a Repel that wears off, a trainer who saw the player, a phone call, a poisoned Pokémon):
read and quoted ("| lu : ...") in the answer of the command they interrupted.

`quote`: goto / walk stopped by one: its text once printed (before, the answer said only that a dialogue had begun, and
agents closed it unread with B). `Ears`: a `press` sequence (steps in the grass by directions) goes on after the message
opened, and its next keys may close it: the text is kept while it is open, quoted when it is gone at the end (still open,
the answer shows it like any text). Gen 1 to 5; quiet for what the player's own A opens."""
from game_text import quote_lines

EVERY = 8            # frames between two looks of `Ears`
BOX_WAIT = 90        # frames a scene has to open its text box
READS = (1, 3, 8)    # DS: the looks after the message opened where the whole memory's texts are read (~10 ms each)
STOPPED = ("interrupted by a dialogue", "une scène ou un dialogue")
WAY = ("up", "down", "left", "right")


def lines(said):
    """The lines of the DS texts read that a message has (a name, a number, a place alone: none)."""
    out = [ln.strip() for s in said if len(s) >= 12 and " " in s for ln in s.split("\n") if ln.strip()]
    return list(dict.fromkeys(out))


def fighting(g):
    try:
        return bool(g.r.in_battle())
    except Exception:  # noqa: BLE001  (between two screens)
        return True


def printed_ds(g):
    """The text of the scene that just began on the map: its box waited for, and its letters; [] when none comes."""
    import play4
    r = g.r
    for _ in range(BOX_WAIT // 3):
        if not r.on_map() or not r.busy() or fighting(g):
            return []
        if play4.box_open(g):
            break
        g.tick(3)
    else:
        return []
    play4.box_still(g)
    return lines(r.look_texts())


def printed3(g):
    """Gen 3: the message box's text once printed."""
    for _ in range(60):
        if not g.r.text_printing():
            break
        g.tick(3)
    g.said, g.box_rows = [], None
    g.note_text()
    if not g.said:   # (its printer has finished)
        g.note_text(final=True)
    return list(g.said)


def quote(g, op, msg):
    """The answer `msg` of `op`, with the message that stopped it."""
    if op not in ("goto", "walk") or not msg or "lu :" in msg:
        return msg
    if hasattr(g.r, "look_texts"):
        if not g.r.on_map() or not g.r.busy():
            return msg
        got = printed_ds(g)
    elif g.gen == 3 and any(s in msg for s in STOPPED):
        got = printed3(g)
    else:
        return msg
    return msg + (f" | lu : {quote_lines(got)}" if got else "")


class Ears:
    """What a `press` sequence hears: `key(name)` before each key, `look()` every EVERY frames, `end(msg)`."""

    def __init__(self, g):
        self.g, self.ds = g, hasattr(g.r, "look_texts")
        self.last, self.said, self.count = "", [], 0
        self.was = self.open()       # (a message already there: the player reads it)
        self.on = False

    def key(self, name):
        self.last = name

    def open(self):
        """A message box, or a scene, holds the player on the map."""
        g, r = self.g, self.g.r
        try:
            if self.ds:
                return bool(r.on_map() and r.busy())
            if r.in_battle():
                return False
            if g.gen == 3:
                return bool(g.waiting_text() or r.text_printing())
            rows = r.screen_text()
            return rows[12].startswith("┌") and rows[17].startswith("└")
        except Exception:  # noqa: BLE001  (memory being rewritten)
            return False

    def look(self):
        now = self.open()
        if now and not self.was:
            self.on, self.count, new = self.last in WAY, 0, True
        self.was = now
        if not (self.on and now):
            return
        self.count += 1
        try:
            if self.ds:
                if self.count in READS:
                    self.said += [ln for ln in lines(self.g.r.look_texts()) if ln not in self.said]
            else:
                if self.count == 1:
                    self.g.said, self.g.box_rows = [], None
                self.g.note_text()
                self.said = list(self.g.said)
        except Exception:  # noqa: BLE001
            pass

    def end(self, msg):
        """The sequence's answer, with the message that came and went meanwhile."""
        if not self.said or (not self.ds and self.open()):
            return msg      # (Gen 1-3: still open, the answer shows it)
        return "\n".join(filter(None, (msg, f"un message est apparu pendant la marche | lu : {quote_lines(self.said)}")))
