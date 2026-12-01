"""`./g voltorbe [n]`: Voltorb Flip (Voltorbataille) of HeartGold / SoulSilver, played by the engine with the board
read in RAM: it KNOWS where the Voltorb are (the hidden cards' values are in memory), so it flips only safe cards (the
2 and 3, from level 6 some 1 too) and never loses a round. The owner should know it plays with the board's answer.

Read in RAM (pokeheartgold's voltorb_flip sources are not on disk; everything by observation, the same in English and
French HeartGold / SoulSilver). The international Game Corners are maps 536 (Goldenrod) and 537 (Celadon): Mr. Game
behind a table at (7, 7), the player at (7, 8) facing up (183 / 381 are the Japanese slot rooms, their text blanked).
- The app's work block is the first one of its heap; its word +8 points to the player's coins (u16 at the save's
  general block + 0x84, PlayerProfile + 0x20): the only pointer to them in RAM while the app runs, which is how the
  work is found. Its words: +0x140 the message box's string (0 when no message waits), +0x22C the coins of this round
  as the counter shows them (it counts up 2 frames a coin), +0x24C the board's block (set at the round's first flip),
  +0x25C 1 while the game waits for A or for the menu's choice. "Play VOLTORB Flip Lv. N?" + its menu: +0x25C 1 and
  +0x140 0 (the question's string is let go once printed; between two messages that also holds ~16 frames: the menu
  is told by the last message seen ending with "?").
- The board: a heap block of 25 cards of 12 bytes (u32 value 1, 2, 3 or 4 = Voltorb; u32 memo marks; u32 flipped),
  row by row, then the hints shown beside the board: column sums[5], row sums[5], column Voltorb[5], row Voltorb[5]
  (u8); +0x146 the round's coins when all is flipped (u16), +0x14D the deal: (level - 1) * 10 + one of 10 boards of
  that level (the board is dealt before "Play?" is answered). A block whose hints match its cards is the live board
  (stale copies of freed blocks do not match, or lie in a block whose heap header says free, "FR" instead of "DU").
- A card is flipped by touching it (bottom screen, card (c, r) at (20 + 32 c, 20 + 32 r)); a touch while the coin
  message of the last card is up is ignored, so each touch is retried until the card's flipped word turns 1. After the
  last 2 / 3 the coin message waits for A with +0x25C still 0 (A is pressed only once the round is over: during a
  round A flips the card under the cursor).
"""
import numpy as np

import games

RAM0 = 0x02000000
COINS = 0x84          # the coins (u16) in the save's general block
W_COINS, W_MSG, W_BOARD, W_WAIT = 0x08, 0x140, 0x24C, 0x25C
B_CONFIG = 0x14D   # the board block's deal: its row in the game's 8 x 10 table (level - 1) * 10 + variant (u8)
CARD, CARDS = 12, 25
MIN_FLIPS = 8         # cards flipped in a round that count towards level 8
PLAY, INFO, QUIT = (191, 78), (191, 102), (191, 126)   # the menu's three buttons (bottom screen)
QMARK = 0x1AC         # "?" in the Gen 4 character set
# the menu as the game writes it: (its question, PLAY, GAME INFO, QUIT), French ROMs / English ROMs
MENU = {"F": ("Jouer à Voltorbataille niveau {}?", "JOUER", "INFORMATIONS", "QUITTER"),
        "E": ("Play VOLTORB Flip Lv. {}?", "Play", "Game Info", "Quit")}
GAME_CORNERS = {536: "Doublonville", 537: "Céladopole"}   # the Game Corners (the table at (7, 7): stand at (7, 8))
WHERE = ("D'abord : au Casino (Doublonville ou Céladopole) avec une BOITE JETONS dans le sac, va devant la table "
         "du milieu (./g goto 7 8, press up), press a (M. Jeu parle), puis ./g voltorbe [n] (il passe sa phrase et "
         "attend que le jeu s'ouvre sur {} / {} / {})")


def _magic(mem, block):
    """The heap header's magic of the block whose data starts at `block` (offset in RAM): "DU" in use, "FR" free."""
    return bytes(mem[block - 0x20:block - 0x1E]) if block >= 0x20 else b""


