"""What the agents need, for the dashboard (ClaudePokemonEngine.exe --prepare / --games).

agent/<game>/: CLAUDE.md (the rules, generated from data/agent_template.md for that game), memoire.md
(the agent's memory between steps, kept) and `g`, the shell wrapper the agent runs (./g = --play).
`games_menu()` = what the dashboard's game menu shows about each game.
"""
import json

import games
import legends
import journal

ROOT = games.ROOT

# game command for the agent: ./g <op> [args] (see CLAUDE.md) — the built program in --play mode, or play.py
G_SCRIPT = ("""#!/bin/sh
here=$(cd "$(dirname "$0")/../.." && pwd)
exec "$here/engine/ClaudePokemonEngine.exe" --play "$@"
""" if games.FROZEN else """#!/bin/sh
here=$(cd "$(dirname "$0")/../.." && pwd)
exec "$here/.venv/Scripts/python.exe" "$here/src/play.py" "$@"
""")
# the ROMs of the Mystery Dungeon games (Explorers of Sky, Red Rescue Team): notes of their own
MYSTERY_DUNGEON = ("C2SP", "B24P")
NEW_MEMORY = """# Mémoire de partie

## Où j'en suis
- Nouvelle partie : rien n'est encore fait.

## Prochain objectif
1. Lancer une nouvelle partie (nom du joueur : CLAUDE), choisir un starter, puis suivre l'histoire.
"""


def agent_dir(name):
    """agent/<game>: CLAUDE.md regenerated from agent_template.md, memoire.md kept, ./g wrapper."""
    d = ROOT / "agent" / name
    d.mkdir(parents=True, exist_ok=True)
    g = games.GAMES[name]
    gen1 = g["gen"] in (1, 2, 3)  # games with a collision grid (Gen 1 tiles, Gen 2 / 3 map collisions: full_map)
    yes = "YES" if g.get("lang") == "E" else "OUI"   # (Gen 3 notes: the yes / no box's label in this game)
    over = nds_notes(g) if g["platform"] == "nds" or g.get("blind") else {}  # played from the picture: its own notes
    if g["gen"] >= 4 and legends.family(name):   # (a DS game of the main series: its legendaries by name)
        over["after_note"] = ds_after_note(name)
    (d / "CLAUDE.md").write_text((games.DATA / "agent_template.md").read_text(encoding="utf-8").format(**{**dict(
        title=g["title"], rom=games.rom_path(name).name, goal=g["goal"],
        grid_note=("`grid:` = 9 lignes × 10 colonnes de blocs autour de toi : `@` toi (toujours ligne 5 "
                   "colonne 5), `.` marchable, `#` bloqué, `N` PNJ/objet. La colonne c de la grille = x + (c-4), "
                   "la ligne r = y + (r-4) (0-indexé)." if gen1 else
                   "Pas de grille de collision dans ce jeu : repère-toi avec les coordonnées, les messages "
                   "`blocked` et l'image."),
        goto_note=("va à (x,y) en coordonnées carte par le plus court chemin sur **toute** la carte (évite murs, "
                   "PNJ et portes sauf si c'est la cible) ; s'arrête sur combat, changement de carte ou blocage"
                   + (" ; eau `~` : pour y entrer, va au bord, tourne-toi vers l'eau, `press \"a\"`, " + yes + " à Surf "
                      "(Surf et son badge ; pas d'un pont ni d'un rebord au-dessus de l'eau : goto vers l'eau dit de "
                      "quel bord partir) ; sur l'eau, goto marche sur l'eau et accoste (la 1re ligne de `state` "
                      "dit « sur l'eau » ou « à vélo ») ; cascade `|` : se descend en surfant vers le bas, se monte "
                      "par Cascade (au pied, tourné vers le haut, `press \"a\"`, " + yes + " ; `state` le dit au pied)"
                      " ; pour aller loin, Vol : `./g fly <lieu>` (un bout du nom, français ou anglais, accents et "
                      "majuscules ignorés ; `./g fly` seul liste les destinations) fait tout depuis le terrain (START, "
                      "POKéMON, le Pokémon qui connaît Vol, VOL, la carte, A) et dit où tu atterris ; refusé avec la "
                      "raison (pas de Pokémon avec Vol, badge, à l'intérieur, lieu pas encore visité)"
                      if g["gen"] == 3 else "")
                   if gen1 else
                   "marche vers (x,y), d'abord en x puis en y (pas de grille : contourne toi-même si `blocked`)"),
        map_note=("toute la carte actuelle avec coordonnées : `@` toi, `#` bloqué, `.` marchable, `N` PNJ/objet, "
                  "`D` porte/escalier/passage (liste avec leur destination), sorties par les bords"
                  + (" ; `\"` hautes herbes, `~` eau, `v ^ < >` rebord à sens unique (goto les saute)"
                     + (", `T` arbre (certains se coupent avec Coupe)" if g["gen"] == 1 else "")
                     + (", `|` cascade, `=` rail du Vélo Cross (seul ce vélo y passe : en Vélo Cross goto suit les "
                        "rails, sauts compris), `/` pente boueuse (se descend ; se monte seulement en Vélo Course, goto "
                        "le fait), `%` pente bosselée (seul le Vélo Cross y passe, en sautillant : goto le fait)"
                        if g["gen"] == 3 else ""))
                  if gen1 else "pas disponible dans ce jeu (utilise l'image)"),
        fight_note="en combat, au menu FIGHT : utilise l'attaque k (1-4) puis défile jusqu'au prochain choix",
        catch_note=("en combat sauvage : lance une Ball et refuse le surnom. Sans nom : celle que le bloc `BALLS` de "
                    "`state` marque `←` (meilleure chance, la moins chère à chance presque égale, jamais la Master "
                    "Ball) ; `./g catch hyper`, `./g catch filet`... (nom français ou anglais, un bout suffit) en "
                    "force une autre. La réponse dit la Ball lancée, son multiplicateur et sa chance, puis `capturé` "
                    "(`battle ended (caught)`) ou `raté : le combat continue`"
                    if g["gen"] == 3 else GB_BALLS.get(g["gen"], "pas disponible dans ce jeu")),
        switch_note={1: "SWITCH (2e choix), puis choisis la place (A)",
                     2: "SWITCH, puis choisis la place (A)",
                     3: "ORDRE, puis choisis la place (A)"}.get(g["gen"], "ORDRE, puis choisis la place (A)"),
        exp_note=exp_note(name, g),
        team_note=team_note(name, g),
        after_note=after_note(name, g),
        blocked_note="relis `./g map`, contourne (goto)" if gen1 else "regarde l'image, contourne",
        buttons_note=" ; boutons GBA en plus : `l`, `r`" if g["platform"] == "gba" else "",
        menu_note=("\nLigne `menu:` = menu qui attend une réponse (yes_no, multichoice, start_menu, "
                   "battle_action, battle_move…) avec la position du curseur (Boutique : shop = ACHETER / VENDRE / "
                   "QUITTER, shop_buy = articles et prix (aussi les décorations), shop_quantity = quantité et total, "
                   "shop_sell_quantity = quantité vendue et prix ; mail_read = les mots d'une lettre lue ; sac et "
                   "équipe : bag = poche, objets et curseur (Rouge Feu / Vert Feuille : aussi la Boîte CT et le Sac "
                   "à baies), bag_item = le sous-menu de l'objet (UTILISER / DONNER / JETER…, parfois en 2 colonnes "
                   "ou en lignes), bag_quantity = combien jeter ou déposer au PC, pc_items = les objets rangés dans le PC "
                   "(retirer / jeter) et le curseur, pc_quantity = combien en retirer ou jeter, pc_item_action = le "
                   "sous-menu d'un objet du PC, pokenav = les menus du PokéNav, pokenav_match_call = sa liste de "
                   "contacts (Match Phone) et le curseur, "
                   "party = l'équipe et le curseur (et pour quoi : donner "
                   "ou utiliser un objet), party_switch = où placer le Pokémon déplacé, party_action = le sous-menu "
                   "d'un Pokémon ; cartes : fly_map = la carte de Vol (`./g fly <lieu>` y vole aussi) : le lieu sous le curseur, et sous `screen:` "
                   "chaque destination déjà visitée avec le `press` exact qui y vole depuis le curseur (une flèche "
                   "normale y déplace le curseur de 2 cases, `hold:right:2` d'une seule), region_map = la carte de "
                   "la région (PokéNav, Carte, carte au mur) avec le lieu sous le curseur ; Pokédex : pokedex / "
                   "pokedex_list = la liste et le curseur (ses lignes sous `screen:`), pokedex_entry = la fiche "
                   "(catégorie, taille, poids, son texte sous `screen:`), pokedex_area / _cry / _size = ses autres "
                   "pages, pokedex_search = la recherche, pokedex_category = un habitat) ; `screen:` = textes en cours "
                   "(» = en train de s'afficher ou d'attendre A). Les menus affichés d'un coup ne sont lisibles "
                   "que sur l'image." if g["gen"] == 3 else "")), **over})
        + orders_note(d) + guide_note(name), encoding="utf-8")
    if not (d / "memoire.md").exists():
        (d / "memoire.md").write_text(NEW_MEMORY, encoding="utf-8")
    copy_guide(d, name)
    (d / "g").write_bytes(G_SCRIPT.encode())
    return d


def copy_guide(d, name):
    """agent_dir: the game's player's guide, when there is one, and its maps, copied into the agent's folder d."""
    guide = games.DATA / "guides" / f"{name}.md"  # a player's guide (romhacks: data/guides/<game>.md)
    if not guide.exists():
        return
    (d / "guide.md").write_bytes(guide.read_bytes())
    pics = games.DATA / "guides" / name  # its maps (data/guides/<game>/*.webp), named in the text
    if not pics.is_dir():
        return
    (d / "guide").mkdir(exist_ok=True)
    for p in pics.glob("*.webp"):
        to = d / "guide" / p.name
        if not to.exists() or to.stat().st_size != p.stat().st_size:
            to.write_bytes(p.read_bytes())


