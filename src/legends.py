"""The legendary Pokémon of each game, for the agent's notes, and the ones only an event opened (`./g event`).

An event of the time (a ticket handed out at a show, a Mystery Gift) is unlocked today with an Action Replay code:
the key item put in the bag and the flags the distribution set. `./g event <name>` writes the same thing in the
game's memory (the reader's `event_unlock`); the Pokémon itself is then met and caught in the game, as it was.

Here: what each game has (EVENTS by family, the texts of the notes). The memory side is the readers':
    reader.event_state(key)  -> True (unlocked: the item is in the bag / the flag is set), False, None (not read)
    reader.event_unlock(key) -> "" once written, else why not, in French (in a battle, the bag is full...)
"""
import unicodedata

import games

# key: the name typed after `./g event`; pokemon: who is caught; item: the key item (French, English);
# opens / done: what the unlock does and its answer once done, when it is not "the item goes into the bag";
# how: where to go once unlocked (French, the English name of each place in brackets); need: what the game asks first
EVENTS = {
    "crystal": [
        {"key": "gsball", "pokemon": "Celebi", "item": ("GS BALL", "GS BALL"),
         # (nothing goes into the bag: the unlock opens the game's own scene, which hands the ball)
         "opens": "ouvre l'événement de la GS BALL (elle n'arrive pas dans le sac : une hôtesse la donne)",
         "done": "l'événement de la GS BALL est ouvert (la Ball n'est pas encore dans le sac)",
         "need": "entré au Panthéon (Ligue battue)",
         "how": "entre dans le Centre Pokémon de Doublonville (Goldenrod), fais un pas vers le haut puis reviens sur "
                "le tapis de l'entrée : une hôtesse vient te donner la GS BALL. Parle à Fargas (Kurt) chez lui à "
                "Écorcia (Azalea) : il la garde. Le lendemain (jour suivant de l'horloge du jeu), reparle-lui : il "
                "sort en courant et te la rend devant sa maison. Pose-la dans l'autel du Bois aux Chênes (Ilex "
                "Forest), derrière l'arbre à couper (Coupe) : face à l'autel, A puis OUI, Celebi niveau 30 apparaît"},
    ],
    "rs": [
        {"key": "eon", "pokemon": "Latias / Latios", "item": ("PASSE EON", "EON TICKET"),
         "need": "Ligue battue ; un seul voyage : Latias / Latios vu une fois, le bateau n'y retourne plus",
         "how": "parle à l'hôtesse du guichet, en haut du port de Nénucrique (Lilycove) : le bateau part aussitôt "
                "pour l'Île du Sud (Southern Island). Entre au nord de l'île et monte vers le rocher du fond : Latias "
                "(Rubis) ou Latios (Saphir), niveau 50, attaque. Sauvegarde d'état avant : fui ou K.O., il ne "
                "revient pas"},
    ],
    "emerald": [
        {"key": "eon", "pokemon": "Latias / Latios", "item": ("PASSE EON", "EON TICKET"),
         "need": "Ligue battue",
         "how": "parle à l'hôtesse du guichet, en haut du port de Nénucrique (Lilycove), et choisis ILE DU SUD dans la "
                "liste (Southern Island) ; entre au nord de l'île et monte vers le rocher du fond : celui des deux qui "
                "n'erre pas dans Hoenn attaque (niveau 50)"},
        {"key": "aurora", "pokemon": "Deoxys", "item": ("TICKETAURORA", "AURORATICKET"),
         "need": "Ligue battue",
         "how": "hôtesse du port de Nénucrique (Lilycove), ILE AURORE dans la liste (Birth Island) ; sors du quai "
                "vers le nord et touche le triangle (face à lui, press \"a\") 11 fois : il change de place à chaque "
                "fois et doit être rejoint en peu de pas, sinon il revient au départ (sortir de l'île aussi). Cases, "
                "dans l'ordre (goto x y, puis la flèche vers lui et \"a\") : 14 12 right, 12 14 left, 15 9 up, 18 14 "
                "right, 13 11 left, 17 11 right, 16 14 left, 12 14 left, 18 14 right, 15 14 down, 15 11 up ; Deoxys "
                "niveau 30 apparaît"},
        {"key": "mystic", "pokemon": "Ho-Oh, Lugia", "item": ("TICKETMYSTIK", "MYSTICTICKET"),
         "need": "Ligue battue",
         "how": "hôtesse du port de Nénucrique (Lilycove), ROC NOMBRI dans la liste (Navel Rock) ; dans la grotte, à "
                "la fourche (Fork) : les échelles du haut (4 étages) mènent au sommet, où Ho-Oh se pose quand tu "
                "avances ; celles du bas (11 étages) mènent à Lugia, parle-lui (niveau 70 chacun)"},
        {"key": "oldmap", "pokemon": "Mew", "item": ("VIEILLECARTE", "OLD SEA MAP"),
         "need": "Ligue battue",
         "how": "hôtesse du port de Nénucrique (Lilycove) : la première fois, M. Marco (Mr. Briney) t'emmène "
                "aussitôt à l'Île Lointaine (Faraway Island), ensuite c'est ILE LOINTAINE dans la liste ; entre au "
                "nord dans la clairière : Mew (niveau 30), invisible dans l'herbe mais N sur la grille, s'écarte à "
                "chaque pas : va sur une case à côté de lui (goto), la flèche vers lui et \"a\", recommence jusqu'à "
                "ce qu'il soit coincé"},
    ],
    "frlg": [
        {"key": "mystic", "pokemon": "Ho-Oh, Lugia", "item": ("TICKETMYSTIK", "MYSTICTICKET"),
         "need": "PASSE PRISME (Rainbow Pass) reçu de Celio à l'Île 1 (One Island) contre le RUBIS",
         "how": "parle au marin du quai, au sud de Carmin sur Mer (Vermilion), et choisis ROC NOMBRI (Navel Rock) ; "
                "dans la grotte, à la fourche (Fork) : les échelles du haut (4 étages) mènent au sommet, où Ho-Oh se "
                "pose quand tu avances ; celles du bas (11 étages) mènent à Lugia, parle-lui (niveau 70 chacun)"},
        {"key": "aurora", "pokemon": "Deoxys", "item": ("TICKETAURORA", "AURORATICKET"),
         "need": "PASSE PRISME (Rainbow Pass) reçu de Celio à l'Île 1 (One Island) contre le RUBIS",
         "how": "marin du quai, au sud de Carmin sur Mer (Vermilion), ILE AURORE (Birth Island) ; sors du quai vers "
                "le nord et touche le triangle (face à lui, press \"a\") 11 fois : il change de place à chaque "
                "fois et doit être rejoint en peu de pas, sinon il revient au départ (sortir de l'île aussi). Cases, "
                "dans l'ordre (goto x y, puis la flèche vers lui et \"a\") : 14 12 right, 12 14 left, 15 9 up, 18 14 "
                "right, 13 11 left, 17 11 right, 16 14 left, 12 14 left, 18 14 right, 15 14 down, 15 11 up ; Deoxys "
                "niveau 30 apparaît"},
    ],
    "dppt": [
        {"key": "member", "pokemon": "Darkrai", "item": ("Carte Membre", "Member Card"),
         "need": "Ligue battue, Pokédex National, et le fils du marin de Joliberges (Canalave) réveillé avec la "
                 "Lun’Aile (Lunar Wing, reçue de Cresselia sur l'Île Pleine Lune / Fullmoon Island)",
         "how": "entre dans l'Auberge du Port de Joliberges (Canalave Harbor Inn), fermée jusque-là : une scène "
                "(./g text) te couche sur le lit et tu te réveilles sur l'Île Nouvellune (Newmoon Island) ; entre "
                "dans la forêt au nord-ouest de l'île, Darkrai (niveau 40, 50 dans Platine) attend au fond : "
                "parle-lui (A)"},
        {"key": "oak", "pokemon": "Shaymin", "item": ("Lettre Chen", "Oak’s Letter"),
         "need": "Ligue battue et Pokédex National",
         "how": "va au bout de la Route 224 (à l'est de la Ligue Pokémon), en haut : le Prof. Chen attend près de la "
                "plaque de pierre ; parle-lui, puis écris un nom au clavier (n'importe lequel : une lettre, puis "
                "START et A sur OK) et confirme OUI : les fleurs ouvrent le Passage Marin (Seabreak Path) au nord, "
                "jusqu'au Paradis Fleuri (Flower Paradise) ; Shaymin niveau 30 y attend au nord : parle-lui (A)"},
        {"key": "azure", "pokemon": "Arceus", "item": ("Flûte Azur", "Azure Flute"),
         "need": "Ligue battue et Pokédex National",
         "how": "monte aux Colonnes Lances (Spear Pillar), au sommet du Mont Couronné (Mt. Coronet) : un pas après "
                "l'entrée, le jeu propose de souffler dans la Flûte Azur (./g text jusqu'à la question, puis OUI) ; "
                "un escalier de lumière mène à la Salle Originelle (Hall of Origin) : monte vers le haut, Arceus "
                "(niveau 80) apparaît et le combat commence"},
    ],
    "hgss": [
        {"key": "enigma", "pokemon": "Latias / Latios", "item": ("Mystécristal", "Enigma Stone"),
         "need": "Kanto ouvert (après la Ligue), jusqu'à Argenta (Pewter)",
         "how": "entre au Musée d'Argenta (Pewter Museum) avec la pierre et va dans la salle du fond, à droite : "
                "Pierre Rochard (Steven) vient à toi, le scientifique en fait une Rosée Ame (Soul Dew, dans tes "
                "Objets) ; ressors du musée : Latios (Cœur d'Or) ou Latias (Âme d'Argent), niveau 40, attend devant, "
                "à gauche de la porte : parle-lui (A)"},
    ],
    "bw": [
        {"key": "liberty", "pokemon": "Victini", "item": ("Pass Liberté", "Liberty Pass"),
         "need": "être arrivé à Volucité (Castelia)",
         "how": "va au bout du Quai Liberté (Liberty Pier), le quai le plus à l'ouest de Volucité (Castelia), et parle "
                "au marin près du bateau : OUI, il t'emmène à l'Île Liberté (Liberty Garden). Bats les sbires de la "
                "Team Plasma devant et dans le phare, descends au sous-sol, bats le savant, puis parle à Victini "
                "(niveau 15). S'il s'enfuit ou est mis K.O., remonte l'escalier et redescends : il revient"},
    ],
}

