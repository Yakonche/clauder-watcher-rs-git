# Claude-Watcheur

**Regardez Claude jouer à Pokémon.** Une application Windows dans laquelle des agents
[Claude Code](https://claude.com/claude-code) jouent seuls aux jeux Pokémon Game Boy, Game Boy Color, Game Boy
Advance et Nintendo DS, pendant que vous suivez le jeu, ce que l'agent pense et tape, votre consommation Claude,
la carte, l'équipe et le sac. Vous pouvez intervenir à tout moment : donner un ordre en langage courant, ou
prendre une manette.

🇬🇧 [English version](README.md)

![Fenêtre principale : flux en direct, écran du jeu, consommation, carte, équipe](docs/screenshots/fr/main.png)

> La fenêtre est en français ou en anglais (F10, ou la bascule de langue ; au premier lancement elle suit la
> langue d'affichage de Windows), comme le panneau Partie (lieu, Pokémon, attaques, talents, objets), quelle que
> soit la langue de la ROM.
>
> Les captures montrent le programme avec les dumps de cartouches de l'auteur : rien des jeux n'est distribué
> ici.

## Fonctions

- **43 jeux**, générations 1 à 5, en français et en anglais (plus le Vert japonais, la romhack Ultra Violet et
  deux Donjon Mystère) : voir le [tableau des ROM](#prérequis). PyBoy fait tourner les jeux Game Boy / Color, les
  cœurs libretro mGBA et melonDS DS ceux de la Game Boy Advance et de la Nintendo DS.
- **Agent autonome** : des étapes `claude -p` à la suite. L'agent lit l'état du jeu en mémoire (position,
  équipe, sac, texte à l'écran, carte entière en texte, menus) avec une petite commande, `./g`, regarde une
  capture d'écran quand il en a besoin, et tient ses propres notes (`memoire.md`) d'une étape à l'autre. Le jeu
  tourne à vitesse réelle (F9 : commandes de Claude jusqu'à ×5).
- **Flux en direct** : chaque commande envoyée par l'agent, la réponse du jeu, ses résumés de réflexion et ses
  messages ; les nouvelles lignes montent en douceur. En option, une **explication** de chaque ligne dans une
  bulle (français ou anglais) et une **traduction** de ce qu'écrit Claude, faite sur votre PC par deux modèles
  Opus-MT (rien n'est envoyé nulle part).
- **Ordres en temps réel** : tapez un ordre et Entrée : l'étape en cours s'arrête (sa commande dans le jeu
  aussi) et Claude continue **dans la même conversation** avec votre ordre. « Après l'étape » le met en file à la
  place. Les ordres sont rappelés aux étapes suivantes.
- **Les notes de l'agent, modification par modification** : chaque fois que l'agent modifie son `memoire.md`, le
  flux dit combien de lignes il a ajoutées et retirées, et un clic déplie exactement ce qui a changé (lignes
  retirées en rouge, ajoutées en vert), en direct comme en relecture.
- **Reprise à la manette** : un bouton sur n'importe quelle manette met l'agent en pause et vous jouez ; il
  reprend la main après 30 s sans y toucher (réglable), ou tout de suite avec F2 ou un ordre. Sur un jeu DS, la
  souris tenue sur l'écran du bas est le stylet.
- **Carte** : toute la carte courante dessinée avec des couleurs plausibles tirées de la ROM ; survolez une case
  pour la nommer, ou passez en **texte** pour voir exactement ce que l'agent lit.
- **Cartes d'équipe** avec les icônes du menu Pokémon tirées de votre ROM (animées), PV / XP ; un clic déplie
  stats, talent, nature, attaques et PP. En combat sauvage, la carte de l'adversaire montre **la chance de
  capture de chaque Ball**.
- **Onglet Sac** : chaque poche en liste ou en grille, avec l'image des objets ; une bulle qui suit la souris
  donne la **description** de l'objet, et l'attaque qu'enseigne une CT / CS.
- **Règles de capture** données aux agents : toute espèce pas encore possédée se capture, la Ball se choisit à
  sa vraie chance (`./g catch` prend le meilleur rapport), la Master Ball se garde pour les légendaires.
- **Tous les légendaires** : une fois la Ligue battue, les agents vont tous les chercher, y compris ceux qu'un
  événement débloquait autrefois : `./g event` met l'objet de l'événement dans le sac, comme le ferait un code
  Action Replay (Passe Éon, Ticket Aurora, Ticket Mystik, Vieille Carte, GS Ball, Carte Membre, Lettre Chen,
  Flûte Azur, Pierre Mystère, Pass Liberté).
- **Enregistrement et relecture** : une partie commencée dans le programme est enregistrée depuis sa première
  image (boutons, commandes, flux) ; l'onglet « Relectures » du menu la rejoue de ×1 à ×10, ou aussi vite que le
  PC le permet.
- **Consommation** : limites de votre forfait Claude (session / semaine), tokens et coût de l'étape en cours,
  totaux du jour et de la partie.
- **Menu des jeux avec jaquettes** : les jaquettes manquantes sont trouvées en arrière-plan parmi les vignettes
  libretro (un agent Claude Haiku économe identifie les ROM que le programme ne connaît pas, ~0,02 $ par jeu) ;
  une romhack sans image reçoit une jaquette dessinée par Claude. Votre propre `rom/<nom de la rom>.png|.jpg|.jpeg`
  est toujours prioritaire.
- **Tout à la souris ou au clavier** : une barre de boutons reprend chaque touche. Les **instructions des
  agents** se modifient dans la fenêtre (F1), comme la **police et la taille** du texte (F12).
- Rien ne s'ouvre par-dessus votre écran : le moteur et les agents tournent sans fenêtre, le son est coupé par
  défaut.

| | |
|---|---|
| ![Menu des jeux avec jaquettes](docs/screenshots/fr/menu.jpg) | ![Onglet Sac : la description de l'objet suit la souris](docs/screenshots/fr/bag.png) |
| ![Un jeu Nintendo DS : les deux écrans](docs/screenshots/fr/ds.png) | ![La carte telle que l'agent la lit](docs/screenshots/fr/map-text.png) |
| ![Éditeur des instructions des agents](docs/screenshots/fr/editor.png) | ![Menu des polices : chaque police dans son propre style](docs/screenshots/fr/fonts.png) |

## Prérequis

- Windows 10 / 11, 64 bits.
- [Claude Code](https://claude.com/claude-code) installé et connecté (`claude` dans le PATH ou dans
  `%USERPROFILE%\.local\bin`). L'agent utilise votre forfait Claude ou votre clé API : **chaque étape consomme
  des tokens**.
- Pour compiler : [Python 3.11](https://www.python.org/downloads/) et [Rust](https://rustup.rs) (stable, chaîne
  MSVC, qui demande les outils de build C++ de Visual Studio).
- **Vos propres dumps de ROM** (aucune n'est fournie) :

| console | jeux | versions des ROM |
|---|---|---|
| Game Boy | Rouge, Bleu, Jaune | françaises, ou US / Europe (Red, Blue, Yellow) |
| Game Boy | Vert | japonaise (緑, 1.0 ou 1.1) |
| Game Boy Color | Or, Argent, Cristal | françaises, ou US (Gold, Silver, Crystal 1.1) |
| Game Boy Advance | Rubis, Saphir, Émeraude | françaises, ou US (Ruby, Sapphire, Emerald) |
| Game Boy Advance | Rouge Feu, Vert Feuille | françaises, ou US (FireRed) |
| Game Boy Advance | Ultra Violet | romhack de FireRed 1.21 (son guide du joueur dans `data/guides/ultraviolet.md` si vous l'avez) |
| Game Boy Advance | Donjon Mystère : Équipe de Secours Rouge | Europe |
| Nintendo DS | Diamant, Perle, Platine | françaises, ou US (Diamond, Pearl, Platinum) |
| Nintendo DS | Cœur d'Or, Âme d'Argent | françaises, ou US (HeartGold, SoulSilver) |
| Nintendo DS | Noire, Blanche, Noire 2, Blanche 2 | françaises, ou anglaises (Black, White, Black 2, White 2) |
| Nintendo DS | Donjon Mystère : Explorateurs du Ciel | Europe |

N'importe quel nom de fichier convient : les ROM Game Boy et GBA sont reconnues par leur SHA-1, sinon par leur
en-tête (titre ou code du jeu) ; les ROM DS par leur code de jeu. Le menu des jeux montre ceux dont la ROM est
dans `rom/`.

## Installation

### Télécharger (sans compiler)

Prenez `Claude-Watcheur-windows-x64.zip` sur la page [Releases](../../releases) et décompressez-le où vous voulez.
Il contient la fenêtre, le moteur, les émulateurs et les données des jeux : ni Python ni Rust à installer. Mettez vos
ROM dans `rom\` et lancez `ClaudePokemon.exe`. En option, `build\get_models.ps1` télécharge les modèles de traduction
du fil (environ 900 Mo).

### Depuis les sources

```bat
git clone <ce dépôt> Claude-Watcheur
cd Claude-Watcheur
setup.cmd
```

`setup.cmd` crée l'environnement Python (`.venv`), installe les paquets du moteur, télécharge les deux cœurs
d'émulation dans `cores\` et compile le programme. Mettez ensuite vos ROM dans `rom\` et lancez
`ClaudePokemon.exe` : choisissez un jeu, Claude commence à jouer (mode auto ; **F2** le met en pause). Tapez un
ordre quand vous voulez.

Le dossier peut être renommé ou déplacé : tous les chemins sont relatifs au programme.

### Pas à pas

1. **Paquets Python**

   ```bat
   py -3.11 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

2. **Émulateurs**. L'émulateur Game Boy / Color (PyBoy) fait partie des paquets Python : rien à installer. Les
   deux autres sont des cœurs libretro, un fichier DLL chacun, à placer dans `cores\` :

   ```bat
   powershell -ExecutionPolicy Bypass -File build\get_cores.ps1
   ```

   ou à la main, depuis <https://buildbot.libretro.com/nightly/windows/x86_64/latest/> :

   | fichier dans `cores\` | à tirer de | pour |
   |---|---|---|
   | `mgba_libretro.dll` | `mgba_libretro.dll.zip` | Game Boy Advance |
   | `melondsds_libretro.dll` | `melondsds_libretro.dll.zip` | Nintendo DS |

3. **Fichiers de la console Nintendo DS (facultatifs)**. Le cœur melonDS DS embarque des remplaçants du BIOS et
   du firmware de la console, et les jeux tournent avec. Pour utiliser les vrais, extrayez-les de votre propre
   console et placez-les dans `cores\system\`, sous ces noms exacts :

   | fichier dans `cores\system\` | quoi |
   |---|---|
   | `bios7.bin` | BIOS ARM7 (16 Ko) |
   | `bios9.bin` | BIOS ARM9 (4 Ko) |
   | `firmware.bin` | firmware de la console |

   Aucun BIOS n'est nécessaire pour les jeux Game Boy, Game Boy Color et Game Boy Advance.

4. **ROM** dans `rom\` (voir le tableau plus haut). Une jaquette se place à côté de sa ROM, sous le même nom
   (`.png`, `.jpg` ou `.jpeg`) ; celles qui manquent sont cherchées en arrière-plan, voir `runtime\covers.log`.
   Les sauvegardes de cartouche s'écrivent dans `rom\` (Game Boy, GBA) et dans `states\<jeu>\battery\` (DS).

5. **Compilation** (voir plus bas), puis lancez `ClaudePokemon.exe`.

6. **Facultatif : traduction du flux.** Deux modèles Opus-MT (environ 450 Mo chacun) dans `models\` :

   ```bat
   powershell -ExecutionPolicy Bypass -File build\get_models.ps1
   ```

   Voir [models/README.md](models/README.md). Sans eux, la fenêtre n'a pas de bascule « traduction ».

7. **Facultatif : vos polices.** Les fichiers `.ttf` / `.otf` déposés dans `fonts\` apparaissent dans le menu F12.

## Compilation

```bat
build\build_exe.cmd
```

Il fabrique les deux programmes, dans le dossier du projet :

| programme | compilé depuis | avec |
|---|---|---|
| `ClaudePokemon.exe` | `watcher\` (Rust, eframe / egui) | `cargo build --release` |
| `engine\ClaudePokemonEngine.exe` + `engine\_internal\` | `src\` (Python) | PyInstaller (`build\claude_pokemon.spec`) |

Fermez la fenêtre avant de compiler : un programme en cours ne peut pas être remplacé. La première compilation
Rust prend plusieurs minutes, les suivantes quelques secondes.

- **Seule la fenêtre a changé** (`watcher\src\*.rs`) : `cd watcher`, `cargo build --release`, puis copiez
  `watcher\target\release\ClaudePokemon.exe` dans le dossier du projet.
- **Seules les instructions des agents ont changé** (`data\agent_template.md`, ou F1 dans la fenêtre) : rien à
  compiler, le fichier est relu à chaque étape.
- **Sans compiler le moteur** : sans dossier `engine\`, la fenêtre lance le moteur depuis les sources
  (`.venv\Scripts\pythonw.exe src\server.py`) et le `./g` des agents appelle `src\play.py`. Pratique pour
  travailler sur `src\`.
- **Vérifier** : `engine\ClaudePokemonEngine.exe --selftest` démarre chaque jeu dont la ROM est là, sans fenêtre,
  et affiche `OK`.

## Touches

| touche | |
|---|---|
| F1 | instructions des agents |
| F2 | mode auto (Claude enchaîne les étapes) |
| F3 | arrêter l'étape en cours |
| F4 / F5 | menu des modèles de votre compte Claude (Fable, Opus, Sonnet, Haiku…) / effort (low → max) ; choisi pendant une étape, elle continue avec le nouveau réglage |
| F6 | filtre de l'écran, chacun avec une image d'exemple (net, lissé, pixel art : Scale2x / HQx / xBRZ, grille LCD, lignes, couleurs d'époque), fluidité (les images du jeu, 60 ou 120 par seconde), graphismes 3D des jeux DS en haute définition ; bouton « Palette » : couleurs des jeux en noir et blanc (palettes GBC, vert d'origine, gris) |
| Maj+F6 | disposition de la fenêtre : cadres affichés ou masqués, les deux écrans d'une DS ensemble, séparés ou un seul. Glisser le titre d'un cadre le déplace, glisser l'espace entre deux cadres les redimensionne |
| F7 | couper / remettre le son (le curseur en haut règle le volume ; 0 par défaut) |
| F8 | menu des jeux (flèches ou ZQSD / WASD, Entrée) ; son onglet « Relectures » rejoue un enregistrement |
| F9 | menu de vitesse : commandes de Claude ×1 à ×5 (quand il réfléchit, le jeu tourne à vitesse réelle) |
| F10 | fenêtre et panneau Partie en français / anglais (lieu, Pokémon, attaques, talents, objets…) ; panneau en japonais pour le Vert japonais |
| F11 | plein écran (même touche pour en sortir) |
| Maj+F11 | l'écran du jeu seul, aussi grand que la fenêtre le permet (Échap pour revenir) ; la boîte Écran a aussi `normal` / `grand` / `seul` |
| F12 | police et taille du texte |
| Fin | suivre le flux |
| Entrée (case d'ordre) | ordre immédiat · Maj+Entrée : à la ligne · bouton « Après l'étape » : après l'étape |
| Ctrl+Q | quitter (la partie est sauvegardée) |

Commandes de la case d'ordre : `/auto [on|off]`, `/stop`, `/now <ordre>`, `/model opus|sonnet|haiku`,
`/effort low|medium|high`, `/game <nom>`.

## Ce que tape l'agent

Le seul outil de l'agent est `./g <op>` ; chaque commande répond par l'état du jeu en texte.

| commande | |
|---|---|
| `./g state` | où il est, argent, badges, l'équipe, le sac, le texte à l'écran, le combat |
| `./g map` | toute la carte courante en texte, avec portes, personnages et sorties |
| `./g goto x y` / `./g walk dx dy` | marche jusque-là en contournant murs et personnages (surf, vélos, rebords et cascades compris) |
| `./g text` | appuie sur A le long d'un dialogue, jusqu'à un choix |
| `./g fight k` / `./g run` / `./g catch [ball]` | un tour de combat ; `catch` lance la Ball à la meilleure chance |
| `./g fly <lieu>` | 3G : vole vers une ville par son nom |
| `./g press "a b up*3 start wait60"` | touches brutes, pour les menus |
| `./g touch x y` / `drag` / `stroke` | le stylet de la DS |
| `./g save nom` / `./g load nom` | sauvegardes d'état de l'émulateur |
| `./g event [nom]` | les légendaires d'événement du jeu ; avec un nom, en débloque un |

## Fonctionnement

```
ClaudePokemon.exe (Rust, egui)  ──TCP JSON + mémoire partagée──  engine\ClaudePokemonEngine.exe --server (Python)
   │  fenêtre, flux, ordres, manette                                  PyBoy / mGBA / melonDS DS, lecture RAM, carte, icônes
   └─ claude -p (une étape) dans agent\<jeu>\  ──  ./g <commande>  ──  engine --play  ──┘
```

- `watcher/` : la fenêtre (Rust, eframe / egui) : panneaux, lecture du flux (`stream-json`), boucle de l'agent,
  ordres, manette (gilrs), polices, minicarte, cartes d'équipe, sac, traduction (candle).
- `src/` : le moteur (Python, empaqueté avec PyInstaller) : émulateurs, lecture de la RAM pour les générations 1
  à 5 et Donjon Mystère, commandes des agents, icônes, jaquettes, enregistrement et relecture.
- `data/` : symboles et tables des désassemblages [pret](https://github.com/pret) et de
  [pokebot-gen3](https://github.com/40Cakes/pokebot-gen3), modèle des instructions des agents.
- `build/` : scripts de compilation et d'installation.
- `cores/`, `models/`, `rom/` : ce que vous apportez (cœurs d'émulation, modèles de traduction, ROM) : voir le
  README de chacun.
- `runtime/`, `states/`, `agent/` : créés à l'exécution (réglages, journaux, sauvegardes d'état et
  enregistrements, mémoire des agents).

Notes de développement (fonctionnement interne, pièges, mode test) : [CLAUDE.md](CLAUDE.md) (en anglais).

## Licence

[GNU General Public License v3.0](LICENSE). Les tables de données de `data/gen3/` viennent de
[pokebot-gen3](https://github.com/40Cakes/pokebot-gen3) (GPL-3.0) ; les symboles Game Boy et constantes de cartes
des désassemblages [pret](https://github.com/pret).

## Avertissement

Projet de fan, sans lien avec Nintendo, Game Freak, The Pokémon Company ou Anthropic. Pokémon et les noms des
jeux sont des marques de leurs propriétaires. Aucune ROM, aucun BIOS ni aucun élément des jeux n'est distribué
dans ce dépôt : utilisez des dumps de jeux que vous possédez. Les écrans de jeu et les jaquettes visibles sur les
captures appartiennent à leurs propriétaires et ne sont montrés que pour illustrer le programme.