def nds_notes(g):
    """The template's notes for a Nintendo DS game: played from the picture, with buttons and the stylus."""
    no = "pas disponible dans ce jeu pour l'instant (carte et texte pas lus en mémoire)"
    ds = g["platform"] == "nds"
    english = g.get("lang") == "E"   # (the answers' labels as the game writes them: OUI / NON, YES / NO)
    yes_w, no_w = ("YES", "NO") if english else ("OUI", "NON")
    team = ("L'équipe (espèces, niveaux, PV, attaques) est lue en mémoire et listée par `./g state`. " if ds and not g.get("blind") else
            "L'équipe (espèces, niveaux, PV, PP), le sac, l'argent et, en combat, l'adversaire (espèce, niveau, PV) sont "
            "lus en mémoire et listés par `./g state` : inutile de regarder l'image pour eux. " if ds and g.get("gen") == 5 else "")
    screens = ("Elle montre les deux écrans l'un au-dessus de l'autre, agrandis ×2 (512×768) : écran du haut = moitié "
               "haute, écran tactile = moitié basse. Un point de la moitié basse aux coordonnées image (ix, iy) vaut "
               "pour le stylet x = ix / 2 et y = (iy − 384) / 2 (x de 0 à 255, y de 0 à 191)." if ds else
               "Elle est agrandie ×2 (480×320).")
    if ds and not g.get("blind") and g.get("header") not in MYSTERY_DUNGEON:
        screens += (" Sur la carte, quand tu es libre de tes mouvements (ni menu, ni combat, ni texte), elle ne montre "
                    "que l'écran du haut (512×384) : l'écran tactile n'y affiche que le "
                    + ("C-Gear" if g.get("gen") == 5 else "Pokétch / Pokégear") + " ; la ligne `image:` le dit alors : "
                    "« (écran du haut seul) »."
                    + ("" if g.get("gen") == 5 else " Pareil sur la carte de Vol / Carte (Diamant / Perle / Platine) : "
                       "le curseur s'y déplace avec les flèches, la loupe de l'écran tactile ne sert à rien."))
    stylus = ("**Stylet** (écran du bas, "
              "x 0-255, y 0-191) : `./g touch x y [images]` = un appui (6 images par défaut, 60 = 1 s) ; "
              "`./g drag x1 y1 x2 y2 [images]` = un glissé droit ; `./g stroke \"x,y x,y x,y\" [images "
              "par segment]` = un tracé libre sans lever le stylet (plus de points = courbe plus fine ; "
              "moins d'images = plus rapide) ; dans `press`, `touch:x,y:6` enchaîne des appuis avec des "
              "`waitN` entre eux pour tenir un rythme exact. " if ds else "")
    if g.get("header") in MYSTERY_DUNGEON:  # Mystery Dungeon (Sky, Red Rescue Team): a dungeon's floor is read (ram_pmd)
        buttons = (" ; boutons DS en plus : `x`, `y`, `l`, `r` (X ouvre le menu, A = attaque de base face à "
                   "l'ennemi, B tenu = courir). " + stylus if ds else
                   " (A = attaque de base face à l'ennemi, B = menu, B tenu + direction = courir). ")
        return {
            "grid_note": ("**Donjon Mystère : dans un donjon, l'étage est lu en mémoire.** `./g state` donne alors le "
                          "donjon et l'étage, ta case (x vers l'est, y vers le sud), l'équipe (PV, attaques et PP restants), la grille autour "
                          "de toi (`#` mur, `.` sol, `~` eau ou lave, `>` escalier, `o` objet, `^` piège vu, `E` ennemi, "
                          "`A` allié, `@` toi) et, sous `screen:`, la faim de l'équipe (à 0 les PV baissent : mange), "
                          "l'objet tenu, la liste des ennemis (niveau, PV, case), des objets et de l'escalier ; `bag:` est le sac de l'équipe et `$` l'argent porté (Donjon Rouge : avant la première mission le jeu n'a pas de boîte à outils, `bag:` est vide et un objet ramassé est tenu par le meneur s'il ne tient rien ; en donjon, sous `screen:`, sont lus aussi le menu (B) et son encadré (PV, Belly, argent, météo, temps de jeu), ses listes avec leur curseur : Items (la boîte à outils page par page, l'objet au sol, les objets tenus ; le menu d'un objet avec ses lignes grisées, sa page Infos, « à qui le donner »), Moves (les attaques de chaque membre avec PP, marque Set, ★ du coéquipier, liens, lignes grisées ; le menu d'une attaque, sa page Infos), Team, Others (options, journal des messages, objectifs : celui de l'histoire ou les missions prises dans ce donjon, aide, Recruitment search), l'attaque à oublier quand un membre en apprend une 5e, la page « The Last Outing » après un KO du chef, et les derniers messages du journal du donjon tant que sa fenêtre est affichée). Un ennemi endormi, empoisonné, confus... : son état suit ses PV. Hors donjon (ville, menus), "
                          "seuls sont lus le texte de la boîte de dialogue, les réponses d'une question et ta position (en pixels, 1re ligne "
                          "de `state`) "
                          + ("" if ds else "et la carte du lieu (son nom ; grille autour de toi : `#` bloqué, `.` libre, `N` personnage, "
                             "`o` objet, `@` toi, 2 à 3 cases de large, `D` une sortie ; une case = 8 pixels ; `goto x y` y va en "
                             "contournant, `map` montre tout le lieu ; sous `screen:`, chaque sortie, où elle mène et une case où "
                             "faire `goto` : y aller passe par elle et dit où tu arrives), les menus du jeu (tableau d'affichage "
                             "et missions prises de la Poste : donjon, étage, objectif, client, récompense ; marchandises des Kecleon "
                             "avec leur prix ; le sac ; le menu des donjons ; les petits menus : leurs lignes et le curseur sous "
                             "`screen:`, `text` les donne aussi) ") +
                          "(sous `screen:`, en donjon aussi : rien ne bouge tant qu'elle est ouverte) : lis l'image (ligne "
                          "`image:`). "
                          + ("Sur DS sont lus aussi, sous `screen:`, les menus (X, l'escalier, celui d'un objet), les listes "
                             "des magasins (articles et prix de Kecleon, le sac à vendre ou à déposer, la réserve de "
                             "Kangourex), le nombre à choisir (banque) et l'argent à la banque, avec la place du curseur : "
                             "`text` s'arrête dessus, `walk` / `goto` attendent qu'ils soient fermés (b) ou choisis (a). "
                             if ds else "") + screens),
            "goto_note": ("dans un donjon : marche jusqu'à la case (x, y) en contournant murs et ennemis ; s'arrête si un "
                          "ennemi arrive au contact ou barre le seul chemin (`./g fight`, puis relance), si "
                          "l'équipe perd des PV ou si l'étage change. Arrivé sur l'escalier, un menu demande de "
                          "continuer : `press \"a\"`. Un `goto` ou un `walk` qui ne bouge pas = un message ou un menu "
                          "attend : regarde l'image"),
            "map_note": ("dans un donjon : tout l'étage avec ses coordonnées (plus économe que l'image)"
                         + ("" if ds else " ; hors donjon : tout le lieu, en cases de 8 pixels")),
            "fight_note": ("dans un donjon, il se tourne vers l'ennemi visé (le plus proche, puis le plus faible) : "
                           "`./g fight` = attaque de base au contact, `./g fight k` = capacité k du meneur (1 à 4, dans "
                           "l'ordre de `state`, coûte 1 PP) ; chaque capacité a sa portée (contact, 2 cases, ligne "
                           "droite de 10 cases, toute la pièce, soi-même) et `fight k` vise en conséquence ; la réponse "
                           "donne les PV avant et après"),
            "catch_note": "n'existe pas dans ce jeu", "blocked_note": "regarde ./g map, contourne",
            "menu_note": "", "exp_note": "Fais progresser toute l'équipe, pas seulement le meneur.",
            "after_note": ("Ensuite, note-le dans memoire.md et poursuis avec les donjons d'après-histoire. " + AFTER_END),
            "buttons_note": (buttons + "`walk dx dy` et `goto x y` marchent dans un "
                             "donjon ; hors donjon, `walk dx dy` marche en cases de 8 pixels et dit où il s'est "
                             "arrêté ; " + ("" if ds else "`goto x y` aussi (vers la case x, y du lieu, celle de `state`) ; ") +
                             "`text` fait défiler un dialogue (en donjon ou non) et rend ce qui a été dit, il "
                             "s'arrête sur une question et liste ses réponses de haut en bas (sur GBA avec la place du curseur, sur DS il est sur la première) : "
                             "`press \"down\"` pour descendre, `press \"a\"` pour valider ; `./g use k` utilise l'objet k du sac (ordre de `bag:` : manger, utiliser ou lancer "
                             "selon l'objet ; une Pomme quand la faim baisse, une Baie Oran pour les PV), `./g use k m` "
                             "le donne au membre m de l'équipe (ordre de `state`)" +
                             (" ; quand le jeu demande un nom (son clavier à l'écran, décrit par `state`), `./g type "
                              "\"Nom\"` le tape à ta place (il remplace le nom écrit ; `--add` ajoute au bout ; `--fin` "
                              "le valide aussi, sinon `press \"start a\"`) : 10 signes au plus, ceux du clavier, accents "
                              "compris" if ds else "") + " ; `run` et `catch` n'existent pas ici"),
        }
    if ds and not g.get("blind"):  # Gen 4 and 5: the map, the texts, the team and the bag are read in memory (ram4, ram5)
        return {
            "grid_note": ("**Nintendo DS, lu en mémoire.** `./g state` donne le numéro de la carte, ta case (x vers "
                          "l'est, y vers le sud), ta direction, l'équipe, le sac, la grille des cases autour de toi (`#` "
                          "mur, `.` libre, `\"` hautes herbes, `~` eau, `D` porte ou escalier, `N` personnage, `< > ^ v` "
                          "rebord à sauter dans ce sens, `?` pas chargé"
                          + (" ; au Grand Marais `,` boue, `:` boue profonde où l'on s'enlise, `%` hautes herbes dans la "
                             "boue profonde : les sauvages n'attaquent que dans `\"` et `%`" if g["gen"] == 4 else "")
                          + ") et, sous `screen:`, le texte que le jeu vient "
                          "d'afficher. La ligne `menu:` signale un choix à l'écran (" + yes_w + " / " + no_w + "...) ou une scène en cours. "
                          + ("Les menus lus en mémoire y sont nommés, avec la place du curseur (`cursor 2/5 = ...`) : "
                             "start_menu (menu X), yes_no, shop (ACHETER / VENDRE / QUITTER), shop_buy (articles et prix "
                             "dans l'ordre de l'écran), shop_quantity (quantité et total), shop_confirm (l'achat à "
                             "confirmer), shop_message (le vendeur parle : `text` passe), menu (autre liste), "
                             "forget_move (après « oublier une capacité ? » : les 4 capacités et la nouvelle, où les "
                             "toucher ; la capacité choisie montre sa page forget_page, son bouton rouge OUBLIER la "
                             "remplace) ; `text` "
                             "s'arrête dessus : `press \"down\"` / `\"up\"` déplace le curseur, `press \"a\"` valide. "
                             "La fenêtre de sauvegarde (lieu, badges, Pokédex, durée) est une information sous `screen:`, "
                             "pas un choix. Combat double (deux ennemis ; parfois un partenaire à tes côtés, qui "
                             "joue seul) : `menu:` dit qui se bat de quel côté, à qui c'est de choisir et ses attaques ; "
                             "`./g fight k [cible]` une fois pour chacun de tes Pokémon au combat (cible 1 ou 2 = "
                             "l'ennemi de cette ligne ENEMY, 3 = ton allié ; sans cible : l'ennemi debout qui a le moins "
                             "de PV). Un de tes Pokémon K.O. : `menu:` battle_team liste l'équipe du combat et où "
                             "toucher (la carte du remplaçant, puis son bouton vert ECHANGER) ; `fight` et `text` "
                             "s'arrêtent dessus (battle_team_page / forget_page disent de qui ou de quelle capacité "
                             "est la page). learn_move : une attaque à apprendre, ses deux boutons (lis leurs mots "
                             "sur l'image). `menu: panneau : \"...\"` : un panneau (ville, route, conseils) affiché "
                             "parce que tu es face à lui : rien à presser, `walk` / `goto` continuent. " + (
                                 "HeartGold / SoulSilver : le menu X est un panneau de l'écran du bas, là même fermé : "
                                 "start_menu donne où toucher chaque bouton (`touch x y` l'ouvre tout de suite) ; "
                                 + yes_w + " / " + no_w + " y sont aussi des boutons (yes_no dit où les toucher) ; au magasin, 6 "
                                 "articles par page (left / right au bord de la page : page précédente / suivante) ; "
                                 "les autres listes de l'écran tactile disent où toucher chaque bouton, parfois en 2 "
                                 "colonnes (flèches dans la grille : l'ascenseur du Centre Commercial). "
                                 if str(g.get("header", "")).startswith(("IPK", "IPG")) else "")
                             if g.get("gen") == 4 else "") +
                          "Quand la première ligne dit « hors carte » (combat, sac, menus, intro), lis l'image (ligne "
                          "`image:`). " + screens),
            "goto_note": ("va à la case (x, y) en contournant murs et personnages ; une porte ou un escalier `D` pris "
                          "pour cible est franchi (la carte change)" + (
                              " ; `=` = passerelle ou pont : la 1re ligne de `state` dit si tu es dessus ou dessous ; "
                              "d'en bas goto passe dessous, on y monte par la rampe à son bout (va sur la case du "
                              "chemin qui la touche, puis un pas vers la passerelle) ; eau `~` : pour y entrer, tourne-toi vers l'eau, "
                              "`press \"a\"`, " + yes_w + " à Surf (Surf et son badge) ; sur l'eau, goto marche sur l'eau et accoste ; "
                              "hors combat et hors menu, l'écran du bas est le C-Gear (communications sans fil ; avant de "
                              "l'avoir : des bandes bleues ; éteint : sombre, des cercles ou des hexagones ; allumé : des "
                              "boutons IR, " + ("WIRELESS, ONLINE" if english else "SANS FIL, INTERNET")
                              + " ; la 1re ligne de state dit s'il est allumé ou éteint) : ni "
                              "un menu ni un choix, n'y touche pas ; quand on te le donne et qu'on te demande de l'allumer, "
                              "réponds " + no_w + " (puis " + yes_w + " à « " + ("Is that OK?" if english else "Continuer tout de même ?")
                              + " ») : le jeu se joue sans ; ses propres "
                              "messages sur l'écran du bas se passent avec `./g text` (ou `touch 128 30`)"
                              if g.get("gen") == 5 else "")),
            "map_note": "toute la partie chargée de la carte avec ses coordonnées, ses portes `D` et ses personnages",
            "catch_note": ("lance une Ball (par l'écran tactile), passe les textes, répond " + no_w + " au surnom. "
                           "Sans nom : celle que le bloc `BALLS` de `state` marque `←` (meilleure chance, la moins "
                           "chère à chance presque égale, jamais la Master Ball) ; `./g catch hyper`, `./g catch "
                           "rapide`... (nom français ou anglais, un bout suffit) en force une autre. La réponse dit la "
                           "Ball lancée, son multiplicateur et sa chance, puis si c'est raté, capturé, ou si le jeu "
                           "attend autre chose"),
            "blocked_note": "regarde ./g map, contourne",
            "menu_note": "",
            "exp_note": ("Le **Multi Exp** est un objet à tenir dans ce jeu : obtiens-le dès que possible d'après ta "
                         "connaissance du jeu. " + EXP_SHARE_HELD),
            "after_note": ("Tant que ce but n'est pas atteint, c'est le seul. Ensuite, note-le dans memoire.md et poursuis : "
                           "légendaires du jeu, zone de combat ou après-histoire, Pokédex de la région. " + NO_TRADE + " "
                           + AFTER_END),
            "buttons_note": (" ; boutons DS en plus : `x`, `y`, `l`, `r` (X ouvre le menu). " + stylus
                             + "`./g text [n]` avance un dialogue et s'arrête dès qu'un choix attend (réponds avec "
                             "`press` : A = premier choix, `down` puis A = le suivant). `./g fight n` (attaque 1 à 4), "
                             "`./g run` (fuite) et `./g catch [ball]` (la Ball du meilleur rapport, ou celle nommée) jouent un tour au stylet et disent "
                             "ce qui s'est passé ; en combat, `state` donne les PV et PP du moment et le "
                             "dernier objet utilisé avec ses touches : pour reprendre le même objet (une Potion de plus, "
                             "la même Ball), touche cette barre en bas du SAC plutôt que de rouvrir la poche (`catch` "
                             "le fait seul). La première ligne de "
                             "`state` nomme le lieu (« Route 29, carte 33 »)"),
        }
    if not ds:
        return {
            "grid_note": ("**Ce jeu se joue à l'image : sa carte, sa position et son texte ne sont pas lus en mémoire.** "
                          "`./g state` ne donne que la ligne `image:` ; lis l'image après chaque action qui change "
                          "l'écran. " + screens),
            "goto_note": no, "map_note": no, "catch_note": no, "blocked_note": "regarde l'image, contourne",
            "menu_note": "", "exp_note": "Fais progresser toute l'équipe de secours, pas seulement le meneur.",
            "after_note": ("Ensuite, note-le dans memoire.md et poursuis avec les donjons d'après-histoire. " + AFTER_END),
            "buttons_note": (" ; boutons GBA en plus : `l`, `r`. `walk`, `goto`, `map`, `text`, `fight`, `run` et `catch` "
                             "ne marchent pas dans ce jeu : déplace-toi avec `press \"up*3\"` ou `hold:right:40`, fais "
                             "défiler les dialogues avec `press \"a\"`"),
        }
    return {
        "grid_note": ("**Nintendo DS : la carte, la position et le texte ne sont pas encore lus dans la mémoire du "
                      "jeu.** " + team + "Le reste se lit sur l'image (ligne `image:`), qui est ta vue : lis-la après "
                      "chaque action qui change l'écran. " + screens),
        "goto_note": no, "map_note": no,
        "catch_note": "pas disponible sur DS : passe par le SAC avec `press` ou le stylet",
        "blocked_note": "regarde l'image, contourne",
        "menu_note": "",
        "exp_note": ("Le **Multi Exp** est un objet à tenir dans ce jeu : obtiens-le dès que possible d'après ta "
                     "connaissance du jeu. " + EXP_SHARE_HELD),
        "after_note": ("Tant que ce but n'est pas atteint, c'est le seul. Ensuite, note-le dans memoire.md et poursuis : "
                       "légendaires du jeu, zone de combat ou après-histoire, Pokédex de la région. " + NO_TRADE + " "
                       + AFTER_END),
        "buttons_note": (" ; boutons DS en plus : `x`, `y`, `l`, `r` (X ouvre le menu). " + stylus
                         + "`walk`, `goto`, `map`, `text`, `fight`, `run` "
                         "et `catch` ne marchent pas encore sur DS : déplace-toi avec `press \"up*3\"` ou "
                         "`hold:right:40`, fais défiler les dialogues avec `press \"a\"`"),
    }


