"""`./g concours [etat]`: a Gen 3 Pokémon Contest (Hoenn: Ruby / Sapphire / Emerald, any language) played by the engine.

The appeals (5 turns: a move each) are turn-based but the agent cannot see their state, so the engine plays them: each
turn it reads the contest in RAM and picks the move with the best estimated value, then goes through the results and
the field script up to the lobby. FireRed / LeafGreen have no contests.

Where the state is (pokeemerald / pokeruby contest.c, the struct layouts checked in RAM, the same in every language):
- gContestMons[4] (0x40 each: species u16, nickname[11] +2, trainer name[8] +0xD, moves u16[4] +0x1E, cool..tough +0x26),
  gContestPlayerMonIndex, gContestantTurnOrder[4] (the position of contestant i this turn), gSpecialVar_ContestCategory
  / Rank, at the end gContestFinalStandings[4] (0 = first) and gContestMonRound1Points / Round2Points / TotalPoints.
- struct Contest (Emerald: *gContestResources->contest; R/S: gSharedMem + 0x19204): playerMoveChoice +0 (the cursor),
  appealNumber +1 (the turn, 0..4), applauseLevel +0x13 (the crowd's excitement, 0..4).
- struct ContestantStatus[4] (0x1C each; Emerald: *gContestResources->status, R/S: gSharedMem + 0x19260): baseAppeal
  s16 +0, appeal s16 +2 (this turn), pointTotal s16 +4, currMove +6, prevMove +8, moveCategory +0xA, +0xB ranking:2 /
  moveRepeatCount:3 (bits 3-5) / noMoreTurns (bit 6) / nervous (bit 7), +0xC numTurnsSkipped:2, condition s8 +0xD,
  flags +0x10 (resistant, immune, moreEasilyStartled), +0x11 (turnSkipped bit 2, exploded bit 3), +0x15 (repeatedMove
  bit 0, hasJudgesAttention bit 4), repeatedMovePenalty +0x18.
- ROM: gContestMoves[move] (8 bytes: effect, category, comboStarterId, comboMoves[5]) and gContestEffects[effect] (4:
  effectType, appeal, jam). A combo: the previous move's comboStarterId is in this move's comboMoves, the judge's
  attention kept (AreMovesContestCombo / IsContestantAllowedToCombo).
"""
import ram3
import games
import menus

MOVES = menus.Menu(4)   # the contest's move list (menus.Menu: up / down)
CATS = ["SANG-FROID", "BEAUTÉ", "GRÂCE", "INTELLIGENCE", "ROBUSTESSE"]   # (cool, beauty, cute, smart, tough: French words)
RANKS = ["NORMAL", "SUPER", "HYPER", "MASTER"]
RIBBON_RANKS = ["", "NORMAL", "SUPER", "HYPER", "MASTER"]
# sContestExcitementTable[contest category][move category]: +1 the crowd gets excited (+1 heart, +6 when it fills the
# meter), -1 it cools down (the meter drops, no heart lost); the same bytes in every game
EXCITE = [[1, 0, -1, -1, 0], [0, 1, 0, -1, -1], [-1, 0, 1, 0, -1], [-1, -1, 0, 1, 0], [0, -1, -1, 0, 1]]
# the 48 contest move effects (pret CONTEST_EFFECT_*), told in French (the agent reads them in `etat`)
EFFECTS = [
    "démo très réussie",
    "très réussie, mais le lanceur s'effraie plus facilement ce tour",
    "démo superbe, mais plus aucune démo ensuite (à garder pour le dernier tour)",
    "peut être répétée sans lasser le jury",
    "protège une fois contre l'effroi",
    "protège contre l'effroi jusqu'à la fin du tour",
    "protège un peu contre l'effroi",
    "le lanceur s'effraie moins facilement",
    "effraie un peu le Pokémon passé juste avant",
    "effraie un peu ceux passés avant",
    "effraie le Pokémon passé juste avant",
    "effraie ceux passés avant",
    "effraie beaucoup le Pokémon passé juste avant",
    "effraie beaucoup ceux passés avant",
    "effraie celui passé juste avant (force au hasard)",
    "effraie ceux passés avant (force au hasard)",
    "détourne l'attention du jury de ceux passés avant",
    "effraie ceux qui ont l'attention du jury",
    "effraie ceux passés avant, mais le lanceur saute le tour suivant",
    "effraie ceux qui ont fait une démo du même type",
    "effraie ceux qui ont fait une démo SANG-FROID",
    "effraie ceux qui ont fait une démo BEAUTÉ",
    "effraie ceux qui ont fait une démo GRÂCE",
    "effraie ceux qui ont fait une démo INTELLIGENCE",
    "effraie ceux qui ont fait une démo ROBUSTESSE",
    "rend nerveux le Pokémon suivant",
    "rend nerveux ceux qui passent après",
    "fait baisser la forme de ceux passés avant",
    "effraie beaucoup ceux qui sont en forme",
    "meilleure si le lanceur passe en premier",
    "meilleure si le lanceur passe en dernier",
    "vaut autant que toutes les démos d'avant réunies",
    "vaut autant que la démo juste avant",
    "meilleure plus le lanceur passe tard",
    "qualité au hasard",
    "meilleure si la démo d'avant est du même type",
    "meilleure si la démo d'avant est d'un autre type",
    "dépend de la démo d'avant",
    "améliore la forme du lanceur, évite la nervosité",
    "meilleure si le lanceur est en forme",
    "le lanceur passera plus tôt au tour suivant",
    "le lanceur passera plus tard au tour suivant",
    "rend plus probable le mélange de l'ordre",
    "mélange l'ordre de passage du tour suivant",
    "enthousiasme le public dans tous les concours",
    "effraie beaucoup ceux qui ont bien réussi leur démo",
    "meilleure si le public est enthousiaste",
    "empêche le public de s'enthousiasmer pour la suite du tour",
]
# effect ids the heuristic treats specially (pret CONTEST_EFFECT_*)
(E_EASILY_STARTLED, E_NO_MORE_MOVES, E_REPEATABLE, E_SKIP_TURN, E_IMPROVE_CONDITION, E_GOOD_CONDITION,
 E_EXCITE_ANY, E_DONT_EXCITE) = 1, 2, 3, 18, 38, 39, 44, 47
