"""`./g blend [berry]`: the Gen 3 Berry Blender (Mixeur à baies) played by the engine, frame by frame.

Ruby / Sapphire (pokeruby berry_blender.c, struct BerryBlenderData behind the IWRAM pointer gBerryBlenderData) and
Emerald (pokeemerald berry_blender.c, struct BerryBlender behind the EWRAM pointer sBerryBlender) play the same game:
the arrow turns (arrowPos u16 += speed every frame); A pressed while (arrowPos >> 8) + 24 lies in
[start + 20, start + 28) of the player's marker (start = sArrowHitRangeStart[arrowId] = 32, 224, 96, 160, 0, the
same table in every version; arrowId = playerIdToArrowId[0]) is a BEST hit (wider [start, start + 48): GOOD,
elsewhere: MISS). The game reads the press against the arrow of the frame it is read in, after that frame's
arrowPos += speed: so A goes down on the frame where arrowPos + speed falls in the BEST range, one frame long, and
never twice in a row (a miss slows the wheel). The struct offsets were read in RAM (the same in every language of
a family): see LAYOUT. FireRed / LeafGreen have no blender.
"""
import unicodedata

import games
import menus

# the hit range start of each arrow (sArrowHitRangeStart / gUnknown_08216303: the same bytes in R/S and Emerald)
POUCH = menus.Menu()   # the berry pouch's list (menus.Menu: up / down, one row a press, it scrolls)
HIT_START = (32, 224, 96, 160, 0)
# Pokéblock colours (pret PBLOCK_CLR_*), as the French games name them
COLOURS = ["?", "ROUGE", "BLEU", "ROSE", "VERT", "JAUNE", "VIOLET", "INDIGO", "MARRON", "BLEU CIEL", "OLIVE", "GRIS",
           "NOIR", "BLANC", "OR"]
FLAVOURS = ["épicé", "sec", "sucré", "amer", "acide"]

# per family: the struct pointer's symbol, the play and the end callbacks, the first / last function of
# berry_blender.c (English table: a translated ROM moves the whole file by the same amount as the play callback, which
# the language patch gives), struct offsets (arrowPos, speed, maxRPM, gameEndState, playerIdToArrowId[4] u16,
# scores[4][BEST, GOOD, MISS] u16), the save's Pokéblock case (SaveBlock1, 40 slots of 8 bytes: color, spicy, dry,
# sweet, bitter, sour, feel)
LAYOUT = {
    "emerald": {"ptr": "sBerryBlender", "play": "CB2_PlayBlender", "end_cb": "CB2_EndBlenderGame",
                "first": "VBlankCB_BerryBlender", "last": "Blender_AddTextPrinter",
                "arrow": 0x4A, "speed": 0x4C, "rpm": 0x4E, "end": 0x63, "arrow_id": 0x96, "scores": 0x124,
                "case": 0x848},
    "rs": {"ptr": "gBerryBlenderData", "play": "sub_80501FC", "end_cb": "sub_8050954",
           "first": "Blender_ControlHitPitch", "last": "ShowBerryBlenderRecordWindow",
           "arrow": 0x54, "speed": 0x56, "rpm": 0x5A, "end": 0x6F, "arrow_id": 0xA2, "scores": 0x14C, "case": 0x7F8},
}
END_QUESTION = 10   # gameEndState: "Blend another berry?" yes / no waiting (both families)
CASE_SLOTS = 40
# a full case: the blender's NPCs refuse before the pouch, and a YES to "another berry?" only says it is full
FULL = ("la BOITE POKéBLOCS est pleine (40 Pokéblocs) : pas de place pour un nouveau. Fais de la place d'abord : SAC → "
        "BOITE POKéBLOCS → un Pokéblock → le donner à un Pokémon (ou le jeter)")