# Game Boy games: no `catch` command (the agent throws through the menus), so the note says what each ball is worth
GB_BALLS = {
    1: ("n'existe pas ici : menu OBJET / ITEM → la Ball avec `press` (`bag:` liste les Balls du sac). Dans cette "
        "génération : Poké Ball < Super Ball (GREAT) < Hyper Ball (ULTRA) ; le jeu tire un nombre de 0 à 255 (Poké), "
        "200 (Super) ou 150 (Hyper), en retire 25 si la cible dort ou est gelée, 12 si elle est paralysée, "
        "empoisonnée ou brûlée, et la capture demande que le reste ne dépasse pas le taux de l'espèce, puis un "
        "second tirage sur les PV (PV bas = presque sûr ; la Super Ball y est la meilleure, facteur 8 contre 12) : "
        "PV dans le rouge et sommeil d'abord, Hyper Balls pour les espèces rares, Master Ball seulement pour un "
        "légendaire (Mewtwo)"),
    2: ("n'existe pas ici : menu SAC / PACK → poche Balls avec `press` (`bag:` liste les Balls du sac). Dans cette "
        "génération : chance par lancer ≈ (taux de l'espèce × multiplicateur × (3 PVmax − 2 PV) / (3 PVmax) + 10 si "
        "elle dort ou est gelée) / 255 (paralysie, poison et brûlure n'ajoutent rien : bug du jeu). Multiplicateurs : "
        "Poké ×1, Super (GREAT) ×1,5, Hyper (ULTRA) ×2, Master = sûre (légendaires seulement) ; Balls de Fargas "
        "(Noigrumes) : Niveau ×2 / ×4 / ×8 si ton niveau dépasse celui de la cible, son double, son quadruple ; "
        "Appât (LURE) ×3 à la pêche ; Masse (HEAVY) taux +20 à +40 au-dessus de 204,8 kg, −20 sous 102,4 kg ; "
        "Love ×8 seulement sur ta propre espèce du MÊME sexe (bug) ; Lune (MOON) ×1 toujours (bug) ; Speed (FAST) "
        "×4 seulement sur Magnéti, Tadmorv et Saquedeneu (bug) ; Copain (FRIEND) ×1 (bonheur). PV dans le rouge et "
        "sommeil d'abord"),
}