# event Pokémon with no event in the game itself (handed out as a Pokémon, or met only by bringing one): out of reach
OUT = {
    "gs": "Celebi (aucun événement dans cette version)",
    "crystal": "Mew (absent de ce jeu : seulement par échange depuis la 1re génération)",
    "rs": "Jirachi, Mew, Celebi, Deoxys (distribués tels quels, aucun événement dans le jeu)",
    "emerald": "Jirachi, Celebi (distribués tels quels, aucun événement dans le jeu)",
    "frlg": "Mew, Celebi, Jirachi (distribués tels quels, aucun événement dans le jeu)",
    "dppt": "Manaphy, Phione (œuf venu de Pokémon Ranger), Mew, Celebi, Jirachi, Deoxys",
    "hgss": "Celebi, Mew, Jirachi, Deoxys, Arceus ; Dialga, Palkia et Giratina des Ruines Sinjoh et le Pichu Troizépi "
            "(il faut amener un Pokémon d'événement)",
    "bw": "Keldeo, Meloetta, Genesect (distribués tels quels) ; Zorua et Zoroark (il faut amener un Pokémon "
          "d'événement)",
    "b2w2": "Keldeo, Meloetta, Genesect, Victini (distribués tels quels)",
}

# the legendaries met in the game itself, by family (French; the English name where it differs much)
NORMAL = {
    "dp": "Dialga (Diamant) ou Palkia (Perle) aux Colonnes Lances pendant l'histoire ; Créhelf (Uxie, Lac Savoir), "
          "Créfadet (Azelf, Lac Courage) et Créfollet (Mesprit : va le voir au Lac Vérité, il s'enfuit et court "
          "ensuite dans Sinnoh) ; Giratina (Grotte Retour / Turnback Cave) ; Heatran (Mont Abrupt / Stark Mountain, "
          "après la quête avec Cornil / Buck) ; Cresselia (Île Pleine Lune, pour le fils du marin de Joliberges : "
          "elle s'enfuit et court dans Sinnoh). Regigigas (Temple de Frimapic) demande les trois Regi dans "
          "l'équipe, qui ne sont pas dans ce jeu : impossible",
    "pt": "Giratina (Monde Distorsion pendant l'histoire ; battu ou fui, il revient à la Grotte Retour) ; Dialga et "
          "Palkia (Colonnes Lances après la Ligue, une fois écoutée la doyenne de Célestia (Celestic Town), dans sa "
          "maison : Dialga avec l'Orbe Adamant, Palkia avec l'Orbe Perlé, dans le sac ou tenu) ; "
          "Créhelf (Uxie), Créfadet (Azelf) dans leur lac et Créfollet (Mesprit, errant) ; Heatran (Mont Abrupt) ; "
          "Cresselia (errante, après l'Île Pleine Lune) ; Artikodin, Électhor et Sulfura (errants, après avoir parlé "
          "au Prof. Chen à Vestigion / Eterna une fois le Pokédex National reçu). Regigigas (Temple de Frimapic) "
          "demande les trois Regi, donnés ici par un Regigigas d'événement : impossible",
    "hgss": "Ho-Oh et Lugia (celui de ta version pendant l'histoire, l'autre après Kanto avec l'aile donnée à "
            "Argenta / Pewter) ; Suicune (suivi dans Johto puis Kanto, capturé sur la Route 25) ; Raikou et Entei "
            "(errants dans Johto) ; Latias (Cœur d'Or) ou Latios (Âme d'Argent), errant dans Kanto après avoir parlé "
            "à Pierre Rochard (Steven) au Fan Club de Carmin sur Mer ; avec les 16 badges : Artikodin (Îles Écume), "
            "Électhor (devant la Centrale), Sulfura (Mont Argenté) et Mewtwo (Grotte Azurée) ; après Red : Kyogre "
            "(Cœur d'Or) ou Groudon (Âme d'Argent) à la Tour Enfouie (Embedded Tower) avec l'orbe de M. Pokémon. "
            "Rayquaza demande Kyogre et Groudon ensemble : impossible sans échange",
    "bw": "Reshiram (Blanche) ou Zekrom (Noire) au Palais de N (N's Castle) pendant l'histoire (à capturer pour "
          "continuer) ; Cobaltium (Cobalion, Grotte Parsemille (Mistralton Cave)), puis Viridium (Virizion, Forêt "
          "d'Empoigne (Pinwheel Forest)) et Terrakium (Terrakion, Route Victoire (Victory Road)) ; Boréas "
          "(Tornadus, Noire) ou Fulguris (Thundurus, Blanche), errant après l'orage de la Route 7 ; Kyurem (Grotte "
          "Cyclopéenne (Giant Chasm), après la Ligue) ; Pyrax (Volcarona, unique, au fond du Château Enfoui (Relic "
          "Castle)). Démétéros (Landorus, Autel Abondance (Abundant Shrine)) demande Boréas et Fulguris ensemble : "
          "impossible sans échange",
    "b2w2": "Cobaltium (Cobalion, Route 13), Viridium (Virizion, Route 11), Terrakium (Terrakion, Route 22) ; "
            "après la Ligue : Zekrom (Noire 2) ou Reshiram (Blanche 2) à la Tour Dragospire (Dragonspiral Tower) une "
            "fois N revu dans son palais, puis Kyurem (Grotte Cyclopéenne (Giant Chasm)) ; Latios (Noire 2) ou "
            "Latias (Blanche 2) aux Vestiges du Rêve (Dreamyard) ; Créhelf (Uxie, Maillard (Nacrene City)), "
            "Créfollet (Mesprit, sommet de la Tour des Cieux (Celestial Tower)), Créfadet (Azelf, Route 23), après "
            "la Caverne des Esprits (Cave of Being) ; Heatran (Mont Renenvers (Reversal Mountain), avec la Pierre "
            "Magma) ; Cresselia (Pont de l'Inconnu (Marvelous Bridge), avec la Lun'Aile du Manoir de l'Étrange "
            "(Strange House)) ; Regirock (Ruines Enfouies (Underground Ruins), par la Route Bardane (Clay Tunnel)), "
            "puis avec la clé de ta version (menu Déblocage / Unova Link) Registeel (Noire 2) ou Regice (Blanche "
            "2) ; Pyrax (Volcarona, Château Enfoui (Relic Castle)). L'autre Regi demande la clé de l'autre "
            "version, et Regigigas (Mont Foré (Twist Mountain)) les trois : impossibles",
}