FUTURE = 0.8   # the weight of the later turns' plan (their order, startles, the judge's attention are guesses)
# avoid startle (the whole turn, slightly, less easily; once: see value): the share of the startles to come it spares
PROTECT = {5: 1.0, 6: 0.6, 7: 0.5}

# per family: the contest screen's callback, the results screen's callback (English names of the game's own table)
FAMILY = {"emerald": {"main": "CB2_ContestMain", "results": "CB2_ShowContestResults"},
          "rs": {"main": "ContestMainCallback2", "results": "sub_80C2430"}}
TASKS = {"select": "Task_HandleMoveSelectInput"}
# the contest screen's tasks whose texts wait for A (R/S: the appeals' messages too; Emerald's go on by themselves): "Appeal
# no. k", the appeals, the round's result, the end
A_TASKS = ("Task_TryShowMoveSelectScreen", "Task_DoAppeals", "Task_PrintRoundResultText", "Task_WaitPrintRoundResult",
           "Task_WaitPrintRoundResultText", "Task_WaitForOutOfTimeMsg")
# French builds: contest.c and the results file sit at a fixed distance from the English table this game uses, the
# ROM tables elsewhere (all found by content: the English function bytes with their BL / pointers masked, the tables'
# bytes)
FRENCH = {"emerald": {"code": -0x388, "results": -0x378, "moves": 0x08590694, "effects": 0x085911AC},
          "rubis": {"code": 0x21C, "results": 0x290, "moves": 0x083D7090, "effects": 0x083D7BA8},
          "saphir": {"code": 0x21C, "results": 0x290, "moves": 0x083D6BC0, "effects": 0x083D76D8}}
RS_CONTEST, RS_STATUS = 0x02019204, 0x02019260   # gSharedMem + 0x19204 / + 0x19260 (Ruby / Sapphire)
STAGE_GROUP, STAGE_MAPS = 25, range(28, 40)   # the contest stages (Emerald ContestHall*, R/S LinkContestRoom*)
MIN_PACE = 2   # a contest lasts ~6 min (R/S ~7) at 1x: played at 2x at least (the client waits 5 min per command)

ENTER = ("Pour participer : au HALL DES CONCOURS (Émeraude : Nénucrique, tous les rangs ; Rubis / Saphir : Vergazon "
         "NORMAL, Autéquia SUPER, Poivressel HYPER, Nénucrique MASTER), parle à l'hôtesse du comptoir de gauche "
         "(face à elle, press a), ./g text, choisis (press down / a) INSCRIPTION, le rang (Émeraude), la catégorie "
         "(SANG-FROID, BEAUTÉ, GRÂCE, INTELLIGENCE, ROBUSTESSE), puis le Pokémon dans l'équipe (press a) ; ./g text "
         "jusqu'à la scène, puis ./g concours. Rubis / Saphir : il faut le PASSECONCOURS (l'hôtesse de Vergazon le "
         "donne) ; au-dessus de NORMAL, le ruban du rang d'avant dans la même catégorie")


def _s16(v):
    return v - 0x10000 if v & 0x8000 else v


def hearts(points, sign=True):
    """Appeal points as the game's hearts (10 points each), signed or not, with the word."""
    h = points / 10
    num = (f"{h:+.0f}" if sign else f"{h:.0f}") if h == int(h) else (f"{h:+.1f}" if sign else f"{h:.1f}")
    return f"{num} cœur{'s' if abs(h) >= 2 else ''}"