ORDERS_KEPT = 25


def orders_note(d):
    """The owner's orders so far (agent/<game>/ordres.md, one line each, written by the window): every step is a
    new Claude, so without this an order given earlier is forgotten unless the agent wrote it in memoire.md."""
    try:
        lines = [ln.strip() for ln in (d / "ordres.md").read_text(encoding="utf-8").splitlines() if ln.startswith("- ")]
    except OSError:
        return ""
    if not lines:
        return ""
    return ("\n## Ordres du propriétaire\n"
            "Le propriétaire a donné ces ordres pendant la partie (du plus ancien au plus récent ; les étapes "
            "précédentes n'en gardent aucun autre souvenir que memoire.md). Un ordre ponctuel (« va là », « soigne "
            "l'équipe ») est sans doute déjà fait : vérifie dans memoire.md avant de le refaire. Un ordre qui fixe une "
            "règle (« ne fais plus… », « toujours… », « garde… ») reste valable jusqu'à nouvel ordre ; en cas de "
            "contradiction, le plus récent l'emporte.\n" + "\n".join(lines[-ORDERS_KEPT:]) + "\n")


def guide_note(name):
    """The game's guide (data/guides/<game>.md, copied as guide.md: a player's guide for a romhack, the owner's tips
    for a game), said in CLAUDE.md so that every step knows it is there."""
    if not (games.DATA / "guides" / f"{name}.md").exists():
        return ""
    return ("\n## Guide\n`guide.md` (dans ce dossier) : astuces et renseignements pour ce jeu, transmis par le "
            "propriétaire (argent, jetons, CT, Pokémon difficiles à trouver...). Lis la partie qui concerne ce que tu "
            "prépares avant de t'y lancer ; ce qu'il dit l'emporte sur une conclusion contraire de memoire.md "
            "(corrige-la alors dans memoire.md).\n")


AFTER_END = ("Quand **tous** ces objectifs sont atteints (ou prouvés impossibles sans échange), écris "
             "`OBJECTIFS TERMINÉS` seul sur la dernière ligne de ta réponse : le mode auto s'arrête.")
NO_TRADE = ("Aucun échange n'est possible ici (pas de câble link) : les Pokémon de l'autre version et les évolutions "
            "par échange sont hors de portée, note-les dans memoire.md comme « impossibles » et ne t'y acharne pas.")


