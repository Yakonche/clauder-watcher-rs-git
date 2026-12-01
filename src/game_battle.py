"""The Game's battles: fight, run (with the escape odds), catch (Gen 3), the Safari Zone, the guard against
fighting / fleeing a species never caught. A mixin of server.Game (moved out of server.py as it was)."""
import re

import balls
import games
import menus
from opreg import GAME

# the battle menus (menus.Menu): Gen 1 / 2's FIGHT PKMN / ITEM RUN (2 x 2, walked up / down first, read nowhere: blind
# from its top-left corner) and its move list (the cursor wraps, never used); Gen 3's 2 x 2 action and move menus
# (a cursor byte the code tests by its bits, left / right first), the bag's pockets (left / right) and a pocket's list
# (one row a press, it scrolls)
BATTLE12 = menus.Menu(4, cols=2, order="yx")
MOVES12 = menus.Menu(4)
BATTLE3 = menus.Menu(4, cols=2, fold=True)
POCKETS3 = menus.Menu(horizontal=True)
BAG3 = menus.Menu()


class BattleMixin:
    def unowned_guard(self, cmd):
        """`fight` or `run` in a wild battle against a species the Pokédex does not have yet, or a shiny: refused (the message
        says why and how to go on anyway: `fight k force` / `run force`), since an agent that chains
        `state; fight` or `press | grep ENEMY; run` in one command reads "JAMAIS CAPTURÉ" only once the Pokémon is
        K.O. or gone (seen: a Tylton on Route 114, a Blindalys fled in Petalburg Woods). None when it may go on (not
        a wild battle, species caught, Pokédex not readable, `force`, Emerald's Battle Frontier: no catching)."""
        if cmd.get("force") or self.blind:
            return None
        try:
            st = self.r.read_state()
            if st.get("battle") != 1:
                return None
            if games.GAMES[self.name].get("game3") == "emerald" and str(st.get("map_id", "")).startswith("26:"):
                return None   # (the Battle Frontier: its wild Pokémon (Battle Pyramid) cannot be caught)
            self.mark_owned(st)
        except Exception:  # noqa: BLE001  (between two screens: the fight goes on as asked)
            return None
        # (a shiny is guarded like a species never caught, even when the Pokédex has it: the agents' rule)
        foes = [e for e in st.get("enemies") or ([st["enemy"]] if st.get("enemy") else [])
                if (e.get("owned") is False or e.get("shiny")) and (e.get("hp") or 0) > 0]
        if not foes:
            return None
        names = " et ".join(f"{e.get('species', '?')} N{e.get('level', '?')}" for e in foes)
        why = ("sauvage CHROMATIQUE (rare : à capturer même si l'espèce est déjà prise)" if any(e.get("shiny") for e in foes)
               else "sauvage JAMAIS CAPTURÉ (absent du Pokédex)")
        if cmd.get("op") == "run":
            return (f"run: pas fait : {names} {why} : capture-le (./g catch) "
                    f"au lieu de fuir ; pour fuir quand même (plus de Ball, équipe en danger) : ./g run force")
        k = int(cmd.get("n", 1))
        risk = ""
        enemies = st.get("enemies") or ([st["enemy"]] if st.get("enemy") else [])
        if 1 <= k <= 4 and hasattr(self.r, "max_damage"):
            # weakening is how a catch starts: a move that cannot knock it out, even with a critical hit (a status
            # move: 0), goes through (seen: Cage-Éclair on a Blindalys refused, the agent's grep hid the refusal and
            # it thought the move had missed). The reader bounds the damage (`max_damage(k, i)`: the levels, stats,
            # types, stages; i = the foe's place in `enemies`): (bound, the foe's HP, the move's name) or None
            try:
                got = [self.r.max_damage(k, i) for i, e in enumerate(enemies) if e in foes]
                worst = max(got, key=lambda d: d[0] - d[1]) if got and all(got) else None
                if worst and worst[0] < worst[1]:
                    return None
                if worst:
                    risk = (f"{worst[2]} peut lui faire jusqu'à {worst[0]} PV (coup critique compris), il lui en "
                            f"reste {worst[1]} : risque de K.O. ; une attaque plus faible ou de statut passe, elle. ")
            except Exception:  # noqa: BLE001  (not readable: refused as before)
                pass
        return (f"fight: pas fait : {names} {why} : capture-le (./g catch). "
                f"{risk}Pour l'attaquer quand même (s'il ne peut pas être capturé ici) : ./g fight {k} force")

    def battle_menu(self):
        """True when the FIGHT/PKMN/ITEM/RUN menu is up."""
        return self.r.fight_tiles in self.tiles()  # "FIGHT", "ATTAQ", "たたかう"

    @GAME.op("fight", args=lambda c: (int(c.get("n", 1)),))
    def fight(self, slot):
        """Use move `slot` (1-4) and advance text until next decision or battle end."""
        if self.gen == 3:
            return self.fight3(slot)
        self.settle()
        if not self.battle_menu():
            return "not at battle menu"
        self.run_seq(menus.seq(menus.blind(BATTLE12, 0) + ["a"]))   # FIGHT ("left up a")
        self.settle()
        want = slot - 1
        if want >= max(self.r.lead_move_count(), 1):  # approx: lead mon
            self.press("b")
            return f"slot {slot} empty"
        # the move list cursor wraps, so read its row from the tile buffer (rows 13-16)
        if not menus.drive(self.move_cursor, lambda k: self.press(k, hold=4, after=8), want, menu=MOVES12, tries=4,
                           lost="stop", final="always"):
            self.press("b")
            return f"could not select move {slot}"
        self.press("a")
        return self.advance_text(30)

    def move_cursor(self):
        t = self.tiles()
        if self.r.jp:  # Japanese: moves on rows 10, 12, 14, 16 (゛ rows between)
            for row in (10, 12, 14, 16):
                if 0xED in t[row * 20:row * 20 + 8]:
                    return (row - 10) // 2
            return None
        for row in range(12, 18):
            if 0xED in t[row * 20:row * 20 + 8]:
                return row - 13
        return None

    @staticmethod
    def escape_chance(gen, mine, theirs, tries):
        """The chance (0..1) a wild battle's escape succeeds, by the games' own rule: mine / theirs = the two
        Pokémon's Speed, tries = escapes already tried in this battle. Gen 1-2 (pokered TryRunningFromBattle,
        pokecrystal TryToRunAwayFromBattle): sure at equal or more Speed, else X = mine × 32 / (theirs / 4 mod 256)
        + 30 × tries, sure past 255, else X / 256. Gen 3-5 (pokeemerald, a u8): sure at equal or more Speed, else
        (mine × 128 / theirs + 30 × tries) mod 256, out of 256 (Gen 5 taken as Gen 4: no decomp)."""
        if not theirs or mine >= theirs:
            return 1.0
        if gen <= 2:
            quarter = (theirs // 4) % 256
            if not quarter:
                return 1.0
            x = mine * 32 // quarter + 30 * tries
            return 1.0 if x > 255 else x / 256
        return ((mine * 128 // theirs + 30 * tries) % 256) / 256

    def escape_note(self, before, msg):
        """After `run` in a wild battle still going on: the game refused (not a guard of ours), with the odds of the
        next try (each failed one raises them, but the opponent attacks for free); counted per opponent. Nothing
        when RUN could not even be picked (msg says so)."""
        if re.search(r"not at battle menu|could not select|n'attend pas de commande|pas de combat|combat de dresseur",
                     msg):
            return ""
        try:
            after = self.r.read_state()
        except Exception:  # noqa: BLE001
            return ""
        if before.get("battle") != 1 or after.get("battle") != 1:
            return ""
        foe = (after.get("enemies") or [after.get("enemy") or {}])[0] or {}
        key = foe.get("uid") or f"{foe.get('species')}:{foe.get('level')}"
        runs = self.__dict__.setdefault("_run_tries", {})
        if key not in runs:
            runs.clear()   # (another opponent: another battle)
        runs[key] = runs.get(key, 0) + 1
        mine = next((m for m in after.get("party") or [] if m.get("active")), (after.get("party") or [{}])[0])
        a, b = (mine.get("stats") or {}).get("SPD"), (foe.get("stats") or {}).get("SPD")
        out = (" | fuite REFUSÉE PAR LE JEU (pas un garde-fou de ./g : `force` n'y change rien) : en combat sauvage la "
               "fuite dépend de la Vitesse")
        if a and b:
            gen = 2 if self.gen <= 2 else self.gen
            nxt = self.escape_chance(gen, a, b, runs[key])
            out += (f" ; {mine.get('nick') or mine.get('species')} Vit {a} contre {b} : prochain essai ~{nxt:.0%}"
                    f" ({runs[key]} raté(s) ici)")
        return (out + ". Chaque échec laisse l'adversaire attaquer gratuitement : si ton Pokémon est faible, mets un "
                "Pokémon plus rapide ou combats plutôt que de réessayer (un piège comme Regard Noir / Ligotage empêche "
                "aussi de fuir)")

    @GAME.op("run")
    def op_run(self):
        """`./g run`: run_away, its answer followed by the escape's odds (escape_note)."""
        before = self.r.read_state()
        msg = self.run_away()
        msg += self.escape_note(before, msg)
        return msg

    def run_away(self):
        if self.gen == 3:
            return self.run3()
        self.settle()
        if not self.battle_menu():
            return "not at battle menu"
        self.run_seq(menus.seq(menus.blind(BATTLE12, 3) + ["a"]))   # RUN ("left up down right a")
        return self.advance_text(10)

    def battle_wait(self, max_frames=2400, key="a"):
        """After an action: let the turn play out (A on messages) until the next decision or the end.
        key="b" after a ball: B reads the messages too, closes the Pokédex page and answers NO to "give a
        nickname?" (a battle yes/no that is no menu task)."""
        for f in range(max_frames // 10):
            self.tick(10)
            if not self.r.in_battle():
                outcome = {1: "won", 2: "LOST: whited out, back at the last Pokémon Center / home", 3: "draw",
                           4: "fled", 7: "caught"}.get(self.r.bus.u8(self.r.s("gBattleOutcome")), "")
                self.tick(60)
                return "battle ended" + (f" ({outcome})" if outcome else "")
            menu = self.r.menu()
            if menu:
                return f"menu/choice visible ({menu})"
            if f % 3 == 2 and self.waiting_text():
                self.press(key, hold=4, after=6)
            elif f % 15 == 14:  # boxes that are not text printers (level-up stats) also wait for A
                self.press(key, hold=4, after=6)
        return "still busy"

    def cursor_to(self, cursor_addr, want):
        """2x2 battle menus: 0 top-left, 1 top-right, 2 bottom-left, 3 bottom-right (the byte at cursor_addr)."""
        return menus.drive(lambda: self.r.bus.u8(cursor_addr), lambda k: self.press(k, hold=4, after=8), want,
                           menu=BATTLE3, tries=4, final=True).ok

    def safari_menu3(self):
        """Gen 3, a Safari Zone battle (gBattleTypeFlags 0x80): True while its own command menu waits (BALL,
        POKéBLOCK / BAIT, GO NEAR / ROCK, RUN), False while it plays; None outside one. Ruby / Sapphire's safari
        input handler (bx_battle_menu_t6_2) is not one `menu` names: told by its name."""
        if not self.r.in_battle() or not self.r.bus.u32(self.r.s("gBattleTypeFlags")) & 0x80:
            return None
        return self.r.menu() == "battle_action" or "T6_2" in (self.r.battle_controller() or "")

    def safari_wait(self, key="a"):
        """A Safari Zone battle: the turn plays (key on its texts) until the menu is back ("menu") or the battle ends
        (its outcome, French)."""
        for f in range(240):
            self.tick(10)
            if not self.r.in_battle():
                out = self.r.bus.u8(self.r.s("gBattleOutcome"))
                self.tick(60)
                return {7: "capturé", 6: "le Pokémon s'est enfui", 8: "plus de Safari Balls", 4: "fuite"}.get(out, "fini")
            if self.safari_menu3():
                return "menu"
            if f % 3 == 2 and self.waiting_text() or f % 15 == 14:
                self.press(key, hold=4, after=6)
        return "busy"

    def safari3(self, ball=""):
        """`catch` in a Safari Zone battle: BALL, the menu's first command, throws a Safari Ball (no bag there)."""
        r = self.r
        if ball and balls.norm(ball) not in "safari":
            return "catch: Zone Safari : seules ses Safari Balls se lancent ici (`catch`) ; rien n'a été lancé"
        if not self.safari_menu3() and self.safari_wait() != "menu":
            return "catch: le combat du Safari n'attend pas de commande : regarde l'image"
        left = r.bus.u8(r.s("gNumSafariBalls"))
        if not left:
            return "catch: plus de Safari Balls ; rien n'a été lancé"
        st = r.read_state()
        self.mark_owned(st)
        got = balls.info(self, st)
        row = got["rows"][0] if got and got["rows"] else None
        if not self.cursor_to(r.s("gActionSelectionCursor"), 0) or not self.safari_menu3():
            return "catch: le curseur n'est pas sur BALL : rien n'a été lancé, regarde l'image"
        self.press("a", hold=4, after=30)
        end = self.safari_wait("b")
        head = (f"catch: {row['name']} lancée ({balls.label(row)})" if row else "catch: Safari Ball lancée") + \
            f", il en reste {r.bus.u8(r.s('gNumSafariBalls')) if end == 'menu' else left - 1}"
        if end == "menu":
            return head + ", raté : le combat continue"
        if end == "capturé":
            return head + ", capturé : battle ended (caught)"
        return head + (f", raté : {end}, combat fini" if end != "busy" else " : le combat joue encore, regarde l'image")

    def fight3(self, slot):
        if self.safari_menu3() is not None:   # (its first command is BALL: no move here)
            return ("fight: Zone Safari : pas d'attaque ici ; `catch` lance une Safari Ball, `run` fuit, les autres "
                    "commandes (POKéBLOC / APPÂT, APPROCHER / CAILLOU) à la main avec press ; rien n'a été fait")
        if self.r.menu() == "battle_move":  # already in the move list (an extra A): back to the actions
            self.press("b", hold=4, after=20)
        if self.r.menu() != "battle_action":
            self.battle_wait(1800)
            if self.r.menu() != "battle_action":
                return "not at battle menu"
        if not self.cursor_to(self.r.s("gActionSelectionCursor"), 0):
            return "could not select FIGHT"
        action_ctl = self.r.bus.u32(self.r.s("gBattlerControllerFuncs")) & ~1
        self.press("a", hold=4, after=20)
        for _ in range(30):
            if self.r.menu() == "battle_move":
                break
            self.tick(4)
        else:
            # move input handler without a known address (other language/controller): it is the one that
            # replaced the action handler and stays put while the move list waits
            ctl = self.r.bus.u32(self.r.s("gBattlerControllerFuncs")) & ~1
            self.tick(20)
            if (ctl == action_ctl or ctl in self.r.funcs  # a known function is not an unknown move handler
                    or ctl != self.r.bus.u32(self.r.s("gBattlerControllerFuncs")) & ~1):
                return "move menu did not open"
            self.r.funcs[ctl] = "LEARNED_HANDLEINPUTCHOOSEMOVE"
        moves = [self.r.bus.u16(self.r.s("gBattleMons") + 0xC + 2 * k) for k in range(4)]
        if slot < 1 or slot > 4 or not moves[slot - 1]:
            self.press("b")
            return f"slot {slot} empty"
        if not self.cursor_to(self.r.s("gMoveSelectionCursor"), slot - 1):
            self.press("b")
            return f"could not select move {slot}"
        self.press("a", hold=4, after=10)
        return self.battle_wait()

    def run3(self):
        if self.safari_menu3() is not None:   # (RUN is the menu's 4th command there too)
            if not self.safari_menu3() and self.safari_wait() != "menu":
                return "not at battle menu"
            if not self.cursor_to(self.r.s("gActionSelectionCursor"), 3):
                return "could not select RUN"
            self.press("a", hold=4, after=10)
            return self.battle_wait()
        if self.r.menu() == "battle_move":
            self.press("b", hold=4, after=20)
        if self.r.menu() != "battle_action":
            self.battle_wait(1800)
            if self.r.menu() != "battle_action":
                return "not at battle menu"
        if not self.cursor_to(self.r.s("gActionSelectionCursor"), 3):
            return "could not select RUN"
        self.press("a", hold=4, after=10)
        return self.battle_wait()

    @GAME.op("catch", args=lambda c: (str(c.get("ball") or ""),), only=lambda g: g.gen == 3,
             refusal="catch: GBA only, use press (ITEM/PACK menu) here")
    def catch3(self, ball=""):
        """Throw a ball: the one named (`ball`: English or French, a part of its name), else the best value against
        this Pokémon (balls.choose; the first of the pocket when nothing is known). BAG in the action menu, pocket
        by left/right (Emerald gBagPosition.pocket u8 +5 = 1; FRLG gBagMenuState.pocket u16 +6 = 2; Ruby / Sapphire
        sCurrentBagPocket = 1), top of the list, down to the ball's row (the reader's `menu` tells the cursor), A,
        then A on USE. The Safari Zone: its own menu (safari3)."""
        if self.safari_menu3() is not None:
            return self.safari3(ball)
        if self.r.menu() == "battle_move":
            self.press("b", hold=4, after=20)
        if self.r.menu() != "battle_action":
            self.battle_wait(1800)
            if self.r.menu() != "battle_action":
                return "not at battle menu"
        st = self.r.read_state()
        if not any("BALL" in name.upper() for name, _ in st["bag"]):
            return "no Poké Ball in the bag"
        if st.get("battle") == 2:
            return "catch: c'est le Pokémon d'un dresseur : il ne se capture pas, combats (./g fight 1..4)"
        self.mark_owned(st)
        row, got, why = balls.choose(self, st, ball)
        if why:
            return why
        order = [i for i, _, _ in got["facts"]["balls"]] if got else []
        game3 = games.GAMES[self.name]["game3"]
        pocket_at, want = {"frlg": (self.r.s("gBagMenuState") + 6, 2) if game3 == "frlg" else None,
                           "rs": (self.r.s("sCurrentBagPocket"), 1) if game3 == "rs" else None,
                           }.get(game3) or (self.r.s("gBagPosition") + 5, 1)
        if not self.cursor_to(self.r.s("gActionSelectionCursor"), 1):
            return "could not select BAG"
        self.press("a", hold=4, after=150)  # fade into the bag
        if not menus.drive(lambda: self.r.bus.u8(pocket_at), lambda k: self.press(k, hold=4, after=30), want,
                           menu=POCKETS3, tries=5):
            self.press("b", hold=4, after=150)
            return "could not reach the Poké Balls pocket"
        for k in menus.blind(BAG3, 0, home=8 + len(order)):   # (the top of the list, whatever it shows)
            self.press(k, hold=4, after=6)
        if row:
            seen = {"here": None}

            def look():
                """The list's row under the cursor (0-based; its name kept), None when the list is not read."""
                at = re.search(r"cursor (\d+)/\d+ = (.*?) x\d+ ;", self.r.menu() or "")
                seen["here"] = at and at.group(2)
                return int(at.group(1)) - 1 if at else None
            # (the list scrolls: one row a press; there = the ball's name under the cursor, the way by the pocket's
            # order: the screen's may differ, then up)
            menus.drive(look, lambda key: self.press(key, hold=4, after=10), tries=3 * len(order),
                        step=lambda cur: menus.plan(BAG3, cur, order.index(row["id"])),
                        done=lambda _: seen["here"] == row["name"], stay="up", lost="stop")
            here = seen["here"]
            if here is None:   # (the list is not read: by count from the top)
                if 1 in order and row["id"] != 1:   # (a Master Ball in the pocket: no blind count)
                    self.press("b", hold=4, after=150)
                    return ("catch: la liste du sac n'est pas lue et il contient une Master Ball : rien n'a été lancé, "
                            "passe par le SAC à la main (press) en regardant l'image")
                for key in menus.plan(BAG3, 0, order.index(row["id"])):
                    self.press(key, hold=4, after=10)
            elif here != row["name"]:
                self.press("b", hold=4, after=150)
                return f"catch: {row['name']} pas trouvée dans la poche du sac (curseur sur {here}) : regarde l'image"
        self.press("a", hold=4, after=30)  # the ball -> USE / CANCEL
        self.press("a", hold=4, after=30)  # USE
        result = self.battle_wait(key="b")
        if not row:
            return result
        return (f"catch: {row['name']} lancée ({balls.label(row)})"
                + (", capturé : " + result if result.startswith("battle ended (caught)") else
                   ", raté : le combat continue" if "battle_action" in result else " : " + result))
