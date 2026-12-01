"""The Game's ./g fly (Gen 3): the Fly map read in RAM, the menus to open it, the cursor taken to a place. A mixin
of server.Game (moved out of server.py as it was)."""
import re

import menus
from opreg import GAME

LIST = menus.Menu()   # the START menu, the party, a Pokémon's submenu: up / down (their wrap not used)


class FlyMixin:
    # Gen 3 (GBA): menus and text come from RAM (ram3), not from a tile buffer ----------------
    def fly_map3(self):
        """The Fly map when it is open and its cursor read (ram3's hoenn_map / frlg_map), else None."""
        r = self.r
        m = r.frlg_map() if r.lay.get("badge1") == 0x820 else r.hoenn_map()
        return m if m and m["fly"] and not m.get("moving") and not r.screen_black() else None

    def menu_wait3(self, test, frames=120):
        """Ticks until the reader's `menu:` line passes `test` (returned), else "" after `frames`."""
        for _ in range(frames // 3):
            m = self.r.menu() or ""
            if test(m):
                return m
            self.tick(3)
        m = self.r.menu() or ""
        return m if test(m) else ""

    def cursor_on3(self, prefix, want):
        """Moves a list's cursor (the reader's `prefix (... cursor i/n = ...`) to row `want` (1-based) with up / down,
        checking every press; the menu line at the end ("" when lost)."""
        seen = {"m": ""}

        def look():
            m = seen["m"] = self.r.menu() or ""
            at = re.search(r"cursor (\d+)/(\d+)", m) if m.startswith(prefix) else None
            return int(at.group(1)) if at else None
        there = menus.drive(look, lambda k: self.press(k, hold=4, after=8), want, menu=LIST, tries=12)
        return seen["m"] if there else ""

    @GAME.op("fly", args=lambda c: (str(c.get("place") or ""),),
             only=lambda g: g.gen == 3 and not g.blind and not g.ops,
             refusal="fly: seulement en 3e génération (GBA) ; ici, Vol par le menu POKéMON avec press")
    def fly3(self, place):
        """`fly <place>` (Gen 3): flies to a place of the Fly map. From the field (or its START menu / the party screen):
        START, POKéMON, the first Pokémon that knows Fly, its FLY, then on the map the reader's presses (map_keys) take
        the cursor to the place's nearest cell, A, and the landing is awaited; from the Fly map already open: the cursor
        and A only. Nothing is pressed for a place unknown, ambiguous or not visited yet (the answer lists them) nor
        without a Pokémon that knows Fly; the game's own refusals (the badge, indoors / caves) are quoted from its message,
        then its menus are closed again."""
        r = self.r
        if r.in_battle():
            return "fly: pas en combat"
        if not r.ready():
            return "fly: pas de partie chargée"
        fly = r.local(r.moves[r.FLY_MOVE])
        found, places = r.fly_match(place) if place.strip() else ([], r.fly_places())
        if not places:
            return "fly: carte de Vol pas lue dans ce jeu : passe par le menu POKéMON avec press et regarde l'image"

        def names(ps):
            return ", ".join(p[1] for p in ps) or "aucune"
        todo = [p for p in places if not p[2]]
        listing = (f"destinations (déjà visitées) : {names([p for p in places if p[2]])}"
                   + (f" ; pas encore visitées (vol impossible) : {names(todo)}" if todo else ""))
        if not place.strip():
            return f"fly: {listing} ; ./g fly <lieu> (un bout du nom suffit)"
        if not found:
            elsewhere = r.fly_elsewhere(place)
            if elsewhere:   # (FRLG: Kanto and the Sevii maps; the Fly map shows the player's own only)
                return (f"fly: {elsewhere} n'est pas sur la carte de Vol d'ici (on ne vole que vers les lieux de la "
                        f"carte où tu es : {r.fly_region_name()}) ; {listing}")
            return f"fly: aucune destination de la carte de Vol ne s'appelle « {place} » ; {listing}"
        if len(found) > 1:
            return f"fly: « {place} » désigne plusieurs lieux : {names(found)} ; précise (un bout du nom suffit)"
        sec, name, visited, cells = found[0]
        if not visited:
            return f"fly: {name} pas encore visité : le jeu n'y vole pas ; {listing}"
        start = r.position()
        if not self.fly_map3():
            why = self.fly_open3(fly)
            if why:
                return why
        return self.fly_to3(sec, name, cells, start)

    def fly_open3(self, fly):
        """From the field: START, POKéMON, the Pokémon with Fly, FLY, until the Fly map is read; "" then, else why not
        (the game's refusal quoted, its menus closed again)."""
        r = self.r
        frlg = r.lay.get("badge1") == 0x820
        who = next((m for m in r.party() if any(mv["name"] == fly for mv in m["moves"])), None)
        if not who:
            return f"fly: aucun Pokémon de l'équipe ne connaît {fly} (la CS02 l'apprend)"
        field = r.s("CB2_OVERWORLD") & ~1
        menu = r.menu() or ""
        last, still = None, 0
        for _ in range(100) if not menu else ():   # (a step or a door just taken ends first: 64 frames without a move)
            here = (r.position(), r.screen_black() or r.stepping())
            still = still + 4 if here == last and not here[1] else 0
            if still >= 64:
                break
            last = here
            self.tick(4)
        if not menu and (r.callback2() != field or self.script_running() or self.waiting_text()):
            return "fly: un texte, une scène ou un autre écran est en cours : finis-le d'abord (./g text, ./g state)"
        if menu and not menu.startswith(("start_menu (", "party (cursor", "party_action (")):
            return f"fly: ferme d'abord ce menu ({menu.split(' (')[0]}) : press \"b\""
        # the game's own rules (party menu: the Fly badge, Overworld_MapTypeAllowsTeleportAndFly: town, city, route,
        # ocean route): Emerald / FRLG say so with texts found in the ROM, nothing is pressed; Ruby / Sapphire's texts
        # are quoted from the game itself (below)
        badge = 2 if frlg else 5
        said = r.fly_refusals()
        why, text = (("il te manque le badge n°%d (%s) pour voler hors combat" % (badge + 1, r.lay["badges"][badge]),
                      said.get("badge")) if not r.event_flag(r.lay["badge1"] + badge) else
                     ("on ne vole que dehors (ville, route, mer) : pas dans un bâtiment, une grotte ni sous l'eau ; "
                      "sors d'abord", said.get("here")) if r.bus.u8(r.s("gMapHeader") + 0x17) not in (1, 2, 3, 6) else
                     ("", ""))
        if why and text:
            return f"fly: impossible : {why} (le jeu dit « {text} ») ; rien n'a été pressé"

        def confirm(now, then, frames):
            """A on `now`'s menu until `then`'s shows up (a screen fading in ignores the first presses)."""
            for _ in range(3):
                self.press("a", hold=4, after=10)
                m = self.menu_wait3(lambda m: m.startswith(then), frames)
                if m or not (r.menu() or "").startswith(now):
                    return m
            return ""
        for _ in range(3) if not menu else ():   # (just after a landing / a warp, START waits a few frames)
            self.press("start", hold=4, after=10)
            menu = self.menu_wait3(lambda m: m.startswith("start_menu ("), 60)
            if menu or r.menu():
                break
        if not menu:
            return "fly: le menu START ne s'ouvre pas ici : regarde l'image"
        if menu.startswith("start_menu ("):
            labels = menu.split(" ; ", 1)[1].rstrip(")").split(" / ") if " ; " in menu else []
            k = next((i for i, t in enumerate(labels) if r.place_key(t) == "pokemon"), None)
            if k is None or not self.cursor_on3("start_menu (", k + 1):
                return "fly: POKéMON pas trouvé dans le menu START : regarde l'image"
            menu = confirm("start_menu (", "party (cursor", 150)
            self.tick(20)   # (the party screen slides in)
        if menu.startswith("party (cursor"):
            if not self.cursor_on3("party (cursor", who["slot"] + 1):
                return "fly: le curseur de l'équipe ne se place pas : regarde l'image"
            menu = confirm("party (cursor", "party_action (", 60)
        if not menu.startswith(f"party_action ({who['nick']} :"):
            return f"fly: le sous-menu de {who['nick']} ne s'ouvre pas : regarde l'image"
        labels = menu.split(" ; ", 1)[1].rstrip(")").split(" / ") if " ; " in menu else []
        k = next((i for i, t in enumerate(labels) if r.place_key(t) == r.place_key(fly)), None)
        if k is None or not self.cursor_on3("party_action (", k + 1):
            return f"fly: {fly} pas trouvé dans le sous-menu de {who['nick']} : regarde l'image"
        before = {t for _, _, t in r.texts()}   # (Ruby / Sapphire: the popup's labels stay a window's text)
        self.press("a", hold=4, after=6)
        said, wait = "", 0
        for _ in range(100):   # (the party fades out, then the map fades in; a refusal is a message over the party)
            if self.fly_map3():
                self.tick(30)   # (the map fades in)
                return ""
            if not said and r.callback2() != field:
                said = " ".join(t for _, _, t in r.texts() if t not in before)
            wait += bool(said)
            if wait > 15:   # (a new message for 60 frames and still no map: the game refused)
                break
            self.tick(4)
        if not said and not why:
            return "fly: la carte de Vol ne s'ouvre pas : regarde l'image"
        self.wait_printing()
        for _ in range(8):   # (the message, the party screen, the START menu: B until the field)
            self.press("b", hold=4, after=30)
            if r.callback2() == field and not r.menu() and not r.screen_black():
                break
        said = " ".join(said.split())
        return (f"fly: impossible : {why or 'refusé par le jeu'}" + (f" (le jeu dit « {said} »)" if said else "")
                + " ; menus refermés")

    def fly_to3(self, sec, name, cells, start):
        """On the Fly map: the cursor to the place's nearest cell (map_keys, checked after each try), A, the landing."""
        r = self.r

        def look():
            m = self.fly_map3()
            if not m:
                self.tick(20)
                return menus.WAIT
            return m["x"], m["y"]

        def way(at):   # (the presses toward the nearest cell, all at once: map_keys)
            tx, ty = min(cells, key=lambda c: (abs(c[0] - at[0]) + abs(c[1] - at[1]), c))
            return r.map_keys(tx - at[0], ty - at[1])

        def go(keys):
            self.run_seq(keys)
            self.tick(12)
        menus.drive(look, go, tries=4, step=way, done=lambda at: at in cells)
        m = self.fly_map3()
        if not m or (m["x"], m["y"]) not in cells:
            at = f" (il est en ({m['x']},{m['y']}))" if m else ""
            return f"fly: le curseur de la carte n'atteint pas {name}{at} : regarde l'image ; la carte reste ouverte"
        if m["mapsec"] != sec or m["type"] not in (2, 4):
            return (f"fly: sous le curseur ({m['x']},{m['y']}) : {m['name'] or '?'}, pas une destination : "
                    f"rien n'a été validé, la carte reste ouverte")
        for _ in range(3):   # (a map still fading in ignores A)
            self.press("a", hold=4, after=30)
            if not self.fly_map3():
                break
        field = r.s("CB2_OVERWORLD") & ~1
        phase, base = 0, set()   # (the map closes, the bird takes off from here on the field, the new map loads, the landing)
        for _ in range(1500):   # (the warp's own callback lasts a few frames only: read every 2)
            self.tick(2)
            cb = r.callback2()
            black = r.screen_black()
            if phase == 0 and cb == field and not black:   # (the field's own tasks before the take-off's)
                base = set(r.active_tasks())
            phase += (phase == 0 and cb == field and not black) or (phase == 1 and (cb != field or black))
            if (phase == 2 or r.position() != start) and cb == field and not black and r.ready():
                break
        else:
            return f"fly: A validé sur {name}, mais pas encore atterri : regarde l'image (./g state)"
        for _ in range(40):   # (the bird lands: its tasks end, the player gets back control; the name popup may stay)
            self.tick(5)
            if not {t for t in r.active_tasks() if "MAPNAMEPOPUP" not in t} - base:
                break
        here = r.position()
        moved = "" if here != start else " (là où tu étais déjà)"
        return f"fly: vol vers {name} : atterri à {r.map_name()} x={here[1]} y={here[2]}{moved}"