def family(name):
    """The family of a game for these tables ('' = none): crystal, gs, rs, emerald, frlg, dp, pt, hgss, bw, b2w2."""
    g = games.GAMES.get(name) or {}
    head = str(g.get("header") or "")
    if g.get("hack") or head in ("C2SP", "B24P"):
        return ""
    if g.get("gen") == 2:
        return "crystal" if head.startswith("PM_CRYSTAL") else "gs"
    if g.get("gen") == 3:
        return g.get("game3") or ""
    if g.get("gen") == 4:
        return {"ADA": "dp", "APA": "dp", "CPU": "pt", "IPK": "hgss", "IPG": "hgss"}.get(head[:3], "")
    if g.get("gen") == 5:
        return {"IRB": "bw", "IRA": "bw", "IRE": "b2w2", "IRD": "b2w2"}.get(head[:3], "")
    return ""


def events(name):
    """The events `./g event` unlocks in this game."""
    fam = family(name)
    return EVENTS.get({"dp": "dppt", "pt": "dppt"}.get(fam, fam), [])


def item(name, e):
    """The event's key item as this game writes it."""
    return e["item"][1 if (games.GAMES.get(name) or {}).get("lang") == "E" else 0]


def fold(text):
    """Lower case, no accent, letters and digits only: how a name typed by the agent is compared."""
    text = unicodedata.normalize("NFD", str(text).lower())
    return "".join(c for c in text if c.isalnum() and not unicodedata.combining(c))


