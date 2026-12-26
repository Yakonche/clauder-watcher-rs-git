"""Gen4Reader's battle part (ram4.py): the battlers, the battle's screens (targets, team, moves to
forget), the opponents, and the Pokédex's flags."""
import time

import numpy as np

import ram
import shiny
from ds_common import crypt, decode, MON, PARTY_AT, RAM0, RAM_LEN
from ds_layouts import (BATTLE_CONTEXT, BATTLE_MON, BATTLE_SYSTEM4, BOX_POKEMON, DEX_MAGIC, HEALTH_BOX4, HEALTH_BOX_HP,
                        HEALTH_BOX_UNSET, PARTY, PARTY_POKEMON, POKEDEX4, TRAINER_INFO)
from reader import gauge_hp


class Gen4Battle:
    """Gen4Reader's battle and Pokédex flags (see ram4.Gen4Reader)."""

    # --- battle ---------------------------------------------------------------------------------------------
    # a place of the battle's table (ds_layouts.BATTLE_MON: its size, level; play's balls read them too), the
    # table's place in the battle's context (BATTLE_CONTEXT: the reader's battle_at is the table's offset), and
    # what lies around it: before the table each place's Pokémon's number in its trainer's team, after its start
    # the team's order on the battle's team screen. The context's command states: Pt, HG/SS 1 the command menu (2 on
    # its way), 3-4 the list of moves, 5-6 the target question (double battles), 7-8 the bag, 9-10 the team, 11-12
    # running away, 0x0D-0x0E chosen (or not the player's to play), 0 not asked yet. D/P: one less from the list of
    # moves on (2-3 the moves, 4-5 the target, 6-7 the bag, 0x0D chosen)
    BM, BM_LEVEL, BM_MAX = BATTLE_MON.size, BATTLE_MON.offset("level"), BATTLE_MON.offset("max_hp")
    BM_CTX = BATTLE_CONTEXT.offset("battle_mons")
    BM_SLOT = BM_CTX - BATTLE_CONTEXT.offset("selected_party_slot")
    BM_ORDER = BATTLE_CONTEXT.offset("party_order") - BM_CTX
    PHASES = {1: "command", 2: "command", 3: "moves", 4: "moves", 5: "target", 6: "target"}
    PHASES_DP = {1: "command", 2: "moves", 3: "moves", 4: "target", 5: "target"}

    def battle_turn(self):
        """Who chooses now: (its place in the battle's table: 0 my first Pokémon, 2 my second one in a double battle;
        what the touch screen asks: "command", "moves", "target", "other"); (None, "") when nobody does (the turn
        plays, a question, no battle)."""
        if self.battle_at is None or self.battle_at < self.BM_CTX:
            return None, ""
        states = BATTLE_CONTEXT.get(self.ram(), "command_state", self.battle_at - self.BM_CTX)
        for place in (0, 2):
            if 1 <= states[place] <= 12 and self.battle_mon(self.battle_at + self.BM * place):
                return place, (self.PHASES_DP if self.family == "dp" else self.PHASES).get(states[place], "other")
        return None, ""

    # a double battle's target question on the touch screen (the same places in D, Pt and HG; Diamond's colours are
    # darker): the two foes' panels on top (the left one is the opponent's second Pokémon, the right one its first),
    # my two under them (left my first, right my second or a partner's), a blue cancel bar; a panel that can be
    # chosen is lit (orange for a foe, pale for mine)
    TARGET_SPOTS = {3: (64, 40), 1: (192, 40), 0: (64, 112), 2: (192, 112)}   # place in the table -> its panel
    TARGET_CORNERS = {3: (0, 8), 1: (136, 8), 0: (0, 88), 2: (136, 88), "cancel": (8, 152)}
    CANCEL = (128, 170)

    def target_panels(self, frame):
        """The target question: {"lit": [places whose panel can be touched], "cursor": a place, "cancel" or None,
        "both": the move hits both foes}; None when the touch screen shows something else."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384].astype(np.int16)

        def px(x, y):
            return tuple(int(v) for v in low[y, x])

        def orange(c):   # (a foe's panel lit: (235, 97, 48) in Pt and HG, (154, 97, 81) in Diamond, darker)
            return c[0] > 130 and c[0] > c[1] + 40 and c[0] > c[2] + 50

        def grey(c):   # (a panel not lit: (97, 97, 105) in Platinum, (138, 130, 154) in HeartGold, (65, 56, 73) in Diamond)
            return 40 < c[0] < 165 and max(c) - min(c) < 34

        def bar(c):    # (the cancel bar: (40, 146, 203) in Pt and HG, (40, 81, 113) in Diamond)
            return c[2] > 100 and c[0] < 90 and c[2] > c[0] + 50 and c[1] > 60

        if not all(bar(px(x, 170)) for x in (30, 226)):
            return None   # (no cancel bar)
        top = [px(*self.TARGET_SPOTS[k]) for k in (3, 1)]
        if not all(orange(c) or grey(c) for c in top):
            return None   # (the list of moves has the same bar: its buttons are white there)
        # (a move that hits both foes keeps the panel of a foe knocked out orange, but empty: no name written in it)
        # (the name: cream in HG, white in Pt, rows 28..36)
        white = (low[:, :, 0] > 235) & (low[:, :, 1] > 225) & (low[:, :, 2] > 205)
        lit = [k for k, c, x in zip((3, 1), top, (14, 146)) if orange(c) and int(white[26:38, x:x + 94].sum()) > 20]
        # (one of mine lit: (178, 178, 195) against the greys above; Diamond: (121, 113, 130) against (65, 56, 73))
        lit += [k for k in (0, 2) if min(px(self.TARGET_SPOTS[k][0], 100)) > (90 if self.family == "dp" else 160)]
        red = (low[:, :, 0] > 200) & (low[:, :, 1] < 40) & (low[:, :, 2] < 20)
        cur = [k for k, (x, y) in self.TARGET_CORNERS.items() if int(red[y:y + 8, x:x + 8].sum()) > 20]
        # (a move that hits both foes: a band joins their panels, pulsing from purple (216, 192, 248) to near white)
        band = [px(128, y) for y in (30, 40, 50, 58)]
        return {"lit": lit, "cursor": cur[0] if len(cur) == 1 else None,
                "both": len(lit) > 1 and any(c[2] > c[1] + 12 and c[0] > c[1] + 8 for c in band)}

    def battle_copy(self, party):
        """Brings `party` (the save's team) up to date from the battle's own copy of it (the save's is only written
        when the battle ends): the battle system holds a pointer to the battle's context and, a little further, one
        to its copy of the team (a capacity, a count, then the Pokémon, in the save's order)."""
        if self.battle_at is None or self.battle_at < self.BM_CTX or not party:
            return
        mem = self.ram()

        def team_at(p):   # (a Party at offset p: its first Pokémon's offset)
            first = p - PARTY_AT
            if not (0 <= p <= RAM_LEN + PARTY_AT - MON * len(party)) or PARTY[4].get(mem, "count", p) != len(party):
                return None
            m = decode(mem[first:first + MON].tobytes())
            return first if m and f"{m['pid']:08x}" == party[0]["uid"] else None

        at = getattr(self, "copy_at", None)
        if getattr(self, "copy_for", None) != self.battle_at or at is None or team_at(at + PARTY_AT) is None:
            if getattr(self, "copy_for", None) == self.battle_at and time.time() - getattr(self, "copy_looked", 0) < 2:
                return
            self.copy_for, self.copy_looked, self.copy_at = self.battle_at, time.time(), None
            self.find_copy(mem.view("<u4"), team_at)
            at = self.copy_at
            if at is None:
                return
        for k, mon in enumerate(party):
            m = decode(mem[at + MON * k:at + MON * (k + 1)].tobytes())
            if not m or f"{m['pid']:08x}" != mon["uid"] or m["species"] != mon["dex"]:
                continue
            mon.update(level=m["level"], hp=m["hp"], max_hp=m["max_hp"], status=ram.status_text((m["status"] & 0x7F | m["status"] >> 4 & 8)),
                       exp=m["exp"], stats=m["stats"], move_ids=m["moves"],
                       moves=[self.move_of(mid, pp) for mid, pp in zip(m["moves"], m["pp"]) if mid])

    def find_copy(self, w, team_at):
        """battle_copy's search (w: RAM as u32): the battle system (a pointer to the battle's context) whose next
        words point to a copy of the team other than the save's; sets copy_at, copy_ptr, copy_sys when found."""
        for h in (np.flatnonzero(w == RAM0 + self.battle_at - self.BM_CTX) * 4).tolist():
            for a in range(h + 4, min(h + 0x80, RAM_LEN - 4), 4):
                got = team_at(int(w[a // 4]) - RAM0)
                if got is not None and got != self.party_at:
                    self.copy_at, self.copy_ptr, self.copy_sys = got, a, h
                    return

    # the battle's type, the word just before the battle system's pointer to its context (D/P/Pt/HG/SS): bit 0 a
    # trainer's, bit 1 double, bit 3 with a partner, bit 4 two opponents (Pt 1 / 3 one trainer, HG 0x13 two
    # trainers, 0x4B a partner and two trainers)
    BT_TWO = 0x18

    def party_hp(self, raw):
        """[personality as hex, HP, status] of a party Pokémon's 236 bytes, read in its battle values alone
        (encrypted by its personality; plain while the game has them decrypted in place: bit 0 of its flags).
        While the game rewrites them (they read as no Pokémon's), the last ones read for that personality; None."""
        pid = f"{BOX_POKEMON.get(raw, 'personality'):08x}"
        lay, at = PARTY_POKEMON[4], BOX_POKEMON.size
        words = np.frombuffer(raw[at:at + lay.offset("max_hp") + 2], "<u2").tolist()   # status (u32), level, HP, max HP
        if not BOX_POKEMON.get(raw, "flags") & 1:
            words = crypt(words, int(pid, 16))
        plain = np.array(words, "<u2").tobytes()
        level, hp, mx = (lay.get(plain, k) for k in ("level", "hp", "max_hp"))
        seen = self.__dict__.setdefault("foe_seen", {})
        if 1 <= level <= 100 and 0 <= hp <= mx <= 999 and mx:
            if len(seen) > 64:
                seen.clear()
            seen[pid] = hp, lay.get(plain, "status") & 0xFF
        return [pid, *seen[pid]] if pid in seen else None

    def foe_party(self):
        """The opposing trainers' whole parties as their balls show in a trainer battle: "ok" / "status" / "ko" per
        Pokémon, in party order, a second opponent's after the first's; None when not found.
        The battle system holds four party copies, one per battler (0 mine, 1 the opponent's, 2 my partner's, 3 the
        second opponent's), their pointers from the one battle_copy finds (+0x38 after its pointer to the context);
        with neither a partner nor two opponents the fourth is a stale copy of the second, which the battle does not
        use. The copies follow the battle (HP written at once, seen on a K.O.), but the fighting ones are read in the
        battle's table anyway (HP, status), by their number in their trainer's party (BM_SLOT) and their personality.
        (The game draws the opponent's balls right to left in the battle's own order, the one in front first:
        BM_ORDER's six bytes of its place; foe_party keeps the party's order.)"""
        ptr, base = getattr(self, "copy_ptr", None), getattr(self, "copy_sys", None)
        if ptr is None or base is None or self.battle_at is None or self.battle_at < self.BM_SLOT:
            return None
        mem = self.ram()
        w = mem.view("<u4")
        if int(w[base // 4]) != RAM0 + self.battle_at - self.BM_CTX:   # (that battle system is this battle's)
            return None
        kind = int(w[base // 4 - 1])
        if not kind & 1:   # (not a trainer's battle)
            return None
        two = bool(kind & self.BT_TWO)
        teams = {}
        for side in (1, 3) if two else (1,):
            p = int(w[ptr // 4 + side]) - RAM0
            if not (0 <= p <= RAM_LEN - PARTY[4].size) or p % 4:
                return None
            team = PARTY[4].read(mem, p)
            if team["capacity"] != 6 or not 0 <= team["count"] <= 6:
                return None
            first = p - PARTY_AT
            mons = [self.party_hp(mem[first + MON * k:first + MON * (k + 1)].tobytes()) for k in range(team["count"])]
            if not all(mons):
                return None
            teams[side] = mons
        for place in (1, 3):
            b = self.battle_mon(self.battle_at + self.BM * place)
            team = teams.get(place if two else 1) or []
            k = BATTLE_CONTEXT.get(mem, "selected_party_slot", self.battle_at - self.BM_CTX)[place]
            if b and k < len(team) and team[k][0] == b["uid"]:
                team[k][1:] = b["hp"], b["status"]
        return [ram.ball_state(hp, status) for side in sorted(teams) for _, hp, status in teams[side]] or None

    # the battle's team list on the touch screen: six cards, two columns (the same places in D/P/Pt/HG/SS; the cards
    # are blue on lavender in D/P/Pt, green (orange when knocked out) on cream in HG/SS): where a card is touched,
    # a point of its top edge (its colour), the cursor's top left corner
    TEAM_SPOTS = ((64, 26), (192, 34), (64, 74), (192, 82), (64, 122), (192, 130))
    TEAM_TOPS = ((64, 7), (192, 15), (64, 55), (192, 63), (64, 103), (192, 111))
    TEAM_CORNERS = ((0, 0), (128, 8), (0, 48), (128, 56), (0, 96), (128, 104))
    TEAM_BACK, TEAM_SEND = (237, 170), (128, 80)

    PARTY_UI_SIZE = 0x20A0   # the battle's party screen (team list, a Pokémon's page, the move-forgetting screens)

    def party_ui(self):
        """Offset in RAM of the battle's party screen block (a heap block of size 0x20A0 in use: +0x1FA2 the card
        whose page is open, +0x208D the move whose page is open on the forgetting screen), None."""
        at = getattr(self, "party_ui_at", None)
        if at is not None and self.alive(at) and self.u32(RAM0 + at - 0x1C) == self.PARTY_UI_SIZE:
            return at
        w = self.ram().view("<u4")
        hits = np.flatnonzero(((w[:-1] & 0xFFFF) == self.USED) & (w[1:] == self.PARTY_UI_SIZE)).tolist()
        self.party_ui_at = 4 * hits[-1] + 0x20 if hits else None
        return self.party_ui_at

    def page_mon(self, party):
        """The team's Pokémon whose page the battle's team screen shows, None."""
        at = self.party_ui()
        if at is None or self.battle_at is None:
            return None
        mem = self.ram()
        card = int(mem[at + 0x1FA2])
        order = BATTLE_CONTEXT.get(mem, "party_order", self.battle_at - self.BM_CTX)[:6]
        if card > 5 or sorted(order) != list(range(6)) or order[card] >= len(party):
            return None
        return party[order[card]]

    def team_screen(self, frame, party=None):
        """A battle's team screens, for `menu:`: the list of cards (which Pokémon to send) or a Pokémon's page (its
        green button sends it); None when the touch screen shows something else."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384].astype(np.int16)
        r, g, b = low[:, :, 0], low[:, :, 1], low[:, :, 2]
        white = (r > 235) & (g > 235) & (b > 215)

        def fighting():   # (the battle, when no look found it yet)
            if self.battle_at is None:
                self.enemies(party if party is not None else self.party())
            return self.battle_at is not None

        def px(at):
            return tuple(int(v) for v in low[at[1], at[0]])

        def lit(at):   # (a blue button)
            c = px(at)
            return c[2] > 150 and c[0] < 110
        back = lit(self.TEAM_BACK)
        green = (g > r + 40) & (g > b + 30)
        if float(green[20:136, 16:240].mean()) > 0.75:
            # a Pokémon's page: the big green button; under it RESUME / CAPACITES / back, or a message's box
            buttons = lit((20, 170)) and lit((115, 170)) and back
            if (not buttons and float(white[152:188, 10:240].mean()) < 0.5) or not fighting():
                return None
            try:
                mon = self.page_mon(party if party is not None else self.party())
            except Exception:  # noqa: BLE001
                mon = None
            whose = (f"page de {mon['nick']} N.{mon['level']} PV {mon['hp']}/{mon['max_hp']}"
                     f"{' (K.O.)' if not mon['hp'] else ''} ; " if mon else "")
            return (f"battle_team_page ({whose}la page d'un Pokémon de l'équipe : son nom en haut du grand bouton vert, lis "
                    f"l'image ; le bouton vert touch {self.TEAM_SEND[0]} {self.TEAM_SEND[1]} = ECHANGER : l'envoyer au "
                    "combat" + (f" ; retour à la liste : touch {self.TEAM_BACK[0]} {self.TEAM_BACK[1]} ou press \"b\""
                                if buttons else " ; un message est affiché en bas (lis screen / l'image) : press \"a\" le "
                                "passe, on revient à la page ou à la liste") + ")")
        cards = [px(at) for at in self.TEAM_TOPS]
        there = [max(c) - min(c) > 60 for c in cards]
        empty = [max(c) - min(c) < 30 for c in cards]
        if not there[0] or not all(t or e for t, e in zip(there, empty)) or float(white[166:186, 10:180].mean()) < 0.45:
            return None
        if (not back and max(px(self.TEAM_BACK)) - min(px(self.TEAM_BACK)) > 40) or not fighting():
            return None   # (the back button: blue, or greyed when a Pokémon must be sent)
        if party is None:
            party = self.party()
            self.enemies(party)
        mem = self.ram()
        order = BATTLE_CONTEXT.get(mem, "party_order", self.battle_at - self.BM_CTX)[:6]
        named = sorted(order) == list(range(6))
        fighting = {v for v in getattr(self, "fighters", {}).values() if v is not None}
        red = (r > 200) & (g < 40) & (b < 20)
        cur = [j for j, (x, y) in enumerate(self.TEAM_CORNERS) if int(red[y:y + 8, x:x + 8].sum()) > 20]
        out, names = [], {}
        for j, c in enumerate(cards):
            if not there[j]:
                continue
            k = order[j] if named and order[j] < len(party) else None
            mon = party[k] if k is not None else None
            down = c[0] > c[1] + 40 and c[0] > c[2] + 40 or (mon is not None and not mon["hp"])
            what = "K.O." if down else "au combat" if k in fighting else ""
            name = f"{mon['nick']} N.{mon['level']} PV {mon['hp']}/{mon['max_hp']}" if mon else f"carte {j + 1}"
            names[j] = mon["nick"] if mon else f"carte {j + 1}"
            out.append(f"{name}{' (' + what + ')' if what else ''} touch {self.TEAM_SPOTS[j][0]} {self.TEAM_SPOTS[j][1]}")
        state = (BATTLE_CONTEXT.get(mem, "command_state", self.battle_at - self.BM_CTX)
                 if self.battle_at >= self.BM_CTX else [])
        item = any(v in ((6, 7) if self.family == "dp" else (7, 8)) for v in state[0:3:2])   # (the bag is open)
        head = ("sur quel Pokémon utiliser l'objet ? (le toucher l'utilise)" if item else
                "quel Pokémon envoyer au combat ? (toucher sa carte montre sa page, puis le bouton vert ECHANGER touch "
                f"{self.TEAM_SEND[0]} {self.TEAM_SEND[1]} l'envoie ; ni un K.O. ni un Pokémon déjà au combat)")
        return (f"battle_team ({head} ; {' ; '.join(out)} ; "
                + (f"cursor {cur[0] + 1}/6 = {names.get(cur[0], 'place vide')} ; " if len(cur) == 1 else
                   "pas de curseur (une flèche le montre) ; ")
                + (f"retour touch {self.TEAM_BACK[0]} {self.TEAM_BACK[1]} ou press \"b\"" if back else
                   "pas de retour : il faut envoyer un Pokémon") + ")")

    def fighter_name(self, place, party):
        """The Pokémon at a place of the battle's table, as the team names it (a foe, a partner's: its species)."""
        mon = (getattr(self, "places", None) or [None] * 4)[place]
        k = getattr(self, "fighters", {}).get(place)
        return party[k]["nick"] if k is not None and k < len(party) else mon["species"] if mon else "?"

    def double_note(self, party):
        """A double battle, for `menu:`: who fights where, who chooses now, its moves, how to aim."""
        places = getattr(self, "places", None) or [None] * 4
        partner = places[2] is not None and self.fighters.get(2) is None
        side = {0: "à gauche", 2: "à droite"}
        mine = [f"{self.fighter_name(k, party)} ({side[k]}{', K.O.' if not places[k]['hp'] else ''})"
                for k in (0, 2) if places[k] and not (k == 2 and partner)]
        foes = [f"{n} = {places[k]['species']} ({'à droite' if k == 1 else 'à gauche'} sur l'image"
                f"{', K.O.' if not places[k]['hp'] else ''})" for n, k in ((1, 1), (2, 3)) if places[k]]
        out = " ; COMBAT DOUBLE : au combat " + " et ".join(mine)
        if partner:
            out += (f", avec {places[2]['species']} N.{places[2]['level']} (à droite, PV {places[2]['hp']}/"
                    f"{places[2]['max_hp']}) d'un partenaire qui joue seul")
        out += " ; ennemis : " + ", ".join(foes)
        who, phase = self.battle_turn()
        if who is None:
            return out + " ; personne ne choisit en ce moment (le tour se joue, ou une question : ./g text, l'image)"
        name = self.fighter_name(who, party)
        k = self.fighters.get(who)
        moves = party[k]["moves"] if k is not None and k < len(party) else []
        out += (f" ; c'est à {name} ({side[who]}) de choisir : "
                + ", ".join(f"{i + 1} {m['name']} PP {m['pp']}/{m['max_pp']}" for i, m in enumerate(moves)))
        ally = 2 - who
        try:
            panels = self.target_panels(self.emu.frame()) if phase == "target" else None
        except Exception:  # noqa: BLE001
            panels = None
        if panels:
            label = {1: f"{places[1]['species'] if places[1] else '?'} (ennemi 1)",
                     3: f"{places[3]['species'] if places[3] else '?'} (ennemi 2)",
                     who: f"{name} (lui-même)", ally: f"{self.fighter_name(ally, party)} (son allié)"}
            spots = ", ".join(f"{label[p]} touch {self.TARGET_SPOTS[p][0]} {self.TARGET_SPOTS[p][1]}" for p in panels["lit"])
            cur = panels["cursor"]
            out += (f" ; l'écran tactile demande la cible de son attaque : {spots or 'aucun panneau allumé'}, ANNULER "
                    f"touch {self.CANCEL[0]} {self.CANCEL[1]} (retour aux attaques)"
                    + (" ; l'attaque touche les deux ennemis : un seul toucher la lance" if panels["both"] else "")
                    + (" ; curseur sur ANNULER" if cur == "cancel" else f" ; curseur sur {label[cur]}" if cur is not None
                       else " ; pas de curseur (une flèche le montre)")
                    + " ; ou ./g fight k [cible] reprend le choix")
        elif phase == "moves":
            out += " ; la liste de ses attaques est ouverte (./g fight k [cible] la prend telle quelle)"
        elif phase == "other":
            out += " ; un autre écran est ouvert (sac, équipe : regarde l'image ; B revient)"
        return out + (" ; ./g fight k [cible] " + ("pour ton Pokémon (cible 1 ou 2 = cet ennemi, 3 = celui du partenaire"
                                                    if partner else "pour chacun de tes Pokémon, l'un après l'autre "
                                                    "(cible 1 ou 2 = cet ennemi, 3 = ton autre Pokémon")
                      + " ; sans cible : l'ennemi debout qui a le moins de PV)")

    def learning_move(self):
        """A battle asks about a move to learn: the new move's name (strings of the name alone are alive then, for the
        question's buttons; not a move of the player's fighting Pokémon), None."""
        if not hasattr(self, "_move_ids"):
            self._move_ids = {self.name_of("moves", k, ""): k for k in range(1, 468)}
            self._move_ids.pop("", None)
        mem = self.ram()
        w = mem.view("<u4")
        known = set()
        for k in (0, 2) if self.battle_at is not None else ():
            m = self.battle_mon(self.battle_at + self.BM * k)
            known.update(m["move_ids"] if m else ())
        for i in np.flatnonzero(w == self.STRING_MAGIC).tolist():
            at = 4 * i - 4
            k = self._move_ids.get(self.buf_text(at)) if at >= 0 else None
            if k and k not in known and self.alive(at):
                return self.buf_text(at)
        return None

    # Gen 4, a move to learn, YES to "forget a move?" (seen: Pt, HG): the touch screen lists the learning
    # Pokémon's four moves (green, 2 x 2), the new move (red, bottom middle: its page only) and a blue back button
    # (bottom right: the game asks whether to stop learning); a move touched / taken with A shows its page: a red
    # button at the bottom (OUBLIER: forgotten for the new move; RETOUR on the new move's page), the blue back
    # button. Moves drawn (no strings): the picture tells the screen and the cursor (a red corner at the top left of
    # its button, shown after a first key); the moves are the learning Pokémon's (its name is alive).
    FORGET_SPOTS = ((64, 71), (191, 71), (64, 119), (191, 119), (128, 167), (235, 171))
    FORGET_CORNERS = ((2, 49), (129, 49), (2, 97), (129, 97), (65, 145), (217, 153))
    FORGET_BOXES = ((8, 40, 124, 92), (132, 40, 248, 92), (8, 96, 124, 140), (132, 96, 248, 140), (70, 146, 186, 186))

    def forget_screen(self, frame, party=None):
        """The move-forgetting screens' label (for `menu:`), None when they are not shown. party: the team as
        `read_state` has it (the fighting Pokémon's PP are the battle's)."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384].astype(np.int16)
        r, g, b = low[:, :, 0], low[:, :, 1], low[:, :, 2]
        green, red, blue = (g > r + 40) & (g > b + 40), (r > g + 60) & (r > b + 40), b > r + 60

        def share(mask, x0, y0, x1, y1):
            return float(mask[y0:y1, x0:x1].mean())
        # (both have a purple band at the top (the Pokémon's name); the battle bag's item page has none, its
        # orange USE button and blue back button are placed alike)
        if share(blue, 220, 152, 250, 186) < 0.6 or share((b > g + 40) & (r > g + 20), 0, 0, 256, 30) < 0.5:
            return None
        listing = all(share(green, *box) > 0.4 for box in self.FORGET_BOXES[:4]) and share(red, *self.FORGET_BOXES[4]) > 0.4
        page = (not listing and share(red, 10, 150, 200, 186) > 0.5 and share(green, 8, 40, 248, 140) < 0.05
                and share(red, 8, 40, 248, 140) < 0.1)
        move = self.learning_move() if listing or page else None
        if not move:
            return None
        if page:
            try:
                whose = self.forget_page(move, party)
            except Exception:  # noqa: BLE001
                whose = ""
            return (f"forget_page ({whose}la page d'une capacité : son nom en haut de l'écran tactile, lis l'image ; bouton rouge "
                    f"du bas touch 104 168 : OUBLIER = l'oublier, {move} prend sa place (RETOUR sur la page de {move} : "
                    f"la liste) ; retour à la liste : touch 235 171 ou press \"b\")")
        mem = self.ram()
        w = mem.view("<u4")
        alive = {self.buf_text(4 * i - 4) for i in np.flatnonzero(w == self.STRING_MAGIC).tolist() if i and self.alive(4 * i - 4)}
        if party is None:
            party = self.party()
            self.enemies(party)   # (the fighting Pokémon's PP: the battle's, as the screen shows them)
        mons = [m for m in party if len(m["moves"]) == 4 and move not in [x["name"] for x in m["moves"]]]
        mon = next((m for m in mons if m["nick"] in alive), mons[0] if mons else None)
        names = ([f"{x['name']} ({x['type']}, PP {x['pp']}/{x['max_pp']})" for x in mon["moves"]] if mon else
                 [f"capacité {k + 1}" for k in range(4)]) + [f"{move} (la nouvelle : sa page seulement)", "retour"]
        cur = [k for k, (x, y) in enumerate(self.FORGET_CORNERS) if r[y, x] > 200 and g[y, x] < 40 and b[y, x] < 40]
        where = (f"cursor {cur[0] + 1}/6 = {names[cur[0]]} ; " if len(cur) == 1 else
                 "pas de curseur (le 1er appui d'une flèche ou de A le montre sur la 1re) ; ")
        short = [n.split(" (")[0] for n in names]
        spots = ", ".join(f"{n} touch {x} {y}" for n, (x, y) in zip(short, self.FORGET_SPOTS))
        return (f"forget_move (quelle capacité oublier pour apprendre {move} ? {where}"
                f"{mon['nick'] + ' : ' if mon else ''}{' / '.join(names[:4])} ; {names[4]} ; retour = ne pas l'apprendre "
                f"(le jeu demande s'il faut arrêter) ; écran tactile : {spots} ; une capacité choisie montre sa page, "
                f"OUBLIER la remplace)")

    def forget_page(self, move, party):
        """forget_screen's words on a move's page (the new `move`'s, or a move of the learner's: the touch screen's
        page number), "" when not known. party: as forget_screen has it (None: read here)."""
        at = self.party_ui()
        k = int(self.ram()[at + 0x208D]) if at is not None else -1
        if party is None:
            party = self.party()
            self.enemies(party)
        alive = {self.buf_text(4 * i - 4) for i in np.flatnonzero(self.ram().view("<u4") == self.STRING_MAGIC).tolist()
                 if i and self.alive(4 * i - 4)}
        mons = [m for m in party if len(m["moves"]) == 4 and move not in [x["name"] for x in m["moves"]]]
        mon = next((m for m in mons if m["nick"] in alive), mons[0] if mons else None)
        if k == 4:
            return f"page de {move}, la nouvelle capacité : son bouton rouge = RETOUR ; "
        if 0 <= k < 4 and mon:
            x = mon["moves"][k]
            return f"page de {x['name']} ({x['type']}, PP {x['pp']}/{x['max_pp']}) de {mon['nick']} ; "
        return ""

    def learn_question(self, frame, party):
        """A battle asks about a move to learn (two big buttons on the touch screen, red over blue, and the new
        move's name alive): its label for `menu:`, None. The learner: the team's Pokémon with four moves, not that
        one, whose name is alive (the question's template holds it next to the move's); the question: the battle's
        message buffer (an alive string ending with "?")."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384, 20:236].astype(np.int16)
        r, g, b = low[:, :, 0], low[:, :, 1], low[:, :, 2]
        # (the buttons' shares, as play4's two_buttons4: red rows 40..100, blue 112..160; their shading varies)
        red = (r > 130) & (g < 110) & (r > g + 50)
        blue = (b > 90) & (r < 110) & (b > r + 40)
        if float(red[40:100].mean()) < 0.4 or float(blue[112:160].mean()) < 0.4:
            return None
        move = self.learning_move()
        if not move:
            return None
        mem = self.ram()
        w = mem.view("<u4")
        alive, asked = set(), ""
        for i in np.flatnonzero(w == self.STRING_MAGIC).tolist():
            at = 4 * i - 4
            if at < 0 or not self.alive(at):
                continue
            s = self.buf_text(at)
            alive.add(s)
            cap = int(mem[at:at + 2].view("<u2")[0])
            if 64 <= cap < 1024 and s.endswith("?"):
                asked = s
        mons = [m for m in party if move not in [x["name"] for x in m["moves"]]]
        mon = next((m for m in mons if m["nick"] in alive and len(m["moves"]) == 4), None) or next(
            (m for m in mons if m["nick"] in alive), None)
        question = " ".join(asked.split())
        return (f"learn_move (une attaque à apprendre : {move}{' pour ' + mon['nick'] if mon else ''}"
                + (f" ; question : « {question} »" if question else "")
                + " ; deux boutons sur l'écran tactile, leurs mots sur l'image : le rouge du haut touch 128 60, le "
                "bleu du bas touch 128 130 ; press \"a a\" prend le rouge : le premier A montre le curseur)")

    def battle_mon(self, at):
        mem = self.ram()
        if at < 0 or at + self.BM > RAM_LEN:
            return None
        b = BATTLE_MON.read(mem[at:at + self.BM].tobytes())
        sp, level, hp, mx = b["species"], b["level"], b["hp"], b["max_hp"]
        if not (1 <= sp <= 493 and 1 <= level <= 100 and 0 <= hp <= mx <= 999 and mx):
            return None
        name, types = self.species_of(sp)
        status = b["status"]
        return {"species": name, "dex": sp, "level": level, "hp": hp, "max_hp": mx, "types": types,
                "status": ram.status_text(status & 0x7F | status >> 4 & 8),   # (bit 7: badly poisoned)
                "uid": f"{b['personality']:08x}", "ot": b["ot_id"], "move_ids": b["moves"], "pp": b["pp"],
                "shiny": shiny.from_ids(b["ot_id"], b["personality"])}   # (a wild one carries the player's ids)

    def table_ok(self, t):
        """A battle's table starts at offset t: its context (BM_CTX before) is a heap block in use, and its first two
        places hold Pokémon."""
        return t >= self.BM_CTX and self.alive(t - self.BM_CTX) and bool(self.battle_mon(t)) and bool(self.battle_mon(t + self.BM))

    def find_table(self, party):
        """The battle's table by the team's personalities (a BattleMon's): the Pokémon at its first place, or at
        its third (my second one in a double battle); None."""
        w = self.ram().view("<u4")
        for m in party:
            for h in np.flatnonzero(w == int(m["uid"], 16)).tolist():
                t = self.table_near(4 * h - BATTLE_MON.offset("personality"), m)
                if t is not None:
                    return t
        return None

    def table_near(self, at, m):
        """find_table's check of a BattleMon of m's personality at offset at: the table that starts there or two
        places before (m at its third place), None."""
        for t in (at, at - 2 * self.BM):
            b = self.battle_mon(at) if at >= 0 else None
            if b and b["dex"] == m["dex"] and self.table_ok(t):
                return t
        return None

    def enemies(self, party):
        """The Pokémon in front in a battle ([] outside): the fighting Pokémon are in one table, the player's
        first; it is found by the species and the moves of a Pokémon of the team."""
        mem = self.ram()
        if self.battle_at is not None and not self.battle_mon(self.battle_at):
            self.battle_at = None
        if self.battle_at is None:
            if self.on_map() or not party:
                return []
            try:
                self.battle_at = self.find_table(party)
            except Exception:  # noqa: BLE001  (memory being rewritten: by the moves below)
                self.battle_at = None
            if self.battle_at is None:
                self.battle_at = self.table_by_moves(mem, party)
        if self.battle_at is None:
            self.double = False
            return []
        # the table's four places: the player's first, the opponent's first, the player's second, the opponent's
        # second (the last two stay empty, all zero, in a single battle)
        slots = [self.battle_mon(self.battle_at + self.BM * k) for k in range(4)]
        foes, mons = [s for s in (slots[1], slots[3]) if s], [s for s in (slots[0], slots[2]) if s]
        self.double = slots[2] is not None or slots[3] is not None
        self.places = slots
        try:
            self.battle_copy(party)
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            pass
        # the team's Pokémon that fight: their HP, PP and status of the battle (the team's copy is only brought
        # up to date when the battle ends). The same personality first (a move learnt in the battle is not in the
        # team's copy yet), then the same species and moves; a second place nobody of the team fills: a partner's
        taken = set()
        self.fighters = {}   # place in the table -> the Pokémon's number in the team (None: not of the team)
        for place in (0, 2):
            mine = slots[place]
            if not mine:
                continue

            def moves_of(m):
                return [i for i in m.get("move_ids") or [] if i]
            free = [k for k in range(len(party)) if k not in taken and party[k]["dex"] == mine["dex"]]
            # (the battle's own word first: each place's number in its trainer's team, BM_SLOT before the table)
            sel = (BATTLE_CONTEXT.get(mem, "selected_party_slot", self.battle_at - self.BM_CTX)[place]
                   if self.battle_at >= self.BM_SLOT else None)
            same = ([k for k in free if k == sel and party[k].get("uid") == mine["uid"]]
                    or [k for k in free if party[k].get("uid") == mine["uid"] and moves_of(party[k]) == moves_of(mine)]
                    or [k for k in free if party[k].get("uid") == mine["uid"]]
                    or [k for k in free if moves_of(party[k]) == moves_of(mine)])
            self.fighters[place] = same[0] if same else None
            if same:
                m = party[same[0]]
                m["hp"], m["status"] = mine["hp"], mine["status"]
                for move, pp in zip(m["moves"], mine["pp"]):
                    move["pp"] = pp
                taken.add(same[0])
        foe, mine = (foes or [None])[0], (mons or [None])[0]
        # wild or a trainer's: the opponent's trainer number is the one of the team's own Pokémon in front
        try:
            tid = self.trainer_id()
        except Exception:  # noqa: BLE001
            tid = None
        # (either number: the save's, or the leading Pokémon's own as before, should the save's be read wrong)
        own = {n for n in (tid, mine["ot"] if mine else None) if n is not None}
        self.battle_kind = 1 if not foe or not own or foe["ot"] in own else 2
        for mon in foes:   # (the opponent's moves: the window's card only, games.hide_foes keeps them from the agent)
            mon["moves"] = [self.move_of(mid, pp) for mid, pp in zip(mon["move_ids"], mon["pp"]) if mid]
        for mon in foes + mons:
            mon.pop("move_ids", None)
            mon.pop("pp", None)
            mon.pop("ot", None)
            mon.pop("uid", None)
        return foes

    def table_by_moves(self, mem, party):
        """enemies' second search of the battle's table: a team Pokémon's species followed 12 bytes later by its
        four moves, where a table starts; None."""
        for m in party:
            ids = (list(m.get("move_ids") or []) + [0, 0, 0, 0])[:4]
            sign = np.array([m["dex"]], "<u2").tobytes()
            moves = np.array(ids, "<u2").tobytes()
            raw = mem.tobytes()
            at = raw.find(moves)
            while at >= 0:
                if at >= 12 and raw[at - 12:at - 10] == sign and self.table_ok(at - 12):
                    return at - 12
                at = raw.find(moves, at + 2)
        return None

    # the battle's HP bars: a hit moves the bar first, the table's HP drops about 6 frames after it has arrived: the bar
    # is read in the place's health box (HEALTH_BOX4), found by pointers alone from the battle system battle_copy found
    BOX_AT = 0x28                  # (where the health box is in a place's BattlerData: Pt, HG/SS)
    BOX_SPAN = range(0, 0x200, 4)  # (looked for there should another game have it elsewhere)

    def health_box(self, w, data, system, place):
        """The offset of a place's health box in its BattlerData (offset `data`): it points back to the battle system
        (its address) and names its place; None."""
        def ok(at):
            return int(w[(at + 0x0C) // 4]) == system and int(w[(at + 0x24) // 4]) & 0xFF == place
        if ok(data + self.BOX_AT):
            return data + self.BOX_AT
        k = next((k for k in self.BOX_SPAN if ok(data + k)), None)
        if k is not None:
            self.BOX_AT = k
            return data + k
        return None

    @staticmethod
    def box_hp(box):
        """The HP a health box (HEALTH_BOX4's fields) shows. hp_temp is 0 once the bar has arrived: on a K.O. it is
        also the bar's last step."""
        now = box["hp_temp"]
        if box["state"] == 1 and now != HEALTH_BOX_UNSET and (now or box["command"] == HEALTH_BOX_HP):
            return gauge_hp(now, box["max_hp"])
        return min(max(box["cur_hp"], 0), box["max_hp"])

    def hp_bars(self):
        """The HP the battle's bars show at this frame: [("player", party slot, HP), ("enemy", index in `enemies`,
        HP)...], [] outside battles (a partner's Pokémon left out). Never raises."""
        try:
            return self._hp_bars()
        except Exception:  # noqa: BLE001  (called at every frame: never in the way of the game)
            return []

    def _hp_bars(self):
        h, table = getattr(self, "copy_sys", None), self.battle_at   # (h: the system's pointer to the context)
        if table is None or h is None:
            return []
        mem = self.ram()
        w = mem.view("<u4")
        if int(w[h // 4]) != RAM0 + table - self.BM_CTX:   # (another battle's)
            return []
        kind, out, foes = int(w[h // 4 - 1]), [], 0   # (kind: the battle's type)
        for place, p in enumerate(w[h // 4 + 1:h // 4 + 5].tolist()):
            mon = table + self.BM * place
            top = int(w[(mon + self.BM_MAX) // 4])
            if not top or not self.is_ptr(p) or place == 2 and kind & 8:   # (8: that place is a partner's)
                continue
            foes += place & 1
            at = self.health_box(w, p - RAM0, RAM0 + h - BATTLE_SYSTEM4.offset("battle_ctx"), place)
            box = at is not None and HEALTH_BOX4.read(mem[at:at + HEALTH_BOX4.size].tobytes())
            if box and box["max_hp"] == top:   # (else the next Pokémon, its box not there yet)
                out.append(("enemy", foes - 1, self.box_hp(box)) if place & 1 else
                           ("player", box["party_slot"], self.box_hp(box)))
        return out

    def in_battle(self):
        return getattr(self, "battle_kind", 1) if self.battle_at is not None else 0

    def fighter(self, at):
        """A place of the battle's table (ds_layouts.BATTLE_MON: stats, moves, IVs, stat stages (HP, attack,
        defence, speed, sp. attack, sp. defence, accuracy, evasion; 6 neutral), weight, types, ability, level,
        friendship, item) as damage_ds wants it; None when empty."""
        if self.battle_mon(at) is None:
            return None
        import damage_ds
        b = BATTLE_MON.read(self.ram()[at:at + self.BM].tobytes())
        st = b["stat_boosts"]
        return {"species": b["species"], "atk": b["attack"], "def": b["defense"], "spe": b["speed"],
                "spa": b["sp_attack"], "spd": b["sp_defense"], "moves": b["moves"], "ivs": b["ivs"] & 0x3FFFFFFF,
                "stages": {"atk": st[1], "def": st[2], "spa": st[4], "spd": st[5]}, "stages_all": st[1:],
                "weight": b["weight"],
                "types": [damage_ds.TYPES4[t] for t in b["types"] if t < len(damage_ds.TYPES4)],
                "ability": b["ability"], "level": b["level"], "friendship": b["friendship"], "item": b["held_item"],
                "hp": b["hp"], "max_hp": b["max_hp"]}

    def max_damage(self, k, i=0):
        """The never-caught guard's bound (server.unowned_guard): (the most HP move k (1-4) of my Pokémon that chooses
        now (the first one when nobody does) can take from the foe at place i of `enemies`, critical hit included;
        its HP; the move's name), or None when not known. damage_ds does the formula, the ROM's table of moves."""
        import damage_ds
        if self.battle_at is None or not 1 <= k <= 4:
            return None
        who = self.battle_turn()[0]
        who = who if who in (0, 2) else 0
        me = self.fighter(self.battle_at + self.BM * who)
        foes = [p for p in (1, 3) if self.battle_mon(self.battle_at + self.BM * p)]   # (as `enemies` lists them)
        foe = self.fighter(self.battle_at + self.BM * foes[i]) if me and i < len(foes) else None
        table = damage_ds.move_table(self.name, self.family)
        mid = me["moves"][k - 1] if me else 0
        if not foe or not 0 < mid < len(table):
            return None
        double = getattr(self, "double", False)
        partner = self.fighter(self.battle_at + self.BM * (2 - who)) if double else None
        # the weather: the battle context's field conditions (rain 0x3, sun 0x30; seen halving and raising
        # Flamethrower in Platinum)
        field = BATTLE_CONTEXT.get(self.ram(), "field_conditions", self.battle_at - self.BM_CTX)
        weather = {w for w, bits in (("rain", 0x3), ("sun", 0x30)) if field & bits}
        got = damage_ds.max_damage(4, me, foe, mid, table[mid], partner, double, weather)
        return None if got is None else (got, foe["hp"], self.name_of("moves", mid))

    def trainer_id(self):
        """The player's trainer number (TID | SID << 16: what a wild Pokémon carries in battle), None."""
        g = self.general()
        t = g + self.sv["trainer"] if g is not None else self.party_at - self.trainer if self.party_at is not None else None
        return TRAINER_INFO.get(self.ram(), "id", t) if t is not None and t >= 0 else None

    DEX_MARK = DEX_MAGIC   # the Pokédex's data starts with it (ds_layouts.POKEDEX4); then the species caught, seen

    def dex_at(self):
        """Offset in RAM of the Pokédex's data, None when it is not there."""
        mem = self.ram()
        at = getattr(self, "dex_off", None)
        if at is None or POKEDEX4[self.family].get(mem, "magic", at) != self.DEX_MARK:
            # (the game's code holds the mark too, lower in memory: the data is the first one after the team)
            hits = np.flatnonzero(np.frombuffer(mem.tobytes(), "<u4") == self.DEX_MARK) * 4
            after = [int(h) for h in hits if self.party_at is not None and h > self.party_at]
            at = self.dex_off = after[0] if after else None
        return at

    def owned(self, dex):
        """The Pokédex says this species was caught (None: not known now)."""
        at = self.dex_at() if 0 < dex <= 493 else None
        if at is None:
            return None
        byte = int(self.ram()[at + POKEDEX4[self.family].offset("caught") + (dex - 1) // 8])
        return bool(byte >> ((dex - 1) % 8) & 1)

    # the National Pokédex's byte after the mark (POKEDEX4 "national_dex"; PKHeX's DexUpgraded >= 3: D/P general block
    # 0x1415, Pt 0x1643): 1 in a D/P save at Spear Pillar's event and a Pt one on Route 224, 0 before; the byte before
    # it is 1 once the Pokédex is given (D/P). HG/SS: not found (None: the window tells it by the species seen)
    DEX_NATIONAL = {fam: d.offset("national_dex") for fam, d in POKEDEX4.items() if "national_dex" in d.fields}

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen": the flags as bytes (bit (national number - 1)), "national":
        the National Pokédex is given (None: not known)}. After the mark: caught +4, seen +0x44 (64 bytes each, 493
        bits used; the last bytes hold other things). None while the team is not found."""
        at = self.dex_at()
        if at is None:
            return None
        mem, dex = self.ram(), POKEDEX4[self.family]
        return {"owned": dex.get(mem, "caught", at)[:62], "seen": dex.get(mem, "seen", at)[:62],
                "national": bool(dex.get(mem, "national_dex", at)) if "national_dex" in dex.fields else None}