# Gen 1, the last objective: the missing starters and MissingNo. by glitch (tested by version, see CLAUDE.md)
GLITCH_RESERVE = " Réserve aussi, dès le début, **deux autres dresseurs jamais combattus** (trois en Jaune / Yellow : un seul y sert, garde une marge) hors de la Route 8, qui te voient de loin et marchent vers toi (par exemple des dresseurs à l'écart du chemin, que tu peux contourner) : ils serviront au tout dernier objectif. Note-les dans memoire.md (carte, position)."
GLITCH_G1 = {
    'en': '**Glitches, en tout dernier** (seulement quand tu as TOUT le reste) : les starters qui te manquent (deux lignées sur Bulbizarre / BULBASAUR, Salamèche / CHARMANDER, Carapuce / SQUIRTLE : les évolutions viennent ensuite par niveaux) et **MISSINGNO.**\n**A. MissingNo. par le vieil homme (le plus simple, aucun dresseur)**. Avant : mets les **SUPER BONBONS (RARE CANDY) en 6e place du sac** (chaque rencontre avec MissingNo. ajoute 128 au 6e objet : `bag:` affichera par ex. `RARE CANDY x133`, le menu du jeu affiche une quantité bizarre, c\'est normal). (a) Vole jusqu\'à Jadielle (VIRIDIAN CITY), monte au nord de la ville, parle au vieil homme qui se promène près de la route du nord ; à « Are you in a hurry? » réponds **NO** (`./g press "down a"`) : il montre comment capturer un Pokémon (CLAUDE devient OLD MAN pendant le combat). (b) **Tout de suite**, sans entrer dans une herbe ni dans une autre route ou grotte, Vol vers Cramois\'Île (CINNABAR ISLAND). (c) Va au bord EST de l\'île (`./g goto 19 10`), `./g save cote`, puis `Surf` vers la droite : un seul pas, tu es sur la **Route 20, colonne x=0** (`state` : `Route 20 (31) x=0`). (d) Fais des allers-retours **dans cette colonne seulement** (`./g press "up*3"`, `./g press "down*3"`). Avec le nom CLAUDE tu rencontres : **GOLDUCK niveau 139** (20 %), **MEWTWO niveau 148** (20 %), **MISSINGNO. niveau 132** (15 %) et **MISSINGNO. niveau 80** (20 %), et pour le reste les Pokémon de la dernière zone d\'herbe visitée. Fuis les autres (`./g run`). (e) MissingNo. : l\'écran de combat montre une image en bouillie, c\'est normal. `./g save missingno` dès qu\'il apparaît. Le niveau 132 frappe fort (Piqué / SKY ATTACK) : préfère le **niveau 80**. Endors-le / affaiblis-le et lance des HYPER BALLS (`state` : `ENEMY MISSINGNO. (BIRD/NORMAL)`). Une fois capturé, `state` le montre comme `MISSINGNO. (MISSINGNO. BIRD/NORMAL)`. (f) Si l\'écran fige, devient gris ou si l\'état affiche n\'importe quoi (carte inconnue, équipe en `???`) : `./g load missingno` (ou `./g load cote`) et recommence ; **ne sauvegarde jamais dans le jeu** (menu SAVE) juste après un comportement bizarre. Effets connus et sans danger : après le combat, quelques tuiles de la carte peuvent être abîmées jusqu\'au prochain changement de carte ; l\'écran du Panthéon (PC → HALL OF FAME) montre des images brouillées. Condition : ton Pokédex doit avoir **vu Osselait (CUBONE, n°104)** (c\'est le cas en fin de partie), sinon l\'écran « nouvelles données du Pokédex » s\'ouvre et le Pokémon capturé devient un RHINOFEROS (RHYDON).\n**B. Les starters manquants par le Métamorph (« Ditto glitch »)**. Principe : un dresseur qui t\'a vu mais que tu as fui par Vol déclenche plus tard un combat contre le Pokémon dont le **numéro interne = la statistique SPECIAL du dernier Pokémon combattu** ; si ce dernier est un MÉTAMORPH (DITTO) transformé en ton Pokémon, c\'est la SPECIAL de ton Pokémon. **BULBASAUR = 153, CHARMANDER = 176, SQUIRTLE = 177** (la valeur de l\'écran STATS du Pokémon, colonne SPECIAL : les badges ne comptent pas). Le Pokémon rencontré est **niveau 7**. Il faut : le Joueur (Gambler) de la Route 8 (celui du Mew glitch : il reste « jamais battu » après, il resservira à chaque fois) ; **un dresseur jamais battu par starter** (voir la réservation ci-dessus) ; un Pokémon avec Vol ; des Repousses.\n1. **Calibrer** : choisis un Pokémon de ton équipe dont la SPECIAL (écran STATS : START → POKéMON → le Pokémon → STATS) est un peu en dessous de la valeur voulue et qui gagne 1 à 3 points de SPECIAL par niveau. `./g save calib`, puis un SUPER BONBON à la fois (regarde STATS après chacun). Valeur exacte atteinte : garde-le en **tête d\'équipe**. Valeur dépassée : `./g load calib` et essaie un autre Pokémon. (La SPECIAL ne change qu\'au passage de niveau.)\n2. **Le dresseur fui** : exactement comme les étapes (a) à (c) du Mew glitch (Route 8, case devant la porte du Souterrain, `./g save fuite`, `./g press "down+start"`, dans le menu POKéMON → le volant → VOL vers Parmanie (FUCHSIA) pour le Métamorph de la Route 15, ou vers la ville proche de ton dresseur réservé). START ne marche plus : normal.\n3. **Le dresseur réservé** : va dans sa ligne de vue **à au moins 2 cases** pour qu\'il marche jusqu\'à toi, bats-le. START remarche (`./g press "start"` ouvre le menu : sinon ce n\'est pas le bon dresseur, `./g load fuite`). Ne reviens pas sur la Route 8 avant la fin.\n4. **Le Métamorph** : herbes des **Routes 14 ou 15** (Métamorph niveau 23-26, environ 1 rencontre sur 5 sur la Route 15, à l\'est de la porte côté Parmanie), sinon Route 13, Route 23, Caverne Azurée. Pokémon calibré en tête. Fuis tous les autres (`./g run`), ce n\'est pas grave. `./g save ditto` quand DITTO apparaît. Premier tour : une attaque qui ne fait **pas de dégâts** (RUGISSEMENT / GROWL, MIMI-QUEUE, etc.) ou n\'importe quelle action sans K.O. ; le Métamorph utilise MORPHING / TRANSFORM (« DITTO transformed into … »). Puis `./g run` (répète si « Can\'t escape »). Si le Métamorph est mis K.O. ou capturé : `./g load ditto`.\n5. **Retour** : **aucun autre combat après le Métamorph** (Repousse, pas d\'herbe). Vol vers Lavanville (LAVENDER TOWN), sors à l\'ouest (`./g goto 0 8` puis `./g press "left"`). En entrant sur la Route 8 le menu START s\'ouvre tout seul : `./g press "b"` → combat contre le starter **niveau 7** (`state` : `ENEMY BULBASAUR … L7 … JAMAIS CAPTURÉ`). `./g save` avant, puis capture-le (Poké Ball suffit).\n6. Recommence 1 à 5 pour l\'autre starter avec un autre dresseur réservé. Si aucun dresseur jamais battu ne reste, note « starters par glitch impossibles (plus de dresseur libre) » dans memoire.md.\nCe qui casse : un combat (sauvage ou dresseur) entre le Métamorph et la Route 8 (le Pokémon rencontré change) ; revenir sur la Route 8 avant le dresseur réservé ; un dresseur collé à toi (le jeu peut se figer) ; **une sauvegarde dans le jeu + redémarrage, ou un K.O. de toute l\'équipe** (START revient mais le combat de la Route 8 n\'a plus lieu : il faut tout refaire).',
    'fr': '**Glitches, en tout dernier** : les starters qui te manquent (Bulbizarre, Salamèche, Carapuce) par le **glitch du Métamorph** : mêmes étapes que ci-dessous. **MissingNo. est impossible dans les versions françaises Rouge / Bleu : sa rencontre fige le jeu** (écran gris) : ne le cherche pas, note « MissingNo. impossible (version française) » dans memoire.md. (Le vieil homme de Jadielle + la colonne x=0 de la Route 20 à l\'est de Cramois\'Île donnent aussi, avec le nom CLAUDE, AKWAKWAK niveau 139 et MEWTWO niveau 148, mais 35 % des rencontres y sont des MissingNo. qui figent le jeu : pas la peine.)\nGlitch du Métamorph : la valeur à obtenir est la **SPÉCIAL** de l\'écran STATS : **BULBIZARRE = 153, SALAMÈCHE = 176, CARAPUCE = 177**, Pokémon rencontré niveau 7. Étapes 1 à 6 ci-dessous (noms anglais et français) : le Joueur de la Route 8 (case devant la porte du Souterrain), Vol vers Parmanie, ton dresseur réservé (à 2 cases au moins, il marche vers toi), le MÉTAMORPH des herbes des Routes 14 / 15 (premier tour : RUGISSEMENT ou une capacité sans dégâts, il utilise MORPHING), FUITE, aucun autre combat, Vol vers Lavanville, ouest vers la Route 8 : le menu s\'ouvre, `./g press "b"` → SALAMÈCHE niveau 7 (testé). Mêmes interdits.\n**B. Les starters manquants par le Métamorph (« Ditto glitch »)**. Principe : un dresseur qui t\'a vu mais que tu as fui par Vol déclenche plus tard un combat contre le Pokémon dont le **numéro interne = la statistique SPECIAL du dernier Pokémon combattu** ; si ce dernier est un MÉTAMORPH (DITTO) transformé en ton Pokémon, c\'est la SPECIAL de ton Pokémon. **BULBASAUR = 153, CHARMANDER = 176, SQUIRTLE = 177** (la valeur de l\'écran STATS du Pokémon, colonne SPECIAL : les badges ne comptent pas). Le Pokémon rencontré est **niveau 7**. Il faut : le Joueur (Gambler) de la Route 8 (celui du Mew glitch : il reste « jamais battu » après, il resservira à chaque fois) ; **un dresseur jamais battu par starter** (voir la réservation ci-dessus) ; un Pokémon avec Vol ; des Repousses.\n1. **Calibrer** : choisis un Pokémon de ton équipe dont la SPECIAL (écran STATS : START → POKéMON → le Pokémon → STATS) est un peu en dessous de la valeur voulue et qui gagne 1 à 3 points de SPECIAL par niveau. `./g save calib`, puis un SUPER BONBON à la fois (regarde STATS après chacun). Valeur exacte atteinte : garde-le en **tête d\'équipe**. Valeur dépassée : `./g load calib` et essaie un autre Pokémon. (La SPECIAL ne change qu\'au passage de niveau.)\n2. **Le dresseur fui** : exactement comme les étapes (a) à (c) du Mew glitch (Route 8, case devant la porte du Souterrain, `./g save fuite`, `./g press "down+start"`, dans le menu POKéMON → le volant → VOL vers Parmanie (FUCHSIA) pour le Métamorph de la Route 15, ou vers la ville proche de ton dresseur réservé). START ne marche plus : normal.\n3. **Le dresseur réservé** : va dans sa ligne de vue **à au moins 2 cases** pour qu\'il marche jusqu\'à toi, bats-le. START remarche (`./g press "start"` ouvre le menu : sinon ce n\'est pas le bon dresseur, `./g load fuite`). Ne reviens pas sur la Route 8 avant la fin.\n4. **Le Métamorph** : herbes des **Routes 14 ou 15** (Métamorph niveau 23-26, environ 1 rencontre sur 5 sur la Route 15, à l\'est de la porte côté Parmanie), sinon Route 13, Route 23, Caverne Azurée. Pokémon calibré en tête. Fuis tous les autres (`./g run`), ce n\'est pas grave. `./g save ditto` quand DITTO apparaît. Premier tour : une attaque qui ne fait **pas de dégâts** (RUGISSEMENT / GROWL, MIMI-QUEUE, etc.) ou n\'importe quelle action sans K.O. ; le Métamorph utilise MORPHING / TRANSFORM (« DITTO transformed into … »). Puis `./g run` (répète si « Can\'t escape »). Si le Métamorph est mis K.O. ou capturé : `./g load ditto`.\n5. **Retour** : **aucun autre combat après le Métamorph** (Repousse, pas d\'herbe). Vol vers Lavanville (LAVENDER TOWN), sors à l\'ouest (`./g goto 0 8` puis `./g press "left"`). En entrant sur la Route 8 le menu START s\'ouvre tout seul : `./g press "b"` → combat contre le starter **niveau 7** (`state` : `ENEMY BULBASAUR … L7 … JAMAIS CAPTURÉ`). `./g save` avant, puis capture-le (Poké Ball suffit).\n6. Recommence 1 à 5 pour l\'autre starter avec un autre dresseur réservé. Si aucun dresseur jamais battu ne reste, note « starters par glitch impossibles (plus de dresseur libre) » dans memoire.md.\nCe qui casse : un combat (sauvage ou dresseur) entre le Métamorph et la Route 8 (le Pokémon rencontré change) ; revenir sur la Route 8 avant le dresseur réservé ; un dresseur collé à toi (le jeu peut se figer) ; **une sauvegarde dans le jeu + redémarrage, ou un K.O. de toute l\'équipe** (START revient mais le combat de la Route 8 n\'a plus lieu : il faut tout refaire).',
    'yellow': '**Glitches, en tout dernier** : ici les trois starters s\'obtiennent sans glitch (Bulbizarre à Azuria, Salamèche Route 24, Carapuce à Carmin sur Mer : partie Pokédex). Reste **MissingNo.**, seulement par le **glitch du Métamorph** (le vieil homme de Jadielle ne donne rien dans cette version : aucune rencontre sur la côte de Cramois\'Île).\n- **Version française (jaune)** : SPÉCIAL = **31** (ou 32, 50, 52, 56, 61, 62, 63…), Pokémon rencontré MISSINGNO. niveau 7 ; testé : rencontré et capturé avec 31, et le 6e objet du sac a pris +128 (mets les SUPER BONBONS en 6e place avant). Étapes 1 à 5 ci-dessous ; le MÉTAMORPH de Jaune est au **sous-sol du Manoir Pokémon** de Cramois\'Île (niveau 12 à 24, rare : ~10 %) ou dans la Caverne Azurée (niveau 55-65). Calibrer une SPÉCIAL de 31 : un Pokémon de bas niveau (une capture fraîche de niveau 10-15, puis SUPER BONBONS un par un).\n- **Version anglaise (yellow)** : testé avec SPECIAL 31 et 32 : le combat contre MISSINGNO. bloque sur « MISSINGNO. is trying to learn » (le jeu ne répond plus) ou abîme la partie. **N\'essaie pas** : note « MissingNo. impossible (Yellow anglais) » dans memoire.md.\nMêmes interdits ; `./g save` avant la Route 8, `./g load` si l\'écran se fige.\n**B. Les starters manquants par le Métamorph (« Ditto glitch »)**. Principe : un dresseur qui t\'a vu mais que tu as fui par Vol déclenche plus tard un combat contre le Pokémon dont le **numéro interne = la statistique SPECIAL du dernier Pokémon combattu** ; si ce dernier est un MÉTAMORPH (DITTO) transformé en ton Pokémon, c\'est la SPECIAL de ton Pokémon. **BULBASAUR = 153, CHARMANDER = 176, SQUIRTLE = 177** (la valeur de l\'écran STATS du Pokémon, colonne SPECIAL : les badges ne comptent pas). Le Pokémon rencontré est **niveau 7**. Il faut : le Joueur (Gambler) de la Route 8 (celui du Mew glitch : il reste « jamais battu » après, il resservira à chaque fois) ; **un dresseur jamais battu par starter** (voir la réservation ci-dessus) ; un Pokémon avec Vol ; des Repousses.\n1. **Calibrer** : choisis un Pokémon de ton équipe dont la SPECIAL (écran STATS : START → POKéMON → le Pokémon → STATS) est un peu en dessous de la valeur voulue et qui gagne 1 à 3 points de SPECIAL par niveau. `./g save calib`, puis un SUPER BONBON à la fois (regarde STATS après chacun). Valeur exacte atteinte : garde-le en **tête d\'équipe**. Valeur dépassée : `./g load calib` et essaie un autre Pokémon. (La SPECIAL ne change qu\'au passage de niveau.)\n2. **Le dresseur fui** : exactement comme les étapes (a) à (c) du Mew glitch (Route 8, case devant la porte du Souterrain, `./g save fuite`, `./g press "down+start"`, dans le menu POKéMON → le volant → VOL vers Parmanie (FUCHSIA) pour le Métamorph de la Route 15, ou vers la ville proche de ton dresseur réservé). START ne marche plus : normal.\n3. **Le dresseur réservé** : va dans sa ligne de vue **à au moins 2 cases** pour qu\'il marche jusqu\'à toi, bats-le. START remarche (`./g press "start"` ouvre le menu : sinon ce n\'est pas le bon dresseur, `./g load fuite`). Ne reviens pas sur la Route 8 avant la fin.\n4. **Le Métamorph** : herbes des **Routes 14 ou 15** (Métamorph niveau 23-26, environ 1 rencontre sur 5 sur la Route 15, à l\'est de la porte côté Parmanie), sinon Route 13, Route 23, Caverne Azurée. Pokémon calibré en tête. Fuis tous les autres (`./g run`), ce n\'est pas grave. `./g save ditto` quand DITTO apparaît. Premier tour : une attaque qui ne fait **pas de dégâts** (RUGISSEMENT / GROWL, MIMI-QUEUE, etc.) ou n\'importe quelle action sans K.O. ; le Métamorph utilise MORPHING / TRANSFORM (« DITTO transformed into … »). Puis `./g run` (répète si « Can\'t escape »). Si le Métamorph est mis K.O. ou capturé : `./g load ditto`.\n5. **Retour** : **aucun autre combat après le Métamorph** (Repousse, pas d\'herbe). Vol vers Lavanville (LAVENDER TOWN), sors à l\'ouest (`./g goto 0 8` puis `./g press "left"`). En entrant sur la Route 8 le menu START s\'ouvre tout seul : `./g press "b"` → combat contre le starter **niveau 7** (`state` : `ENEMY BULBASAUR … L7 … JAMAIS CAPTURÉ`). `./g save` avant, puis capture-le (Poké Ball suffit).\n6. Recommence 1 à 5 pour l\'autre starter avec un autre dresseur réservé. Si aucun dresseur jamais battu ne reste, note « starters par glitch impossibles (plus de dresseur libre) » dans memoire.md.\nCe qui casse : un combat (sauvage ou dresseur) entre le Métamorph et la Route 8 (le Pokémon rencontré change) ; revenir sur la Route 8 avant le dresseur réservé ; un dresseur collé à toi (le jeu peut se figer) ; **une sauvegarde dans le jeu + redémarrage, ou un K.O. de toute l\'équipe** (START revient mais le combat de la Route 8 n\'a plus lieu : il faut tout refaire).',
    'green': '**Glitches, en tout dernier** : les starters qui te manquent (フシギダネ, ヒトカゲ, ゼニガメ) par le **glitch du Métamorph** (メタモン) : étapes 1 à 6 ci-dessous ; valeurs de とくしゅ (SPÉCIAL, écran des statistiques) : **フシギダネ = 153, ヒトカゲ = 176, ゼニガメ = 177** ; testé : ゼニガメ niveau 7 rencontré. Le Joueur (ギャンブラー) de la Route 8 devant le Souterrain, Vol (そらをとぶ) vers セキチクシティ (Parmanie), Métamorph des Routes 14 / 15, Vol vers シオンタウン (Lavanville). Le vieil homme de Tokiwa n\'a donné aucune rencontre sur la côte de Cramois\'Île dans ce jeu : MissingNo. (けつばん) seulement par le Métamorph avec とくしゅ = 31, non testé jusqu\'au bout : `./g save` avant, `./g load` si le jeu se fige.\n**B. Les starters manquants par le Métamorph (« Ditto glitch »)**. Principe : un dresseur qui t\'a vu mais que tu as fui par Vol déclenche plus tard un combat contre le Pokémon dont le **numéro interne = la statistique SPECIAL du dernier Pokémon combattu** ; si ce dernier est un MÉTAMORPH (DITTO) transformé en ton Pokémon, c\'est la SPECIAL de ton Pokémon. **BULBASAUR = 153, CHARMANDER = 176, SQUIRTLE = 177** (la valeur de l\'écran STATS du Pokémon, colonne SPECIAL : les badges ne comptent pas). Le Pokémon rencontré est **niveau 7**. Il faut : le Joueur (Gambler) de la Route 8 (celui du Mew glitch : il reste « jamais battu » après, il resservira à chaque fois) ; **un dresseur jamais battu par starter** (voir la réservation ci-dessus) ; un Pokémon avec Vol ; des Repousses.\n1. **Calibrer** : choisis un Pokémon de ton équipe dont la SPECIAL (écran STATS : START → POKéMON → le Pokémon → STATS) est un peu en dessous de la valeur voulue et qui gagne 1 à 3 points de SPECIAL par niveau. `./g save calib`, puis un SUPER BONBON à la fois (regarde STATS après chacun). Valeur exacte atteinte : garde-le en **tête d\'équipe**. Valeur dépassée : `./g load calib` et essaie un autre Pokémon. (La SPECIAL ne change qu\'au passage de niveau.)\n2. **Le dresseur fui** : exactement comme les étapes (a) à (c) du Mew glitch (Route 8, case devant la porte du Souterrain, `./g save fuite`, `./g press "down+start"`, dans le menu POKéMON → le volant → VOL vers Parmanie (FUCHSIA) pour le Métamorph de la Route 15, ou vers la ville proche de ton dresseur réservé). START ne marche plus : normal.\n3. **Le dresseur réservé** : va dans sa ligne de vue **à au moins 2 cases** pour qu\'il marche jusqu\'à toi, bats-le. START remarche (`./g press "start"` ouvre le menu : sinon ce n\'est pas le bon dresseur, `./g load fuite`). Ne reviens pas sur la Route 8 avant la fin.\n4. **Le Métamorph** : herbes des **Routes 14 ou 15** (Métamorph niveau 23-26, environ 1 rencontre sur 5 sur la Route 15, à l\'est de la porte côté Parmanie), sinon Route 13, Route 23, Caverne Azurée. Pokémon calibré en tête. Fuis tous les autres (`./g run`), ce n\'est pas grave. `./g save ditto` quand DITTO apparaît. Premier tour : une attaque qui ne fait **pas de dégâts** (RUGISSEMENT / GROWL, MIMI-QUEUE, etc.) ou n\'importe quelle action sans K.O. ; le Métamorph utilise MORPHING / TRANSFORM (« DITTO transformed into … »). Puis `./g run` (répète si « Can\'t escape »). Si le Métamorph est mis K.O. ou capturé : `./g load ditto`.\n5. **Retour** : **aucun autre combat après le Métamorph** (Repousse, pas d\'herbe). Vol vers Lavanville (LAVENDER TOWN), sors à l\'ouest (`./g goto 0 8` puis `./g press "left"`). En entrant sur la Route 8 le menu START s\'ouvre tout seul : `./g press "b"` → combat contre le starter **niveau 7** (`state` : `ENEMY BULBASAUR … L7 … JAMAIS CAPTURÉ`). `./g save` avant, puis capture-le (Poké Ball suffit).\n6. Recommence 1 à 5 pour l\'autre starter avec un autre dresseur réservé. Si aucun dresseur jamais battu ne reste, note « starters par glitch impossibles (plus de dresseur libre) » dans memoire.md.\nCe qui casse : un combat (sauvage ou dresseur) entre le Métamorph et la Route 8 (le Pokémon rencontré change) ; revenir sur la Route 8 avant le dresseur réservé ; un dresseur collé à toi (le jeu peut se figer) ; **une sauvegarde dans le jeu + redémarrage, ou un K.O. de toute l\'équipe** (START revient mais le combat de la Route 8 n\'a plus lieu : il faut tout refaire).',
}