def find(name, text):
    """The event of this game the agent named: its key, a part of its Pokémon's or of its item's name."""
    want = fold(text)
    rows = events(name)
    for e in rows:
        if want == e["key"]:
            return e
    hits = [e for e in rows if want and any(want in fold(w) for w in (e["key"], e["pokemon"], *e["item"]))]
    return hits[0] if len(hits) == 1 else None


def out_of_reach(name):
    fam = family(name)
    return OUT.get({"dp": "dppt", "pt": "dppt"}.get(fam, fam), "")


def event_lines(name):
    """The agent's note about this game's event Pokémon, one line per event."""
    return [f"**{e['pokemon']}** : `./g event {e['key']}` "
            + (e.get("opens") or f"met l'objet {item(name, e)} dans le sac")
            + f". Il faut : {e['need']}. Ensuite : {e['how']}." for e in events(name)]


def unlocked(name, e):
    """What `./g event <name>` answers once the unlock is written."""
    return e.get("done") or f"{item(name, e)} est dans le sac"


def note(name):
    """The numbered objective "event legendaries" of the notes after the League ('' when the game has none)."""
    lines = event_lines(name)
    out = out_of_reach(name)
    if not lines:
        return ("**Pokémon d'événement** : hors de portée dans ce jeu, note-les « impossibles » : " + out + "."
                if out else "")
    return ("**Légendaires d'événement** (autrefois ouverts par un objet distribué, aujourd'hui par un code Action "
            "Replay : `./g event <nom>` écrit la même chose dans la partie ; `./g event` seul dit lesquels sont déjà "
            "débloqués). Capture-les tous, comme les autres légendaires : sauvegarde d'état devant chacun. "
            + " ".join(f"({i}) {t}" for i, t in enumerate(lines, 1))
            + (" Hors de portée, à noter « impossibles » : " + out + "." if out else ""))