class Contest:
    def __init__(self, g):
        self.g, self.r, self.b = g, g.r, g.r.bus
        self.name = g.name
        self.fam = games.GAMES[g.name].get("game3")
        self.fr = FRENCH.get(g.name, {})
        self._moves = self._effects = None
        self._en = {}

    # addresses ---------------------------------------------------------------------------------
    def en(self, label):
        """A label's address in the English table this game uses (0 when absent)."""
        key = label.upper()
        if key not in self._en:
            self._en[key] = next((a for a, s, n in games.gba_sym_lines(self.name) if n == key), 0)
        return self._en[key]

    def code(self, label, part="code"):
        a = self.en(label)
        return (a & ~1) + self.fr.get(part, 0) if a else -1

    def sym(self, label):
        return self.r.s(label)

    def tasks(self):
        """The functions of the running tasks."""
        base, out = self.sym("gTasks"), set()
        for i in range(16):
            if self.b.u8(base + 0x28 * i + 4):
                out.add(self.b.u32(base + 0x28 * i) & ~1)
        return out

    def task(self, key):
        return self.code(TASKS[key]) in self.tasks()

    def tables_ok(self):
        """The ROM tables are where they should be (HIGHLY_APPEALING 40, the explosion's 80)."""
        e = self.effects()
        return len(e) == 48 and e[0][1:] == (40, 0) and e[2][1:] == (80, 0)

    def effects(self):
        if self._effects is None:
            a = self.fr.get("effects") or self.en("gContestEffects")
            raw = self.r.mem(a, 4 * 48)
            self._effects = [tuple(raw[4 * k:4 * k + 3]) for k in range(len(raw) // 4)]
        return self._effects

    def move_data(self, mid):
        """(effect, category, combo starter id, combo moves) of a move."""
        if self._moves is None:
            a = self.fr.get("moves") or self.en("gContestMoves")
            self._moves = self.r.mem(a, 8 * 355)
        raw = self._moves[8 * mid:8 * mid + 8] if 0 < mid < 355 else bytes(8)
        return raw[0], raw[1] & 7, raw[2], [c for c in raw[3:8] if c]

    def combo(self, prev, mid):
        """AreMovesContestCombo: prev starts a combo this move finishes."""
        start = self.move_data(prev)[2] if prev else 0
        return bool(start) and start in self.move_data(mid)[3]

    def contest_base(self):
        if self.fam == "emerald":
            res = self.b.u32(self.sym("gContestResources"))
            return self.b.u32(res) if 0x02000000 <= res < 0x02040000 else 0
        return RS_CONTEST

    def status_base(self):
        if self.fam == "emerald":
            res = self.b.u32(self.sym("gContestResources"))
            return self.b.u32(res + 4) if 0x02000000 <= res < 0x02040000 else 0
        return RS_STATUS

    # where the game is -------------------------------------------------------------------------
    def where(self):
        """"select" (a move to pick), "contest" (the contest screen), "results", "stage" (the stage's script, before
        or after the appeals), "" elsewhere."""
        r = self.r
        if not r.ready():
            return ""
        cb = r.callback2()
        if cb == self.code(FAMILY[self.fam]["main"]):
            return "select" if self.task("select") else "contest"
        if cb == self.code(FAMILY[self.fam]["results"], "results"):
            return "results"
        if self.on_stage():   # (on the field, or the warp onto it still fading in)
            return "stage"
        return ""

    def on_stage(self):
        loc = self.r.sb1() + 4
        return self.b.u8(loc) == STAGE_GROUP and self.b.u8(loc + 1) in STAGE_MAPS

    # reading the contest -----------------------------------------------------------------------
    def player(self):
        return self.b.u8(self.sym("gContestPlayerMonIndex")) & 3

    def category(self):
        return self.b.u16(self.sym("gSpecialVar_ContestCategory")) % 5

    def rank(self):
        return self.b.u16(self.sym("gSpecialVar_ContestRank")) % 4

    def appeal_number(self):
        return self.b.u8(self.contest_base() + 1)

    def applause(self):
        return min(self.b.u8(self.contest_base() + 0x13), 5)

    def order(self):
        return list(self.r.mem(self.sym("gContestantTurnOrder"), 4))

    def mon(self, i):
        raw = self.r.mem(self.sym("gContestMons") + 0x40 * i, 0x40)
        sp = int.from_bytes(raw[0:2], "little")
        species = self.r.local(self.r.species[sp]) if 0 < sp < len(self.r.species) else "?"
        nick = ram3.decode(raw[2:13]) or species
        moves = [int.from_bytes(raw[0x1E + 2 * k:0x20 + 2 * k], "little") for k in range(4)]
        return {"nick": nick, "species": species, "trainer": ram3.decode(raw[0xD:0x15]),
                "moves": [m for m in moves if m], "conditions": list(raw[0x26:0x2B])}

    def status(self, i):
        raw = self.r.mem(self.status_base() + 0x1C * i, 0x1C)
        u16 = lambda o: int.from_bytes(raw[o:o + 2], "little")   # noqa: E731
        return {"base": _s16(u16(0)), "appeal": _s16(u16(2)), "total": _s16(u16(4)), "move": u16(6), "prev": u16(8),
                "cat": raw[0xA], "ranking": raw[0xB] & 3, "repeats": (raw[0xB] >> 3) & 7,
                "no_more": bool(raw[0xB] & 0x40), "nervous": bool(raw[0xB] & 0x80), "skipped": raw[0xC] & 3,
                "condition": _s16(raw[0xD] | (0xFF00 if raw[0xD] & 0x80 else 0)), "flags": raw[0x10],
                "flags2": raw[0x11], "attention": bool(raw[0x15] & 0x10), "repeated": bool(raw[0x15] & 1)}

    def move_name(self, mid):
        mv = self.r.moves[mid] if 0 < mid < len(self.r.moves) else None
        return self.r.local(mv).upper() if mv else f"capacité {mid}"

    # the heuristic -----------------------------------------------------------------------------
    def context(self):
        """What the choice depends on: the turn, the order, who appeals before / after the player."""
        p, order = self.player(), self.order()
        st = [self.status(i) for i in range(4)]
        active = [i for i in range(4) if not st[i]["no_more"] and not st[i]["skipped"]]
        pos = order[p]
        prev = sorted((i for i in active if order[i] < pos), key=lambda i: order[i])
        nxt = [i for i in active if order[i] > pos]
        return {"p": p, "order": order, "st": st, "pos": pos, "prev": prev, "next": nxt,
                "turn": self.appeal_number(), "applause": self.applause(), "cat": self.category(),
                "last_pos": max((order[i] for i in active), default=3)}

    def excitement(self, ctx):
        """A move that excites the crowd, after the ones before it this turn (each may excite it too: the share of its
        moves that do): its expected bonus (+10, or +60 when it fills the meter, which then starts again) and the
        chance it leaves the meter one short of full for the next contestant."""
        odds = [self.excite_share(i, ctx["cat"]) for i in ctx["prev"]]
        bonus = short = 0.0
        for bits in range(1 << len(odds)):
            level, p = ctx["applause"], 1.0
            for k, q in enumerate(odds):
                if bits >> k & 1:
                    level, p = (0 if level + 1 > 4 else level + 1), p * q
                else:
                    p *= 1 - q
            bonus += p * (60 if level + 1 > 4 else 10)
            short += p * (level + 1 == 4)
        return bonus, short

    def excite_share(self, i, cat):
        """The share of contestant i's moves that excite the crowd of this contest."""
        moves = self.mon(i)["moves"]
        hits = sum(EXCITE[cat][self.move_data(m)[1]] > 0 or self.move_data(m)[0] == E_EXCITE_ANY for m in moves)
        return hits / len(moves) if moves else 0.5

    def cat_share(self, i, cat):
        """The share of contestant i's moves of a category (its appeal this turn is one of them)."""
        moves = self.mon(i)["moves"]
        return sum(self.move_data(m)[1] == cat for m in moves) / len(moves) if moves else 0.0

    def incoming(self, ctx, cat):
        """The startle (points) the contestants after the player may inflict on an appeal of this category: each picks
        one of its four moves (all taken as equally likely); a startle hits those who appealed before it."""
        me, total = ctx["st"][ctx["p"]], 0.0
        for i in ctx["next"]:
            moves = self.mon(i)["moves"]
            right_after = ctx["order"][i] == ctx["pos"] + 1
            acc = 0.0
            for m in moves:
                e, c = self.move_data(m)[:2]
                acc += self.startle_points(e, c, self.effects()[e][2], cat, right_after, me)
            total += acc / len(moves) if moves else 0
        return total

    @staticmethod
    def startle_points(e, c, jam, cat, right_after, me):
        """incoming: the startle (points) one move (effect e, category c, its jam) of a contestant after the player
        inflicts on the player's appeal of category cat (right_after: it appeals just after the player)."""
        if e in (8, 10, 12, 14):   # (the one just before it)
            return (40 if e == 14 else jam) if right_after else 0
        if e in (9, 11, 13, E_SKIP_TURN, 17):
            return jam
        if e == 15:
            return 20
        if e == 19:
            return 40 if c == cat else 10
        if 20 <= e <= 24:
            return 40 if e - 20 == cat else 10
        if e == 28:
            return 40 if me["condition"] > 0 else 10
        if e == 45:
            return 15
        return 0

    def value(self, mid, ctx, moves):
        """The estimated worth of a move this turn (appeal points for the player, plus a share of what it takes from
        the others), and short French reasons."""
        eff, cat = self.move_data(mid)[:2]
        appeal, jam = self.effects()[eff][1:] if eff < len(self.effects()) else (0, 0)
        me = ctx["st"][ctx["p"]]
        nxt = ctx["next"]
        left = 4 - ctx["turn"]   # (turns after this one)
        why = []
        lead = me["total"]

        def weight(i):   # (what a rival close to or ahead of the player gets or loses counts more)
            return 0.5 if ctx["st"][i]["total"] >= lead - 20 else 0.25
        v = self.base_value(eff, cat, appeal, ctx, why)
        # repeating last turn's move bores the judge (-2 hearts, more each time) and excites nobody
        repeat = mid == me["prev"] and eff != E_REPEATABLE
        if repeat:
            v -= 10 * (me["repeats"] + 2)
            why.append("répétée")
        ex = EXCITE[ctx["cat"]][cat]
        if eff == E_EXCITE_ANY:
            ex = max(ex, 1)
        if ex > 0 and not repeat:
            bonus, short = self.excitement(ctx)
            v += bonus
            if nxt:   # (the meter left at 4: the next one may get the ovation)
                v -= short * 50 * 0.5 * weight(nxt[0])
            why.append("public +1" + (" (ovation)" if bonus == 60 else " (ovation possible)" if bonus > 10 else ""))
        elif ex < 0:   # (no appeal lost, but the meter goes down: the player's own ovation gets further)
            v -= 5
            why.append("public -1")
        if me["prev"] and self.combo(me["prev"], mid) and me["attention"]:
            v += appeal
            why.append("combo")
        if left:   # (what the next turns can still make after this move: combos it opens, a move it uses up)
            fut, first = self.plan(mid, eff, left, tuple(moves), ctx["cat"], {})
            v += FUTURE * fut
            if first and self.combo(mid, first):
                why.append("prépare un combo")
        # the startles to come from the ones after (from their own moves), doubled for an easily startled user, spared
        # (in part) by a protecting move
        inc = self.incoming(ctx, cat)
        if inc:
            spared = PROTECT.get(eff, 0.0)
            if eff == 4:   # (once: the first one)
                spared = 1.0 if len(nxt) == 1 else 0.7
            v -= inc * (2 if eff == E_EASILY_STARTLED else 1) * (1 - spared)
            if spared and inc >= 10:
                why.append("se protège")
        if eff == E_IMPROVE_CONDITION and me["condition"] < 30:
            v += 10 * left
        if eff in (40, 41, 42, 43) and left:
            v += 5
        if eff == E_DONT_EXCITE:
            v += 4 * len(nxt)
        # what it takes from the others: their appeal this turn (startle) or later (condition, nervousness)
        targets = self.move_targets(eff, cat, jam, ctx, left)
        taken = sum(0.8 * j * weight(i) for i, j in targets)
        if taken:
            v += taken
            why.append(f"gêne {len(targets)}")
        return v, why

    def base_value(self, eff, cat, appeal, ctx, why):
        """value's start: the move's appeal as its effect changes it from the order, the turn, the crowd (a reason
        added to why)."""
        me, pos, prev = ctx["st"][ctx["p"]], ctx["pos"], ctx["prev"]
        v = float(appeal)
        if eff == 29 and pos == 0:
            why.append("passe en premier")
            return v + 2 * appeal
        if eff == 30 and pos == ctx["last_pos"]:
            why.append("passe en dernier")
            return v + 2 * appeal
        if eff == 33:
            return [10, 20, 40, 60][min(pos, 3)]
        if eff == 34:
            return 31
        if eff == 31:
            return v + 20 * len(prev)
        if eff == 32 and prev:
            return v + 20
        if eff in (35, 36) and prev:   # (the one before: the share of its moves of this category)
            same = self.cat_share(prev[-1], cat)
            return v + 2 * appeal * (same if eff == 35 else 1 - same)
        if eff == E_GOOD_CONDITION:
            return v + 2 * max(me["condition"], 0)
        if eff == 46:
            return [10, 20, 30, 50, 60][min(ctx["applause"], 4)]
        return v

    def move_targets(self, eff, cat, jam, ctx, left):
        """value: whom the move hurts and how much (points): their appeal this turn (startle) or later (condition,
        nervousness), [(contestant, points)]."""
        prev, nxt = ctx["prev"], ctx["next"]
        if eff in (8, 10, 12, 14) and prev:
            return [(prev[-1], 40 if eff == 14 else jam)]
        if eff in (9, 11, 13, E_SKIP_TURN):
            return [(i, jam) for i in prev]
        if eff == 15:
            return [(i, 20) for i in prev]
        if eff == 17:
            return [(i, 40 if ctx["st"][i]["attention"] else jam) for i in prev]
        if eff == 19:   # (40 on an appeal of the same category, else 10)
            return [(i, jam + 30 * self.cat_share(i, cat)) for i in prev]
        if 20 <= eff <= 24:
            return [(i, jam + 30 * self.cat_share(i, eff - 20)) for i in prev]
        if eff == 28:
            return [(i, 40 if ctx["st"][i]["condition"] > 0 else jam) for i in prev]
        if eff == 45:
            return [(i, 15) for i in prev]
        if eff == 16:
            return [(i, 10) for i in prev if ctx["st"][i]["attention"]]
        if eff == 27:
            return [(i, 5 * left) for i in prev if ctx["st"][i]["condition"] > 0]
        if eff in (25, 26):
            after = nxt[:1] if eff == 25 else nxt
            return [(i, 25 * (0.35 if eff == 25 else 0.25)) for i in after]
        return []

    def later(self, prev, mid, cat):
        """A move's rough worth on a later turn, whose order and crowd are not known yet: its appeal (the ones that
        depend on the order at their average), the crowd's +1, the combo with the move before, no repeat."""
        eff, mcat = self.move_data(mid)[:2]
        appeal = self.effects()[eff][1]
        v = {33: 30, 34: 31, 46: 30, 31: appeal + 25, 32: appeal + 10, 29: 1.5 * appeal, 30: 1.5 * appeal,
             35: 1.8 * appeal, 36: 1.8 * appeal}.get(eff, appeal)
        if mid == prev and eff != E_REPEATABLE:
            return v - 20
        if EXCITE[cat][mcat] > 0 or eff == E_EXCITE_ANY:
            v += 15   # (+1, now and then the ovation)
        if self.combo(prev, mid):
            v += appeal
        return v

    def plan(self, prev, prev_eff, left, moves, cat, memo):
        """(the best total of `later` over the `left` turns after a move, the first move of that plan): the
        explosion ends the player's appeals, the jamming move skips the next turn."""
        if left <= 0 or prev_eff == E_NO_MORE_MOVES:
            return 0.0, None
        if prev_eff == E_SKIP_TURN:
            return self.plan(0, 0, left - 1, moves, cat, memo)[0], None
        key = (prev, left)
        if key not in memo:
            best = (0.0, None)
            for m in moves:
                v = self.later(prev, m, cat) + self.plan(m, self.move_data(m)[0], left - 1, moves, cat, memo)[0]
                if best[1] is None or v > best[0]:
                    best = (v, m)
            memo[key] = best
        return memo[key]

    def choose(self, ctx):
        """(index in the move list, move id, value, reasons) of the best move."""
        moves = self.mon(ctx["p"])["moves"]
        best = None
        for k, mid in enumerate(moves):
            v, why = self.value(mid, ctx, moves)
            if best is None or v > best[2]:
                best = (k, mid, v, why)
        return best

    # playing -----------------------------------------------------------------------------------
    def tap(self, button, after=4):
        self.g.press(button, hold=4, after=after)

    def pick(self, k):
        """Cursor to the k-th move (playerMoveChoice re-read after each step), then A. False when it does not get
        there."""
        g = self.g
        g.tick(6)   # (the list may ignore the first frames)
        if not menus.drive(lambda: self.b.u8(self.contest_base()), lambda key: self.tap(key, after=6), k, menu=MOVES,
                           tries=10):
            return False
        self.tap("a")
        return True

    def ribbons(self):
        """The contest Pokémon's ribbon ranks per category (0 none .. 4 MASTER), from its party data."""
        r = self.r
        slot = self.b.u8(self.sym("gContestMonPartyIndex"))
        raw = self.r.mem(r.s("gPlayerParty") + 100 * min(slot, 5), 100)
        pers, otid = int.from_bytes(raw[0:4], "little"), int.from_bytes(raw[4:8], "little")
        key = pers ^ otid
        sec = b"".join((int.from_bytes(raw[32 + 4 * i:36 + 4 * i], "little") ^ key).to_bytes(4, "little")
                       for i in range(12))
        m = 12 * ram3.ORDERS[pers % 24].index("M")
        rib = int.from_bytes(sec[m + 8:m + 12], "little")
        return [(rib >> (3 * c)) & 7 for c in range(5)]

    def appeals(self, said):
        """The contest screen up to its end: each turn the move chosen, A on the waiting texts. Turn lines added to
        said; False when it stops on its own (a stall)."""
        g = self.g
        main = self.code(FAMILY[self.fam]["main"])
        turn = None   # (the turn being played: its move, reasons, the statuses as its appeals come)
        a_tasks = {self.code(t) for t in A_TASKS} - {-1}
        for f in range(60000):   # (one turn: 4000 to 5500 frames)
            if self.r.callback2() != main:
                if turn:
                    said.append(self.turn_line(turn, None))
                return True
            ts = self.tasks()
            if self.code(TASKS["select"]) in ts:
                k = self.appeal_number()
                if turn and turn["turn"] != k:   # (the totals now include the last turn)
                    said.append(self.turn_line(turn, [self.status(i)["total"] for i in range(4)]))
                ctx = self.context()
                pick, mid, v, why = self.choose(ctx)
                if not self.pick(pick):
                    said.append(f"tour {k + 1} : le curseur ne va pas sur {self.move_name(mid)} (regarde l'image)")
                    return False
                turn = {"turn": k, "move": mid, "why": why, "ctx": ctx, "st": ctx["st"], "lost": False}
                self.wait_list_closed()
                continue
            if f % 12 == 0 and ts & a_tasks:   # (never in the move list: an A there picks a move)
                self.tap("a", after=2)
                continue
            if turn and f % 8 == 0:
                self.follow_turn(turn)
            g.tick(1)
        said.append("le concours dure plus que prévu : arrêté (regarde l'image)")
        return False

    def wait_list_closed(self):
        """appeals: up to 60 frames for the move list to close once a move is picked."""
        for _ in range(60):
            if self.code(TASKS["select"]) not in self.tasks():
                return
            self.g.tick(1)

    def follow_turn(self, turn):
        """appeals: the player's turn as its appeals come (the statuses: the last read is the turn's result), or lost."""
        me = self.status(turn["ctx"]["p"])
        if me["move"] == turn["move"]:   # (its appeals as they come; the last read is the turn's result)
            turn["st"] = [self.status(i) for i in range(4)]
        elif not me["move"] and me["skipped"]:   # (too nervous: the move dropped, the turn lost)
            turn["lost"] = True

    def turn_line(self, turn, totals):
        st, p = turn["st"], turn["ctx"]["p"]
        totals = totals or [s["total"] for s in st]
        rank = sorted(range(4), key=lambda i: -totals[i]).index(p) + 1
        extra = f" ({', '.join(turn['why'])})" if turn["why"] else ""
        got = "trop nerveux : tour perdu" if turn["lost"] else hearts(st[p]["appeal"])
        return (f"tour {turn['turn'] + 1} : {self.move_name(turn['move'])}{extra} → {got}, total "
                f"{hearts(totals[p], False)} ({rank}{'er' if rank == 1 else 'e'} sur 4)")

    def stage_text(self, until_contest):
        """The stage's script (the MC, the voting, after the contest the winner and the ribbon): A through its texts
        (the engine's own text reading). Stops when the contest screen or the results come, or the script ends.
        Returns why it stopped: "contest", "results", "menu", "end", "lost"."""
        g = self.g
        for _ in range(40):
            w = self.where()
            if w in ("select", "contest"):
                return "contest"
            if w == "results":
                return "results"
            on_field = self.r.callback2() == self.r.s("CB2_OVERWORLD") & ~1
            if not on_field:   # (a fade, a warp, the painting: A once in a while)
                self.fade_wait(until_contest)
                continue
            if not self.script_starts():
                return "end"
            res = g.advance_text(20)
            if res.startswith("menu/choice") and self.r.callback2() == self.r.s("CB2_OVERWORLD") & ~1:
                return "menu"   # (not the results screen the script opened: the reader sees a stale menu there)
            if not g.waiting_text():
                g.tick(30)   # (someone walks, the screen fades: wait for the next part)
        return "lost"

    def script_starts(self):
        """stage_text on the field: up to 150 frames for the stage's script (or a text) to run (just warped onto the
        stage: its script starts a moment later). False when none does."""
        g = self.g
        for _ in range(15):
            if g.script_running() or g.waiting_text():
                return True
            g.tick(10)
        return False

    def fade_wait(self, until_contest):
        """stage_text off the field (a fade, a warp, the painting): up to 240 frames until the contest screen, the
        results or the field, A once in a while (not before the contest)."""
        g = self.g
        for f in range(240):
            if self.where() in ("select", "contest", "results"):
                return
            if self.r.callback2() == self.r.s("CB2_OVERWORLD") & ~1:
                return
            if f % 60 == 59 and not until_contest:
                self.tap("a")
            g.tick(1)

    def results(self):
        """The results screen (preliminary, appeals, winner): A once in a while until it closes. False if it stays."""
        g, cb = self.g, self.code(FAMILY[self.fam]["results"], "results")
        for f in range(6000):
            if self.r.callback2() != cb:
                return True
            if f % 30 == 29:
                self.tap("a", after=2)
            g.tick(1)
        return False

    def standings(self):
        """The final ranking (read once the appeals are over): lines, the player's place (1..4)."""
        fin = list(self.r.mem(self.sym("gContestFinalStandings"), 4))
        r1 = self.r.mem(self.sym("gContestMonRound1Points"), 8)
        r2 = self.r.mem(self.sym("gContestMonRound2Points"), 8)
        tot = self.r.mem(self.sym("gContestMonTotalPoints"), 8)
        pts = lambda raw, i: _s16(int.from_bytes(raw[2 * i:2 * i + 2], "little"))   # noqa: E731
        p = self.player()
        rows = []
        for i in sorted(range(4), key=lambda i: fin[i]):
            m = self.mon(i)
            who = "toi" if i == p else m["trainer"]
            rows.append(f"{fin[i] + 1}. {m['nick']} ({who}) {pts(tot, i)} pts "
                        f"[préliminaire {pts(r1, i)} + démonstrations {pts(r2, i)}]")
        return rows, fin[p] + 1

    def run(self):
        if self.fam not in FAMILY:
            return "concours: pas de CONCOURS POKéMON dans ce jeu (Rubis, Saphir, Émeraude seulement)"
        if not self.r.ready():
            return "concours: aucune partie chargée"
        if not self.tables_ok():
            return "concours: tables des concours introuvables dans cette ROM (version non prévue)"
        where = self.where()
        if not where:
            return "concours: pas dans un concours. " + ENTER
        g = self.g
        if g.pace:
            g.pace = max(g.pace, MIN_PACE)
        said = []
        before = self.ribbons()
        cat, rank = self.category(), self.rank()
        ranking = None
        for _ in range(8):
            ranking, stop = self.run_step(self.where(), said, ranking)
            if stop:
                break
        head = f"concours {CATS[cat]} rang {RANKS[rank]}"
        if ranking is None:
            tail = said or ["le concours n'a pas commencé (regarde l'image)"]
            return f"{head} : " + " ; ".join(tail)
        rows, place = ranking
        after = self.ribbons()
        won = [c for c in range(5) if after[c] > before[c]]
        out = [head] + said + [f"résultat : {place}{'er' if place == 1 else 'e'} sur 4 — " + " ; ".join(rows)]
        if won:
            out.append("RUBAN gagné : " + ", ".join(f"{CATS[c]} {RIBBON_RANKS[after[c]]}" for c in won))
        elif place == 1:
            out.append("1er, mais pas de nouveau ruban (déjà ce ruban ?)")
        where = self.where()
        out.append("retour au hall" if not where else "le concours n'est pas fini à l'écran (regarde l'image)")
        return " ; ".join(out)

    def run_step(self, where, said, ranking):
        """run: one part of the contest from where the game is (the appeals, the results screen, the stage's script,
        the lobby): (the ranking once read, True to stop there). Lines added to said."""
        g = self.g
        if where in ("select", "contest"):
            ok = self.appeals(said)
            return self.standings(), not ok
        if where == "results":
            ranking = ranking or self.standings()   # (the command started on the results screen)
            if not self.results():
                said.append("l'écran des résultats ne se ferme pas (regarde l'image)")
                return ranking, True
            return ranking, False
        if where == "stage" or (ranking and self.r.callback2() != self.r.s("CB2_OVERWORLD") & ~1):
            why = self.stage_text(until_contest=ranking is None)
            if why == "menu":
                said.append("une question est affichée (regarde l'image ; ./g text / press)")
                return ranking, True
            return ranking, why in ("end", "lost")
        if ranking:   # (back in the lobby: the script may still talk)
            if (g.script_running() or g.waiting_text()) and g.advance_text(20).startswith("menu/choice"):
                said.append("une question est affichée (regarde l'image)")
        return ranking, True

    # the read-only view ------------------------------------------------------------------------
    def view(self):
        if self.fam not in FAMILY:
            return "concours: pas de CONCOURS POKéMON dans ce jeu (Rubis, Saphir, Émeraude seulement)"
        where = self.where() if self.r.ready() else ""
        if where not in ("select", "contest"):
            if where in ("stage", "results"):
                return ("concours etat: les démonstrations n'ont pas lieu en ce moment (scène ou résultats) : "
                        "./g concours joue la suite")
            return "concours etat: pas dans un concours. " + ENTER
        if not self.tables_ok():
            return "concours etat: tables des concours introuvables dans cette ROM"
        ctx = self.context()
        p, order, st = ctx["p"], ctx["order"], ctx["st"]
        meter = "♥" * ctx["applause"] + "○" * (5 - ctx["applause"])
        lines = [f"concours {CATS[ctx['cat']]} rang {RANKS[self.rank()]} — tour {min(ctx['turn'], 4) + 1}/5, "
                 f"public {meter} ({ctx['applause']}/5 : à 5, ovation +6 cœurs)"]
        for i in sorted(range(4), key=lambda i: order[i]):
            m, s = self.mon(i), st[i]
            tags = []
            if s["prev"]:
                tags.append(f"démo d'avant : {self.move_name(s['prev'])}")
            if s["attention"]:
                tags.append("attention du jury (combo possible)")
            if s["condition"]:
                tags.append(f"forme +{s['condition'] // 10}")
            if s["nervous"]:
                tags.append("nerveux")
            if s["no_more"] or s["skipped"]:
                tags.append("ne joue pas ce tour")
            who = "toi" if i == p else f"de {m['trainer']}"
            lines.append(f"  {order[i] + 1}. {m['nick']} {who} : total {hearts(s['total'], False)}"
                         + (f" ; {' ; '.join(tags)}" if tags else ""))
        moves = self.mon(p)["moves"]
        lines.append("tes capacités (catégorie et public, cœurs de démo / d'effroi, effet, combo ; score : ce que le moteur "
                     "en attend, ce tour et les suivants) :")
        best = self.choose(ctx)
        for k, mid in enumerate(moves):
            eff, cat = self.move_data(mid)[:2]
            appeal, jam = self.effects()[eff][1:]
            ex = EXCITE[ctx["cat"]][cat]
            crowd = {1: "public +1", 0: "public =", -1: "public -1"}[ex]
            parts = [f"{CATS[cat]} ({crowd})", f"{appeal // 10} cœur{'s' if appeal >= 20 else ''}"
                     + (f", effroi {jam // 10}" if jam else ""), EFFECTS[eff] if eff < len(EFFECTS) else f"effet {eff}"]
            after = [self.move_name(m) for m in moves if m != mid and self.combo(m, mid)]
            then = [self.move_name(m) for m in moves if m != mid and self.combo(mid, m)]
            if after:
                parts.append("combo après " + ", ".join(after))
            if then:
                parts.append("lance un combo pour " + ", ".join(then))
            if mid == st[p]["prev"] and eff != E_REPEATABLE:
                parts.append("RÉPÉTÉE (faite au tour d'avant : le jury s'ennuie)")
            v, why = self.value(mid, ctx, moves)
            lines.append(f"  {k + 1}. {self.move_name(mid)} — " + " ; ".join(parts) + f" [score {v:.0f}]")
        lines.append(f"choix du moteur : {self.move_name(best[1])} (./g concours joue tout le concours)")
        return "\n".join(lines)


def command(g, cmd):
    """The `concours` op (server.Game.handle): play the contest, or `etat` its state."""
    if g.gen != 3 or g.blind or g.ops:
        return "concours: les CONCOURS POKéMON (Hoenn) n'existent qu'en Rubis, Saphir et Émeraude"
    arg = str(cmd.get("arg") or "").strip().lower()
    c = Contest(g)
    if arg in ("etat", "état", "state"):
        return c.view()
    if arg:
        return "concours: ./g concours (joue le concours) ou ./g concours etat (le lire)"
    return c.run()