def glitch_g1(name):
    """The Gen 1 glitch objective of this game: English Red / Blue, French Rouge / Bleu, Yellow / Jaune, Green."""
    return GLITCH_G1["yellow" if name in ("yellow", "jaune") else "green" if name == "green"
                     else "fr" if name in ("rouge", "bleu") else "en"]


def ds_after_note(name):
    """What to do once the League is beaten in a DS game of the main series: its legendaries by name (the event
    ones with `./g event`), then the rest."""
    todo = ["**Légendaires** : capture-les tous, sauvegarde d'état (`./g save`) devant chacun. "
            + legends.NORMAL[legends.family(name)] + ".",
            legends.note(name),
            "**Après-histoire** : zone de combat et quêtes ouvertes après la Ligue.",
            "**Pokédex** de la région : tout ce qui est capturable ou évoluable dans cette version. " + NO_TRADE]
    return ("Tant que ce but n'est pas atteint, c'est le seul (un légendaire croisé en chemin se capture quand même, "
            "voir « Captures »). Ensuite, note-le dans memoire.md et poursuis avec ces objectifs, dans l'ordre :\n"
            + "\n".join(f"{i}. {t}" for i, t in enumerate((t for t in todo if t), 1)) + "\n" + AFTER_END)


def after_note(name, g):
    """What to do once the League is beaten, by game: the state then shows `league: beaten`."""
    if g["gen"] == 1:
        todo = [
            "**Mewtwo** : Grotte Inconnue / Caverne Azurée (Unknown Dungeon / Cerulean Cave), au nord-ouest d'Azuria "
            "(Cerulean), ouverte après la Ligue (Surf depuis la Route 24). Sauvegarde (`./g save`) devant lui, "
            "affaiblis-le, endors-le ou paralyse-le, puis Hyper Balls (ou la Master Ball, gardée pour lui).",
            "**Oiseaux légendaires** s'ils manquent : Artikodin (Articuno, Îles Écume), Électhor (Zapdos, Centrale), "
            "Sulfura (Moltres, Route Victoire).",
            "**Mew** par le bug du dresseur esquivé (« Mew glitch », marche dans toutes les versions 1G). Il faut : un "
            "Pokémon avec Vol (Fly) ; le Joueur (Gambler) de la Route 8 **jamais combattu** ; le Gamin (Youngster) de "
            "la Route 25 au Ramoloss (Slowpoke) niveau 17 **jamais combattu**. Dès le début de la partie, **évite ces "
            "deux dresseurs** (exception à la règle « ne contourne pas un dresseur ») et note-le dans memoire.md. "
            "Étapes : (a) Route 8, sors du bâtiment du Souterrain (Underground Path) et reste sur la case devant sa "
            "porte : le Joueur est en bas, hors écran. Fais `./g save mew` ici. (b) `./g press \"down+start\"` : un pas "
            "vers le bas avec START tenu **pendant** le pas ; le menu s'ouvre à la fin du pas, avant que le Joueur "
            "réagisse (pas de timing à l'image près : START doit seulement être enfoncé avant la fin du pas). Si un "
            "« ! » ou un combat apparaît, c'est raté : `./g load mew` et recommence. (c) Dans le menu : POKéMON → le "
            "volant → VOL → Azuria (Cerulean) ; le Joueur te « voit » pendant l'envol, c'est normal. À partir de là "
            "START ne répond plus : c'est le signe que ça a marché. (d) Sans parler à personne ni combattre personne "
            "d'autre, monte le Pont Pépite (Route 24, dresseurs déjà battus) puis va sur la Route 25 vers le Gamin au "
            "Ramoloss : place-toi dans sa ligne de vue **à plusieurs cases** pour qu'il **marche vers toi** (collé à "
            "lui, ou si tu lui parles toi-même, le jeu se fige), bats-le. (e) START remarche : Vol vers Lavanville, "
            "sors à l'ouest sur la Route 8 : le menu START s'ouvre tout seul, ferme-le avec B → combat contre **Mew "
            "niveau 7**. `./g save` juste avant d'entrer sur la Route 8, puis affaiblis et capture (il ne connaît que "
            "Écras'Face). Ce qui casse tout entre (c) et (e) : un autre combat (dresseur ou sauvage : pas d'herbes "
            "hautes, mets un Repousse si besoin), parler à un PNJ, revenir sur la Route 8 avant d'avoir battu le "
            "Gamin, sauvegarder dans le jeu puis redémarrer. Si l'un des deux dresseurs a déjà été battu, note « Mew "
            "impossible » dans memoire.md et passe à la suite." + GLITCH_RESERVE,
            "**Pokédex** : capture ou fais évoluer tout ce qui est possible dans cette version (pierres, niveaux, "
            "pêche, Parc Safari, fossile, Évoli offert, Pokémon du Casino, échanges avec les PNJ). " + NO_TRADE,
            glitch_g1(name),
        ]
    elif g["gen"] == 2:
        todo = [
            "**Kanto** : prends l'Aquaria (S.S. Aqua) à Oliville (Olivine) vers Carmin sur Mer (Vermilion), puis "
            "explore **toute** la région : chaque ville, chaque route, chaque grotte.",
            "**Les 8 badges de Kanto** : bats les 8 champions (Major Bob, Morgane, Erika, Jeannine, Ondine, Pierre, "
            "Auguste aux Îles Écume, Blue à Jadielle). En chemin : rends la pièce volée à la Centrale (Power Plant), "
            "prends l'extension radio à Lavanville, réveille le Ronflex devant la Cave Taupiqueur avec la Poké Flûte "
            "de la radio.",
            "**Mont Argenté** (Mt. Silver) : avec 16 badges, le Prof. Chen (Oak) à Bourg Palette t'ouvre l'accès par "
            "la Route 28. Monte jusqu'au sommet et **bats Red** (équipe niveaux 73 à 81 : entraîne toute l'équipe "
            "vers le niveau 70-75 avant, sauvegarde d'état devant lui).",
            "**Légendaires** : capture-les tous. Ho-Oh et Lugia (celui de ta version pendant l'histoire, l'autre "
            "avec l'aile reçue à Argenta / Pewter : Aile Arcenciel / Argent' Aile), les trois fauves (Raikou, Entei, "
            "Suicune) qui courent dans Johto (Cristal : Suicune attend à la Tour Ferraille une fois le Glas Transparent reçu, "
            "et Ho-Oh ne vient qu'après la capture des trois fauves).",
            legends.note(name),
            "**Pokédex** : tout ce qui est capturable ou évoluable dans cette version. " + NO_TRADE,
        ]
    elif g.get("game3") in ("rs", "emerald"):
        todo = [
            "**Légendaires** : Rayquaza (Pilier Céleste), Kyogre et Groudon (grottes signalées par l'Institut Météo, "
            "Émeraude), Latias ou Latios (errant), les trois Regi (énigme en braille de la Chambre Scellée). "
            "Capture-les tous.",
            legends.note(name),
            "**Zone de Combat** (Battle Frontier, Émeraude ; en Rubis/Saphir : la Tour de Combat, série de 50 "
            "victoires) : gagne les Symboles des 7 installations, **Argent puis Or**. Monte pour ça une équipe de "
            "niveau 50 ou 100 bien entraînée.",
            "**Carte Dresseur** : vise le maximum d'étoiles, **4 dans cette génération** (les 5 étoiles datent de la "
            "4G). Une étoile chacune : entrer au Panthéon (fait) ; compléter le Pokédex de Hoenn ; les 5 tableaux du "
            "musée de Nénucrique (Lilycove), en gagnant le rang Maître de chaque catégorie de Concours ; tous les "
            "Symboles Argent et Or de la Zone de Combat (Rubis/Saphir : 50 victoires de suite à la Tour).",
            "**Pokédex de Hoenn** : tout ce qui est capturable ou évoluable dans cette version. " + NO_TRADE,
        ]
    else:  # FireRed / LeafGreen and their hacks
        todo = [
            "**Îles Sevii** : termine la quête du Rubis et du Saphir (Île 1 à Île 7) pour Célio ; elle ouvre aussi la "
            "Grotte Azurée.",
            "**Mewtwo** : Grotte Azurée (Cerulean Cave), au nord-ouest d'Azuria, après la quête de Célio. Sauvegarde "
            "d'état devant lui avant de tenter la capture.",
            "**Oiseaux légendaires** s'ils manquent (Artikodin aux Îles Écume, Électhor à la Centrale, Sulfura au Mont "
            "Braise, Île 1) et le fauve errant (Raikou, Entei ou Suicune selon ton starter).",
            legends.note(name),
            "**Revanche de la Ligue** (équipes plus fortes après la quête de Célio).",
            "**Carte Dresseur** : une étoile pour le Panthéon (fait), une pour le Pokédex de Kanto complet, une pour "
            "le Pokédex National complet ; la 4e demande les mini-jeux sans fil : impossible ici.",
            "**Pokédex** : " + ("les 386 Pokémon s'attrapent dans ce jeu (voir guide.md)." if g.get("hack")
                                else "tout ce qui est capturable ou évoluable dans cette version. " + NO_TRADE),
        ]
    return ("Tant que la Ligue n'est pas battue, c'est le seul but (un légendaire croisé en chemin se capture quand "
            "même, voir « Captures »). Une fois la Ligue battue (l'état affiche alors "
            "`league: beaten`), note-le dans memoire.md et poursuis avec ces objectifs, dans l'ordre :\n"
            + "\n".join(f"{i}. {t}" for i, t in enumerate((t for t in todo if t), 1)) + "\n" + AFTER_END)