def _norm(s):
    """A berry's name compared without accents, case, punctuation nor the word BERRY / BAIE."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().upper()
    s = "".join(c if c.isalnum() else " " for c in s)
    return " ".join(w for w in s.split() if w not in ("BAIE", "BERRY"))


class Blender:
    def __init__(self, g):
        self.g, self.r, self.b = g, g.r, g.r.bus
        self.name = g.name
        self.fam = games.GAMES[g.name].get("game3")
        self.lay = LAYOUT.get(self.fam)

    # where the game is -------------------------------------------------------------------------
    def en_sym(self, label):
        """(address, size) of a label in the English table."""
        return next(((a, s) for a, s, n in games.gba_sym_lines(self.name) if n == label.upper()), (0, 0))

    def play_cb(self):
        return self.r.s(self.lay["play"]) & ~1

    def shift(self):
        """How far this ROM moved berry_blender.c from the English one."""
        return self.play_cb() - (self.en_sym(self.lay["play"])[0] & ~1)

    def end_cb(self):
        return (self.en_sym(self.lay["end_cb"])[0] & ~1) + self.shift()

    def in_blender(self):
        """callback2 is one of berry_blender.c's (loading, countdown, play, results, the question)."""
        lo = self.en_sym(self.lay["first"])[0] + self.shift()
        last, size = self.en_sym(self.lay["last"])
        return lo <= self.r.callback2() < last + size + self.shift()

    def bag_cb(self):
        return self.r.s("CB2_BagMenuRun" if self.fam == "emerald" else "sub_80A3118") & ~1

    def base(self):
        p = self.b.u32(self.r.s(self.lay["ptr"]))
        return p if 0x02000000 <= p < 0x02040000 else 0

    def u16(self, off):
        return self.b.u16(self.base() + off)

    def end_state(self):
        return self.b.u8(self.base() + self.lay["end"])

    def pouch_open(self):
        """The bag opened by the blender's script on its berries (Emerald gBagPosition.location 5 =
        ITEMMENULOCATION_BERRY_BLENDER; R/S: a waiting script that called special 0xA1, ChooseBerryForMachine)."""
        r = self.r
        if r.callback2() != self.bag_cb():
            return False
        if self.fam == "emerald":
            return self.b.u8(r.s("gBagPosition") + 4) == 5
        return self.b.u8(r.s("sScriptContext1Status")) == 1 and r.script_special() == 0xA1

    def where(self):
        if not self.r.ready():
            return ""
        if self.pouch_open():
            return "pouch"
        if self.in_blender():
            cb = self.r.callback2()
            if cb == self.play_cb():
                return "play"
            if cb == self.end_cb():   # (results, ranking, the Pokéblock message, the question)
                return "question" if self.base() and self.end_state() == END_QUESTION else "ending"
            return "loading"   # (the screen built, the countdown; its struct may still be an old one)
        return ""

    # the berry pouch ---------------------------------------------------------------------------
    def pouch_rows(self):
        """([item id or 0 for CLOSE BAG...], cursor index) of the berry list on screen; None when not readable."""
        r, b = self.r, self.b
        if self.fam == "emerald":
            pocket = b.u8(r.s("gBagPosition") + 5)
            slots = b.u32(r.s("gBagPockets") + 8 * pocket)
            lists = r.list_menus()
            if pocket != 3 or not lists:
                return None
            ids = [b.u16(slots + 4 * v) if 0 <= v < 255 else 0 for _, v in lists[0]["rows"]]
            return ids, lists[0]["top"] + lists[0]["row"]
        pocket = b.u8(r.s("sCurrentBagPocket"))
        if pocket != 3:
            return None
        cur, top, n = (b.u8(r.s("gBagPocketScrollStates") + 4 * pocket + k) for k in range(3))
        slots = b.u32(r.s("gCurrentBagPocketItemSlots"))
        return [b.u16(slots + 4 * j) for j in range(min(n, 64))] + [0], top + cur

    def item_name(self, item):
        e = self.r.items[item] if 0 < item < len(self.r.items) else {}
        return self.r.local(e) if e else "?"

    def find_berry(self, ids, want):
        """The row index of the berry asked (any language's name, a part of it is enough), else a French error."""
        w = _norm(want)
        if not w:
            return None, "nom de baie vide"
        found = []
        for i, item in enumerate(ids):
            if not item:
                continue
            e = self.r.items[item] if item < len(self.r.items) else {}
            names = {_norm(n) for n in list((e.get("localised_names") or {}).values()) + [e.get("name", "")]}
            if w in names:
                return i, ""
            if any(w in n for n in names):
                found.append(i)
        if len(found) == 1:
            return found[0], ""
        berries = ", ".join(self.item_name(i) for i in ids if i)
        if found:
            return None, f"« {want} » désigne plusieurs baies ({', '.join(self.item_name(ids[i]) for i in found)})"
        return None, f"pas de baie « {want} » dans la poche (baies : {berries or 'aucune'})"

    def context_open(self):
        """The berry's little menu is open (Emerald: its input task; sMenu alone keeps the blender's last yes / no;
        R/S: gMenu, which a yes / no leaves empty)."""
        if self.fam == "emerald":
            return bool(self.r.task_named(("TASK_ITEMCONTEXT_NORMAL", "TASK_ITEMCONTEXT_SINGLEROW",
                                           "TASK_ITEMCONTEXT_MULTIPLEROWS")))
        return bool(self.r.menu_cursor())

    def confirm_on_cursor(self):
        """The berry's little menu is open with its cursor on CONFIRM (Emerald item action 10 or 13, R/S 9)."""
        r = self.r
        mc = r.menu_cursor()
        if not mc or not self.context_open():
            return False
        if self.fam == "emerald":
            bm = self.b.u32(r.s("gBagMenu"))
            acts = list(r.mem(self.b.u32(bm + 0x820), mc[1]))
            return mc[0] < len(acts) and acts[mc[0]] in (10, 13)
        lst = self.b.u32(r.s("sPopupMenuActionList"))
        acts = list(self.b.bytes(lst, mc[1])) if 0x08000000 <= lst < 0x0A000000 else []
        return mc[0] < len(acts) and acts[mc[0]] == 9

    def choose(self, want):
        """Put the berry in the blender: cursor on it, A (its menu, cursor on CONFIRM), A. ("" or why not, its name)."""
        g = self.g
        got = self.pouch_rows()
        if got is None:
            return "la poche BAIES n'est pas affichée (left / right : poche) : mets-la, puis ./g blend <baie>", ""
        ids, cur = got
        if want:
            k, why = self.find_berry(ids, want)
            if k is None:
                return why, ""
        else:   # (no name: the berry under the cursor)
            k = cur
            if k >= len(ids) or not ids[k]:
                return "le curseur est sur FERMER LE SAC : ./g blend <baie> (le nom d'une baie de la poche)", ""
        name = self.item_name(ids[k])

        def look():
            got = self.pouch_rows()
            return None if got is None else got[1]
        res = menus.drive(look, g.run_seq, k, menu=POUCH, tries=80)
        if res.why == "lost":
            return "la poche s'est fermée", name
        if not res:
            return "le curseur de la poche ne va pas sur la baie", name
        for _ in range(2):   # (a bag just opened can still be fading in: A once more if no menu came)
            g.run_seq("a")
            for _ in range(40):
                if self.context_open():
                    break
                g.tick(1)
            if self.context_open():
                break
        if not self.confirm_on_cursor():
            return (f"le menu de {name} n'est pas sur CONFIRMER : rien n'est mis ; regarde l'image (press b pour "
                    "revenir à la poche)"), name
        g.run_seq("a")
        for _ in range(120):
            if self.in_blender():
                return "", name
            g.tick(1)
        return "la baie n'est pas partie au mixeur (regarde l'image)", name

    # the blender ---------------------------------------------------------------------------
    def case(self):
        return bytes(self.b.bytes(self.r.sb1() + self.lay["case"], 8 * CASE_SLOTS))

    def free_slots(self):
        """Empty slots of the case (colour 0, as GetFirstFreePokeblockSlot tests)."""
        c = self.case()
        return sum(1 for k in range(CASE_SLOTS) if not c[8 * k])

    def play(self):
        """From the loading screen / countdown to the end of the spinning: (BEST, GOOD, MISS, presses) or a
        French error."""
        g, lay = self.g, self.lay
        for _ in range(1800):   # (the countdown: ~10 s)
            if self.r.callback2() == self.play_cb():
                break
            if not self.in_blender() or self.r.callback2() == self.end_cb():
                return "le mixeur s'est fermé avant de tourner"
            g.tick(1)
        else:
            return "le mixeur ne démarre pas (regarde l'image)"
        start = HIT_START[self.b.u8(self.base() + lay["arrow_id"]) % len(HIT_START)]
        presses, held = 0, False
        try:
            for _ in range(7200):   # (a blend lasts 10 to 30 s)
                if self.r.callback2() != self.play_cb():
                    break
                pos = self.u16(lay["arrow"])
                speed = self.u16(lay["speed"])
                speed -= 0x10000 if speed & 0x8000 else 0
                # the arrow as the game will read it this frame (its += speed comes first), and the next frame
                d1 = ((((pos + speed) & 0xFFFF) >> 8) + 24) - start
                d2 = ((((pos + 2 * speed) & 0xFFFF) >> 8) + 24) - start
                # BEST, or GOOD when the wheel turns so fast that the next frame jumps over the BEST range
                hit = 20 <= d1 < 28 or (0 <= d1 < 20 and d2 >= 28)
                press = not held and hit and self.end_state() == 0
                if held:   # (one frame down, then up: a new press needs a release between)
                    g.emu.release("a")
                    held = False
                if press:
                    g.emu.press("a")
                    held, presses = True, presses + 1
                g.tick(1)
            else:
                return "le mixeur tourne encore après 2 minutes (regarde l'image)"
        finally:
            g.emu.release("a")
        sc = [self.u16(lay["scores"] + 2 * k) for k in range(3)]
        return sc + [presses]

    def finish(self):
        """After the spinning: the results, the ranking and the Pokéblock message (A), up to the question "blend another
        berry?" (left for the agent). True once there."""
        g = self.g
        for f in range(3600):
            if not self.in_blender():
                return False
            st = self.end_state()
            if st == END_QUESTION:
                g.tick(10)   # (its yes / no box drawn)
                return True
            # 5 / 6: results, ranking, Pokéblock message, each waits for A; 7.. go on by themselves. A is never
            # pressed past them: the question's yes / no would take it
            if st in (5, 6) and f % 40 == 0:
                g.emu.press("a")
                g.tick(2)
                g.emu.release("a")
            g.tick(1)
        return False

    def run(self, want):
        if self.lay is None:
            return ("blend: pas de Mixeur à baies dans ce jeu (Rubis / Saphir / Émeraude seulement ; Rouge Feu et "
                    "Vert Feuille n'en ont pas)")
        if not self.r.ready():
            return "blend: aucune partie chargée"
        before_case = self.case()
        where = self.where()
        did = []
        if not self.free_slots():   # (never a blend whose Pokéblock has nowhere to go)
            then = {"question": "ici réponds NON : press \"down a\"", "pouch": "ici ferme la poche : press b"}
            return f"blend: {FULL} ; {then.get(where, 'puis reparle au mixeur')}"
        if where == "question":
            if not want:
                return ("blend: le mixeur demande s'il faut mixer une autre baie : ./g blend <baie> pour remixer "
                        "(OUI et la baie choisie), sinon press \"down a\" (NON, retour à la salle)")
            self.g.run_seq("a")   # (OUI: the yes / no's default)
            for f in range(900):   # ("starting the blender", "choose a berry", each waits for A: then the pocket)
                if self.r.callback2() == self.bag_cb() and self.pouch_rows():
                    break
                if self.in_blender() and f % 40 == 39:
                    self.g.run_seq("a")
                self.g.tick(1)
            else:
                return "blend: OUI répondu mais la poche BAIES ne s'ouvre pas (regarde l'image)"
            self.g.tick(20)
            where = "pouch"
            did.append("OUI (encore une baie)")
        if where == "pouch":
            why, name = self.choose(want)
            if why:
                return "blend: " + " ; ".join(did + [why])
            did.append(f"baie mise : {name}")
            where = "loading"
        if where == "":
            return ("blend: pas au mixeur. D'abord : parle au MIXEUR (Hall des Concours de Nénucrique : face à la "
                    "machine entourée de joueurs, press a), réponds OUI à ses questions (./g text, press a) jusqu'à "
                    "la poche BAIES ouverte ; puis ./g blend <baie>. Il faut une BOITE POKéBLOCS et des baies")
        if where in ("loading", "play"):
            res = self.play()
            if isinstance(res, str):
                return "blend: " + " ; ".join(did + [res])
            best, good, miss, presses = res
            did.append(f"mixage : {best} parfaits, {good} bons, {miss} ratés ({presses} appuis sur A)")
        if not self.finish():
            return "blend: " + " ; ".join(did + ["la fin du mixage n'est pas lue (regarde l'image)"])
        rpm = self.u16(self.lay["rpm"])
        did.append(f"vitesse max {rpm // 100},{rpm % 100:02d} tr/min")
        did.append(self.made(before_case) or "aucun Pokéblock nouveau lu dans la BOITE POKéBLOCS")
        if not self.free_slots():
            full = FULL.replace("est pleine", "est maintenant pleine", 1)
            did.append(f"à l'écran : « mixer une autre BAIE ? » OUI / NON ; {full} : réponds NON (press \"down a\")")
        else:
            did.append("à l'écran : « mixer une autre BAIE ? » OUI / NON ; remixer : ./g blend <baie> ; sinon press "
                       "\"down a\" (NON, retour à la salle)")
        return " ; ".join(did)

    def made(self, before):
        """The Pokéblock the blend put in the case (the slot that changed), as "fait : POKéBLOC ROUGE niveau 12..."."""
        after = self.case()
        for k in range(CASE_SLOTS):
            new, old = after[8 * k:8 * k + 7], before[8 * k:8 * k + 7] if before else b""
            if new != old and new[0]:
                colour, *flav, feel = new
                lvl = max(flav)
                taste = ", ".join(f"{n} {v}" for n, v in zip(FLAVOURS, flav) if v)
                name = COLOURS[colour] if colour < len(COLOURS) else f"couleur {colour}"
                return (f"fait : POKéBLOC {name} niveau {lvl}, onctuosité {feel} ({taste or 'sans goût'}) "
                        f"[BOITE POKéBLOCS, case {k + 1}]")
        return ""


def command(g, cmd):
    """The `blend` op (server.Game.handle): play the blender from the berry pouch, the spinning or its end question."""
    if g.gen != 3 or g.blind or g.ops:
        return "blend: le Mixeur à baies n'existe qu'en 3e génération (Rubis, Saphir, Émeraude)"
    return Blender(g).run(str(cmd.get("berry") or "").strip())