class Flip:
    def __init__(self, g):
        self.g, self.r = g, g.r
        self.w = None
        self.words = MENU["F" if games.GAMES[g.name].get("lang") == "F" else "E"]
        self.bat, self.scanned = None, -99   # (the board's block last found, the frame of the last full scan)
        self.frame = 0
        self.asked = False   # (the last message seen was the "Play ... ?" question: what tells its menu from a gap)

    def mem(self):
        return self.r.ram()

    def u32(self, off):
        return int(self.mem()[off:off + 4].view("<u4")[0])

    # where the game is -------------------------------------------------------------------------------------
    def coins_at(self):
        gb = self.r.general()
        return None if gb is None else gb + COINS

    def find_work(self):
        """The app's work block (RAM offset), or None when Voltorb Flip is not running."""
        c = self.coins_at()
        if c is None:
            return None
        mem = self.mem()
        v = np.asarray(mem[:len(mem) // 4 * 4]).view("<u4")
        for i in np.nonzero(v == RAM0 + c)[0]:
            w = 4 * int(i) - W_COINS
            if _magic(mem, w) == b"DU" and self.u32(w + W_WAIT) in (0, 1):
                return w
        return None

    def coins(self):
        c = self.coins_at()
        return int(self.mem()[c:c + 2].view("<u2")[0]) if c is not None else 0

    def level(self):
        """The level of the board on screen (or dealt for the next round): its deal's row // 10 + 1; 0: no board."""
        b = self.find_board(force=True)
        return int(self.mem()[b + B_CONFIG]) // 10 + 1 if b is not None else 0

    @staticmethod
    def payout(vals):
        """What the board pays once every 2 and 3 is flipped: their product."""
        out = 1
        for v in vals:
            out *= v if v in (2, 3) else 1
        return out

    def message(self):
        """The waiting message's last character (0 when none), so the "Play ... ?" question can be told."""
        p = self.u32(self.w + W_MSG)
        if not p:
            return 0
        s = p - RAM0
        if not 0 <= s < len(self.mem()) - 8:
            return -1
        n = int(self.mem()[s + 2:s + 4].view("<u2")[0])
        chars = self.mem()[s + 8:s + 8 + 2 * min(n, 1024)].view("<u2").tolist()
        chars = [c for c in chars[:chars.index(0xFFFF)] if c] if 0xFFFF in chars else [c for c in chars if c]
        return chars[-1] if chars else 0

    def state(self):
        """menu (the Play question and its buttons), message (a message waiting for A), question (the Play question
        still printing), gap (between two messages), play (the board waiting for a card), over (the round won or lost:
        its messages, the first one waiting for A with +0x25C still 0), busy (anything else)."""
        if not self.u32(self.w + W_WAIT):
            got = self.board()
            if got is None:
                return "busy"
            return "over" if self.over(*got) else "play"
        last = self.message()
        if last:
            self.asked = last == QMARK
            return "question" if self.asked else "message"
        # (no message, yet waiting: the menu after its question; between two messages the same holds ~16 frames)
        return "menu" if self.asked else "gap"

    @staticmethod
    def over(vals, flipped):
        """Every 2 and 3 flipped (won), or a Voltorb flipped (lost)."""
        return (all(flipped[k] for k in range(CARDS) if vals[k] in (2, 3))
                or any(flipped[k] for k in range(CARDS) if vals[k] == 4))

    def stable(self, want, frames=12):
        """The state stays `want` for `frames` frames (the menu shows a frame after the question's string goes)."""
        for _ in range(frames):
            self.g.tick(1)
            if self.state() != want:
                return False
        return True

    # the board ---------------------------------------------------------------------------------------------
    def check(self, b):
        """(values, flipped) of the board block at b when its hints match its cards (a live board), else None."""
        mem = self.mem()
        if b <= 0x20 or b + CARD * CARDS + 20 > len(mem) or _magic(mem, b) != b"DU":
            return None
        w = mem[b:b + CARD * CARDS].view("<u4").reshape(CARDS, 3)
        vals, flipped = [int(x) for x in w[:, 0]], [int(x) for x in w[:, 2]]
        if not all(1 <= v <= 4 for v in vals) or not all(f in (0, 1) for f in flipped):
            return None
        rows = [vals[5 * k:5 * k + 5] for k in range(5)]
        cols = [vals[k::5] for k in range(5)]
        hints = ([sum(x for x in c if x != 4) for c in cols] + [sum(x for x in r if x != 4) for r in rows]
                 + [c.count(4) for c in cols] + [r.count(4) for r in rows])
        return (vals, flipped) if list(mem[b + CARD * CARDS:b + CARD * CARDS + 20]) == hints else None

    def find_board(self, force=False):
        """The live board's block: the work's own pointer once set, the block found last, else the one block in use
        whose hints match (a scan of the whole RAM: at most every 10 frames)."""
        b = self.u32(self.w + W_BOARD)
        if b and self.check(b - RAM0):
            return b - RAM0
        if self.bat is not None and self.check(self.bat):
            return self.bat
        self.frame += 1
        if self.frame - self.scanned < 10 and not force:   # (a frame-by-frame loop: a scan every 10 calls)
            return None
        self.scanned = self.frame
        mem = self.mem()
        v = np.asarray(mem[:len(mem) // 4 * 4]).view("<u4")
        ok = (v >= 1) & (v <= 4)
        n = len(v) - 3 * CARDS
        hit = ok[:n].copy()
        for j in range(1, CARDS):
            hit &= ok[3 * j:3 * j + n]
        found = [4 * int(i) for i in np.nonzero(hit)[0] if self.check(4 * int(i))]
        self.bat = found[0] if len(found) == 1 else None
        return self.bat

    def board(self, force=False):
        b = self.find_board(force)
        return None if b is None else self.check(b)

    # playing -----------------------------------------------------------------------------------------------
    def touch(self, xy, hold=3):
        self.g.emu.touch(*xy)
        self.g.tick(hold)
        self.g.emu.untouch()

    def play_round(self):
        """Flips every 2 and 3 of the board on screen (from level 6, 1 cards too up to 8 cards flipped), never a
        Voltorb. "" once all are flipped, else why not."""
        g = self.g
        for _ in range(CARDS):
            got = self.board(force=True)
            if got is None:
                return "le plateau n'est plus lisible (regarde l'image)"
            vals, flipped = got
            todo = [k for k in range(CARDS) if vals[k] in (2, 3) and not flipped[k]]
            if not todo:
                return ""
            # (level 8 comes after five rounds in a row won with 8 cards or more flipped: from level 6 on, 1 cards
            # (as safe as the others: their value is read too) are flipped first, before the last 2 / 3 ends it)
            ones = [k for k in range(CARDS) if vals[k] == 1 and not flipped[k]]
            if self.level() >= 6 and sum(flipped) < MIN_FLIPS - len(todo) and ones:
                todo = ones
            k = todo[0]
            xy = (20 + 32 * (k % 5), 20 + 32 * (k // 5))
            for f in range(600):
                b = self.find_board()
                cur = self.check(b) if b is not None else None
                if cur is None:   # (not readable this frame: no touch)
                    g.tick(1)
                    continue
                if cur[0][k] not in (1, 2, 3):   # (never a touch on a card not known to be a 1, 2 or 3)
                    return "le plateau a changé pendant la partie (regarde l'image)"
                if cur[1][k]:
                    break
                if f % 8 == 0 and self.state() == "play":   # (ignored while the last card's message shows)
                    self.touch(xy)
                g.tick(1)
            else:
                return (f"la carte ligne {k // 5 + 1}, colonne {k % 5 + 1} ne se retourne pas au toucher (le mode "
                        "MÉMO est-il ouvert ? regarde l'image)")
        return ""

    def to_menu(self, frames=7200):
        """A through the round's end messages (never on the Play question) until the menu. True once there."""
        g = self.g
        since = 0
        for f in range(frames):
            st = self.state()
            if st == "menu" and self.stable("menu"):
                return True
            # (a message printing or printed, or the round's last coin message, which waits for A with +0x25C at 0:
            # A, a frame down, the next one 20 frames later; never while a round goes on, where A flips a card)
            since = since + 1 if st in ("message", "over") else 0
            if since >= 20:
                g.emu.press("a")
                g.tick(2)
                g.emu.release("a")
                since = 0
            g.tick(1)
        return False

    def start_round(self):
        """From the menu: PLAY touched (whatever the cursor), until the board waits for its first card."""
        g = self.g
        for _ in range(3):
            self.touch(PLAY, hold=4)
            for _ in range(300):
                g.tick(1)
                if self.state() == "play":
                    return True
        return False

    def run(self, n):
        g, r = self.g, self.r
        self.w = self.find_work()
        where = GAME_CORNERS.get(r.map_id() if hasattr(r, "map_id") else -1)
        # (at a Game Corner, A just pressed at the table: Mr. Game's line (A passes it; nothing to choose in the
        # table's script: his line, or "you need a Coin Case"), then the app loads)
        for f in range(480 if self.w is None and where and r.busy() else 0):
            g.tick(1)
            if f % 15 == 14:
                self.w = self.find_work()
                if self.w is not None:
                    break
            if f % 45 == 44 and r.busy() and r.position()[1:] == (7, 8) and r.facing() == "up":
                g.emu.press("a")
                g.tick(2)
                g.emu.release("a")
        if self.w is None:
            here = f"tu es au Casino de {where}, mais " if where else ""
            return f"voltorbe: {here}le Voltorbataille n'est pas lancé. " + WHERE.format(*self.words[1:])
        before, lvl0 = self.coins(), self.level()
        did, won = [], 0
        try:
            st = self.state()
            if st == "gap" and self.stable("gap", 90):   # (started on the menu: no question seen; a gap is shorter)
                self.asked, st = True, "menu"
            # (on "play" a round already started is finished first, and counts; anything else: the app opening, or
            # the end of a round already over, its messages, its coins, up to the menu)
            if st not in ("play", "menu"):
                got = self.board(force=True)
                if not self.to_menu():
                    return f"voltorbe: le menu {' / '.join(self.words[1:])} ne revient pas (regarde l'image)"
                if got and self.over(*got):
                    lost = any(got[1][k] for k in range(CARDS) if got[0][k] == 4)
                    did.append("fin de la manche d'avant passée (" + ("perdue : un Voltorb y était déjà retourné"
                                                                       if lost else "gagnée, ses jetons comptés") + ")")
                lvl0 = self.level()
            for k in range(n):
                if not self.round_from_menu():
                    return "voltorbe: " + " ; ".join(did + [f"{self.words[1]} touché, mais la partie ne "
                                                            "commence pas (regarde l'image)"])
                lvl, got = self.level(), self.board(force=True)
                pay = self.payout(got[0]) if got else 0
                why = self.play_round()
                if why:
                    return "voltorbe: " + " ; ".join(did + [why])
                won += 1
                if not self.to_menu():
                    return "voltorbe: " + " ; ".join(did + [f"manche {k + 1} gagnée ({pay} jetons) mais le menu ne "
                                                            "revient pas (regarde l'image)"])
                did.append(f"manche {k + 1} (niv. {lvl}) : {pay} jetons")
        finally:
            g.emu.untouch()
            g.emu.release("a")
        total = self.coins()
        q, play, info, quit_ = self.words
        return (f"voltorbe: {won} manche(s) gagnée(s), aucun Voltorb retourné (le moteur lit les cartes cachées) ; "
                + " ; ".join(did) + f" ; jetons gagnés : {total - before} ; total : {total} jetons ; niveau "
                f"{lvl0} → {self.level()} ; à l'écran : « {q.format(self.level())} » {play} / {info} / {quit_} : "
                f"encore : ./g voltorbe [n] ; arrêter : ./g touch {QUIT[0]} {QUIT[1]} ({quit_}, retour au Casino)")

    def round_from_menu(self):
        """run's start of a round when the menu is up (its question asked anew): start_round's answer; True when
        not on the menu (a round under way)."""
        if self.state() != "menu":
            return True
        self.asked = False
        return self.start_round()


def command(g, cmd):
    """The `voltorbe` op (server.Game.handle): n rounds of Voltorb Flip from its menu or a round under way."""
    if getattr(g.r, "family", "") != "hgss":
        return "voltorbe: le Voltorbataille n'existe que dans Cœur d'Or / Âme d'Argent (HeartGold / SoulSilver)"
    try:
        n = int(cmd.get("n") or 1)
    except (TypeError, ValueError):
        return "voltorbe: ./g voltorbe [n] (n : le nombre de manches, 1 par défaut)"
    if not 1 <= n <= 8:   # (a round lasts 15 to 30 s at the game's speed: the client waits 300 s at most)
        return "voltorbe: n entre 1 et 8 manches (une manche dure 15 à 30 secondes)"
    return Flip(g).run(n)