# (Gen 2-5: the holder gets half of each fight's experience, the Pokémon that fought share the other half; one
# that both fought and holds it gets both halves, so on the lead it changes nothing: the owner asked)
EXP_SHARE_HELD = ("Objet à tenir (2e à 5e génération) : à chaque combat, **celui qui le tient reçoit la moitié de "
        "l'expérience**, même sans combattre, et les Pokémon qui ont combattu se partagent l'autre moitié. "
        "**Ne le donne donc pas au Pokémon de tête qui combat** : il recevrait les deux moitiés, soit autant "
        "que sans l'objet, et personne d'autre n'en profiterait. Donne-le (sac → l'objet → DONNER / GIVE) au "
        "Pokémon le plus en retard, qui reste dans l'équipe sans combattre ; ton combattant gagne alors la moitié "
        "de l'expérience. Passe-le au suivant quand il a rattrapé, et retire-le quand toute l'équipe est au "
        "niveau (ton combattant regagne tout).")


def exp_note(name, g):
    """Where this game's Exp. Share / Exp. All is, and how it works."""
    held = EXP_SHARE_HELD
    route15 = ("l'assistant du Prof. Chen (Oak's aide), à l'étage du poste de la Route 15, le donne quand le Pokédex "
               "compte au moins 50 espèces **capturées** : capture beaucoup d'espèces pour l'avoir tôt")
    if g["gen"] == 1:
        jp = " / がくしゅうそうち" if name == "green" else ""
        return (f"Le **Multi Exp** (MULTI EXP / EXP.ALL{jp}) : {route15}. En 1re génération, ce n'est **pas un objet à tenir** : "
                "tant qu'il est **dans le sac**, il agit sur toute l'équipe, sans qu'on le donne à personne. "
                "L'expérience de chaque combat est alors coupée en deux : une moitié pour les Pokémon qui ont "
                "combattu, l'autre partagée entre **tous** les Pokémon de l'équipe. Ton combattant gagne donc bien "
                "moins qu'avant. C'est utile pour faire monter toute l'équipe ensemble, et ça ralentit la montée "
                "d'un seul Pokémon. On ne peut pas l'éteindre : pour l'arrêter, dépose-le au PC (STOCKER OBJET / "
                "DEPOSIT ITEM), et reprends-le plus tard.")
    if g["gen"] == 2:
        return ("Le **Multi Exp** (MULTI EXP / EXP.SHARE) : M. Pokémon (Mr. Pokémon, maison au nord de la Route 30) le donne "
                "quand tu lui montres l'ÉCAILLE ROUGE (RED SCALE), obtenue en battant le Léviator rouge du "
                "Lac Colère (Lake of Rage). " + held)
    if g.get("game3") in ("rs", "emerald"):
        return ("Le **Multi Exp** (MULTI EXP / EXP. SHARE) : M. Rochard (Mr. Stone), chez Devon SA à Mérouville (Rustboro), le "
                "donne quand tu reviens le voir après avoir remis sa lettre à Pierre (Steven) dans la Grotte "
                "Granite (Granite Cave) de Myokara (Dewford). " + held)
    guide = " (voir aussi guide.md)" if name == "ultraviolet" else ""
    return f"Le **Multi Exp** (MULTI EXP / EXP. SHARE) : {route15}{guide}. " + held


# a team strategy (Gen 3 to 5): `./g fiche` and the ENEMY line's EVs give the facts, this what to do with them. {...}:
# TEAM_WORDS' differences between the generations and games.
TEAM_NOTE = """
## Stratégie d'équipe (IV, EV, natures, talents)
`./g fiche` lit en mémoire, pour toute l'équipe (`./g fiche 2` : le 2e seul) : stats, IV, EV et leur total, nature,
talent, type / catégorie / puissance des attaques. `./g fiche boite [n]` : une boîte du PC, une ligne par Pokémon ;
`./g fiche boite <espèce>` : tous tes exemplaires d'une espèce, à comparer. En combat, `ENEMY … EV : +2 Vit` = ce que
rapporte sa mise K.O. (rien à la Tour ni dans les installations de la Zone de Combat). Ces lectures sont longues : une fois au début, puis quand l'équipe change ou avant de décider.
- **Plan d'équipe** : tiens dans memoire.md une section « Plan d'équipe », une ligne par Pokémon : rôle (attaquant
  physique ou spécial, rapide ou non ; mur physique ou spécial ; soutien), nature et talent, les 2 stats où mettre ses EV,
  ses 4 attaques visées, son objet. Six rôles qui se complètent, pas six attaquants du même genre. Pars des Pokémon que tu as :
  le rôle suit leurs stats, leur nature et leurs IV, pas l'inverse. L'histoire avance d'abord : le plan guide tes choix, il
  n'arrête pas la partie.
- **Attaques** : {category} Un attaquant physique garde des attaques physiques, un spécial des spéciales ; une
  attaque de son type vaut ×1,5.
- **Nature** : +10 % à une stat, −10 % à une autre (`fiche` le dit), fixe. Bonne : elle monte la stat principale du rôle
  ou baisse l'attaque qu'il n'utilise pas. Mauvaise : elle baisse sa stat principale.{synchro}
- **IV** (0 à 31, fixes) : au niveau 100, 1 IV = 1 point. Ils départagent deux exemplaires, ils ne justifient pas de
  jeter un Pokémon qui gagne ses combats. À regarder sur les 2 ou 3 stats du rôle : 20 et plus = bon, moins de 10 = faible.
- **EV** : 255 au plus par stat, 510 en tout ; 4 EV = 1 point au niveau 100, donc vise 252 dans une stat, 252 dans une
  autre, 4 ailleurs. Attaquant : son attaque + Vitesse ; mur : PV + une défense. Chaque Pokémon qui a combattu
  reçoit **tous** les EV de l'adversaire, le porteur du Multi Exp aussi. {when}
  - Pendant l'histoire : pas de séance d'EV. À choix égal, combats ce qui donne les EV du plan ; donne les vitamines à qui
    en a l'usage (PV Plus = PV, Protéine = Atq, Fer = Déf, Calcium = AtqS, Zinc = DéfS, Carbone = Vit : +10 EV, sans
    effet dès 100 EV dans la stat, donc à donner **avant** les combats). N'en achète pas au détriment des Balls et des soins.
  - Après la Ligue (pour préparer la Zone de Combat, les revanches) : des séances d'EV, une stat à la fois, sur une espèce faible et fréquente
    qui ne donne que cette stat ; `./g fiche k` au début et à la fin de la séance, pas à chaque combat ; note le total dans memoire.md. La
    limite de 2 étapes d'entraînement sur place ne vaut pas pour elles.
  - {tools}
  - **Pokérus** (`fiche` le dit) : EV doublés, même une fois guéri. Il passe aux voisins dans l'équipe après un combat : mets
    un porteur encore malade à côté des autres, et garde-en un malade dans une boîte (il n'y guérit pas).
  - EV mal placés, total plein : {berries}
- **Meilleur exemplaire** (seule exception à « pas de doublon ») : seulement pour une espèce sauvage **du plan**, facile à
  trouver, dont l'exemplaire a une mauvaise nature ou moins de 10 IV dans la stat principale de son rôle, et avant d'y avoir mis
  vitamines ou EV. Au plus 5 captures, avec des Balls bon marché et en gardant 10 Balls ; compare avec `./g fiche boite <espèce>`,
  garde le meilleur, arrête-toi dès qu'un est correct. Jamais pour un légendaire, un chromatique ou un cadeau : ils se gardent tels quels.
"""
CATEGORY_BY_TYPE = ("dans ce jeu la catégorie dépend du **type** : Normal, Combat, Vol, Poison, Sol, Roche, Insecte, Spectre et "
                    "Acier frappent avec Atq ; Feu, Eau, Plante, Électrik, Psy, Glace, Dragon et Ténèbres avec AtqS.")
CATEGORY_BY_MOVE = "chaque attaque est physique (Atq contre Déf) ou spéciale (AtqS contre DéfS), quel que soit son type : `fiche` le dit."
REUSED_MACHINES = " Ici les CT resservent sans limite : la règle « une seule fois » plus haut ne vaut pas dans ce jeu."
EV_BERRIES = ("les baies Grena (PV), Alga (Atq), Qualot (Déf), Lonme (AtqS), Résin (DéfS) et Tamato (Vit) en "
              "retirent dans leur stat.")
NO_EV_BERRIES = "rien ne les retire dans ce jeu : ne les gaspille pas sur un Pokémon du plan."
SYNCHRO = (" Un Pokémon au talent Synchro **en tête** (même K.O.) donne sa nature à un sauvage sur deux.")
MACHO = "**Bracelet Macho** (BRAC. MACHO) tenu : EV doublés, Vitesse divisée par 2 tant qu'il est tenu."
POWER_ITEMS = (" Objets **Pouvoir** (contre des Points de Combat), tenus : +4 EV par combat dans leur stat, en plus de "
               "ceux de l'adversaire et même s'il n'en donne pas (Poids = PV, Poignet = Atq, Ceinture = Déf, Lentille = "
               "AtqS, Bandeau = DéfS, Chaîne = Vit), Vitesse divisée par 2 aussi.")
WINGS = " Les **Ailes** (Santé, Force, Armure, Esprit, Mental, Sprint) donnent +1 EV chacune, sans la limite des 100."
LATE_STATS = "Les stats ne montent qu'au passage de niveau suivant ; un Pokémon de niveau 100 ne gagne plus d'EV."


def team_note(name, g):
    """The template's section on the team strategy: Gen 3 to 5, "" in the other games (Gen 1 / 2 have no EV total, no
    nature; Mystery Dungeon has nothing of it)."""
    if g["gen"] not in (3, 4, 5) or g.get("header") in MYSTERY_DUNGEON:
        return ""
    three, five, emerald = g["gen"] == 3, g["gen"] == 5, g.get("game3") == "emerald"
    where = {"rs": " La famille Stratège (Route 111) le donne.", "emerald": " La famille Stratège (Route 111) le donne.",
             "frlg": " Il est caché dans l'Arène de Jadielle, à la place de Giovanni une fois battu."}.get(g.get("game3"), "")
    return TEAM_NOTE.format(
        category=(CATEGORY_BY_TYPE if three else CATEGORY_BY_MOVE) + (REUSED_MACHINES if five else ""),
        synchro=SYNCHRO if emerald or not three else "",
        when="" if five else LATE_STATS,
        tools=MACHO + where + ("" if three else POWER_ITEMS) + (WINGS if five else ""),
        berries=EV_BERRIES if emerald or not three else NO_EV_BERRIES)


def games_menu():
    """The dashboard's game menu: for each game its title, console, whether its ROM is there, and where
    the game stands (states/<game>/resume.json, written by the dashboard while it plays)."""
    out = []
    for name, g in games.GAMES.items():
        shot = ROOT / "states" / name / "resume.webp"
        rec = journal.meta(ROOT / "states" / name)
        item = {"name": name, "title": g["title"],
                # the screen at the game's last save point (the menu's hover bubble) and its recording, if any
                "shot": str(shot) if shot.exists() else None,
                "replay": rec and {k: rec.get(k) for k in ("created", "updated", "sessions", "frames", "ms")},
                "console": "Nintendo DS" if g["platform"] == "nds" else
                           {"dmg": "Game Boy", "cgb": "Game Boy Color"}.get(g["colour"], "Game Boy Advance"),
                "rom": games.rom_path(name).name, "rom_ok": games.rom_path(name).exists(), "current": name == games.current(),
                "resume": None, "started": (ROOT / "states" / name / "autosave.state").exists()}
        try:
            item["resume"] = json.loads((ROOT / "states" / name / "resume.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        out.append(item)
    # only the games whose ROM is in rom\ (all of them, greyed, when there is none yet)
    return [i for i in out if i["rom_ok"]] or out
