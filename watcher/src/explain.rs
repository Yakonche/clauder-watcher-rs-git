//! Plain-language explanations of the live feed's lines (option "explications": French, English, or Japanese
//! for the Japanese Green): what a command does, what the game answered, what the agent is doing.

use regex::Regex;
use std::sync::OnceLock;

#[derive(Clone, Copy, PartialEq)]
enum L {
    Fr,
    En,
    Jp,
}

fn t(l: L, fr: &str, en: &str, jp: &str) -> String {
    match l {
        L::Fr => fr,
        L::En => en,
        L::Jp => jp,
    }
    .to_string()
}

/// One `./g` command (`goto 12 7`, `press "a b"`...).
fn command(cmd: &str, l: L) -> String {
    let words: Vec<&str> = cmd.split_whitespace().collect();
    let arg = |k: usize| words.get(k).copied().unwrap_or("?");
    match words.first().copied().unwrap_or("") {
        "state" => t(
            l,
            "lire l'état du jeu (position, équipe, sac, texte à l'écran)",
            "read the game state (position, team, bag, on-screen text)",
            "ゲームのじょうたいを よむ（いち・てもち・バッグ・がめんの テキスト）",
        ),
        "map" => t(
            l,
            "afficher toute la carte en texte (c'est ce que montre le panneau Carte)",
            "print the whole map as text (what the Map panel shows)",
            "マップぜんたいを テキストで ひょうじ（マップパネルと おなじ）",
        ),
        "walk" => t(
            l,
            &format!("marcher de {} case(s) en horizontal (+ = droite) puis {} en vertical (+ = bas)", arg(1), arg(2)),
            &format!("walk {} cell(s) horizontally (+ = right), then {} vertically (+ = down)", arg(1), arg(2)),
            &format!("よこに {} マス（+ = みぎ）、つぎに たてに {} マス（+ = した）あるく", arg(1), arg(2)),
        ),
        "goto" => t(
            l,
            &format!("aller à la case x={} y={} par le plus court chemin (s'arrête si combat ou changement de carte)", arg(1), arg(2)),
            &format!("go to cell x={} y={} by the shortest path (stops on a battle or a map change)", arg(1), arg(2)),
            &format!("いちばん ちかい みちで x={} y={} の マスへ いく（せんとうや マップが かわると とまる）", arg(1), arg(2)),
        ),
        "text" => t(
            l,
            "faire défiler les dialogues (appuie sur A jusqu'à un choix ou la fin)",
            "advance the dialogue (presses A until a choice or the end)",
            "かいわを すすめる（せんたくか おわりまで A を おす）",
        ),
        "fight" => t(
            l,
            &format!("en combat : utiliser l'attaque n° {}", arg(1)),
            &format!("in battle: use move #{}", arg(1)),
            &format!("せんとう：{} ばんめの わざを つかう", arg(1)),
        ),
        "run" => t(l, "fuir le combat sauvage", "run from the wild battle", "やせいの せんとうから にげる"),
        "catch" => t(l, "lancer une Poké Ball sur le Pokémon sauvage", "throw a Poké Ball at the wild Pokémon", "やせいの ポケモンに モンスターボールを なげる"),
        "press" => {
            let keys = cmd.trim_start_matches("press").trim().trim_matches('"');
            t(
                l,
                &format!("appuyer sur des touches : {keys} (up*3 = 3 fois haut, wait60 = attendre 1 s, hold:right:40 = tenir droite)"),
                &format!("press buttons: {keys} (up*3 = up three times, wait60 = wait 1 s, hold:right:40 = hold right)"),
                &format!("ボタンを おす：{keys}（up*3 = うえを 3かい、wait60 = 1びょう まつ、hold:right:40 = みぎを おしつづける）"),
            )
        }
        "save" => t(
            l,
            &format!("sauvegarder l'état du jeu sous « {} »", arg(1)),
            &format!("save the game state as \"{}\"", arg(1)),
            &format!("ゲームのじょうたいを「{}」として セーブ", arg(1)),
        ),
        "load" => t(
            l,
            &format!("recharger la sauvegarde « {} »", arg(1)),
            &format!("load the save \"{}\"", arg(1)),
            &format!("セーブ「{}」を よみこむ", arg(1)),
        ),
        "tick" => t(
            l,
            &format!("laisser tourner le jeu {} images (60 = 1 s)", arg(1)),
            &format!("let the game run {} frames (60 = 1 s)", arg(1)),
            &format!("ゲームを {} フレーム すすめる（60 = 1びょう）", arg(1)),
        ),
        other => t(l, &format!("commande « {other} »"), &format!("command \"{other}\""), &format!("コマンド「{other}」")),
    }
}

fn status_line(s: &str, l: L) -> Option<String> {
    static RE: OnceLock<Regex> = OnceLock::new();
    let re = RE.get_or_init(|| {
        Regex::new(r"^(.+?) \((\d+):(\d+)\) x=(-?\d+) y=(-?\d+) facing (\w+) \| \$(\d+) badges=(\d+) dex=(\d+) battle=(\d)").unwrap()
    });
    let c = re.captures(s)?;
    let dir = |d: &str| -> &str {
        match (d, l) {
            ("up", L::Fr) => "le haut",
            ("down", L::Fr) => "le bas",
            ("left", L::Fr) => "la gauche",
            ("right", L::Fr) => "la droite",
            ("up", L::Jp) => "うえ",
            ("down", L::Jp) => "した",
            ("left", L::Jp) => "ひだり",
            ("right", L::Jp) => "みぎ",
            ("up", _) => "up",
            ("down", _) => "down",
            ("left", _) => "left",
            _ => "right",
        }
    };
    let battle = match &c[10] {
        "0" => t(l, "pas de combat", "no battle", "せんとう なし"),
        "1" => t(l, "combat contre un Pokémon sauvage", "wild battle", "やせいの ポケモンと せんとう"),
        _ => t(l, "combat contre un dresseur", "trainer battle", "トレーナーと せんとう"),
    };
    Some(t(
        l,
        &format!(
            "réponse du jeu : carte {} (groupe {}, n° {}), case x={} y={}, regarde vers {}, {} ₽, {} badge(s), {} Pokémon attrapés, {battle}",
            &c[1], &c[2], &c[3], &c[4], &c[5], dir(&c[6]), &c[7], &c[8], &c[9]
        ),
        &format!(
            "game answer: map {} (group {}, #{}), cell x={} y={}, facing {}, ₽{}, {} badge(s), {} Pokémon caught, {battle}",
            &c[1], &c[2], &c[3], &c[4], &c[5], dir(&c[6]), &c[7], &c[8], &c[9]
        ),
        &format!(
            "ゲームの こたえ：マップ {}（グループ {}、{} ばん）、マス x={} y={}、{}を むいている、{} えん、バッジ {}こ、つかまえた ポケモン {}ひき、{battle}",
            &c[1], &c[2], &c[3], &c[4], &c[5], dir(&c[6]), &c[7], &c[8], &c[9]
        ),
    ))
}

fn message(s: &str, l: L) -> Option<String> {
    let m = s.trim_start_matches(">>").trim();
    let num = |re: &str| Regex::new(re).ok().and_then(|r| r.captures(m)).map(|c| c.iter().skip(1).map(|x| x.map(|x| x.as_str().to_string()).unwrap_or_default()).collect::<Vec<_>>());
    if m.chars().all(|c| c.is_ascii_digit() || c == ' ') && !m.is_empty() {
        return Some(t(l, "numéros des colonnes de la carte (coordonnée x)", "map column numbers (x coordinate)", "マップの れつ ばんごう（x ざひょう）"));
    }
    if let Some(v) = num(r"map changed.*after (\d+) steps") {
        return Some(t(
            l,
            &format!("la carte a changé après {} pas (porte, escalier ou sortie)", v[0]),
            &format!("the map changed after {} steps (door, stairs or exit)", v[0]),
            &format!("{} ほ あるいて マップが かわった（ドア・かいだん・でぐち）", v[0]),
        ));
    }
    if m.starts_with("map changed") {
        return Some(t(l, "la carte a changé (porte, escalier ou sortie)", "the map changed (door, stairs or exit)", "マップが かわった（ドア・かいだん・でぐち）"));
    }
    if let Some(v) = num(r"blocked after (\d+)/(\d+) steps going (\w+)") {
        return Some(t(
            l,
            &format!("bloqué : {} pas faits sur {} (obstacle vers {})", v[0], v[1], v[2]),
            &format!("blocked: {} of {} steps done (obstacle going {})", v[0], v[1], v[2]),
            &format!("すすめない：{} ほ／{} ほ（{} に しょうがいぶつ）", v[0], v[1], v[2]),
        ));
    }
    if m.starts_with("battle started") {
        return Some(t(l, "un combat a commencé pendant le déplacement", "a battle started while walking", "あるいている あいだに せんとうが はじまった"));
    }
    if let Some(v) = num(r"battle ended \((\w+)") {
        let what = match v[0].as_str() {
            "won" => t(l, "gagné", "won", "かち"),
            "fled" => t(l, "fuite réussie", "fled", "にげきった"),
            "caught" => t(l, "Pokémon capturé", "caught", "ポケモンを つかまえた"),
            "LOST" => t(l, "perdu (retour au Centre Pokémon)", "lost (back to the Pokémon Center)", "まけ（ポケモンセンターへ もどる）"),
            w => t(l, "perdu (retour au Centre Pokémon)", w, w),
        };
        return Some(t(l, &format!("fin du combat : {what}"), &format!("battle over: {what}"), &format!("せんとう おわり：{what}")));
    }
    if m.starts_with("interrupted by a dialogue") {
        return Some(t(l, "un dialogue s'est ouvert et a arrêté la marche", "a dialogue opened and stopped the walk", "かいわが はじまって あるくのを とめた"));
    }
    if let Some(v) = num(r"menu/choice visible \((\w+)\)") {
        return Some(t(
            l,
            &format!("un menu attend un choix ({})", v[0]),
            &format!("a menu waits for a choice ({})", v[0]),
            &format!("メニューが せんたくを まっている（{}）", v[0]),
        ));
    }
    if m.starts_with("saved") || m.starts_with("loaded") {
        return Some(t(l, "sauvegarde d'état faite / rechargée", "save state written / loaded", "セーブした／よみこんだ"));
    }
    if m.starts_with("arrived") || m.starts_with("walked") {
        return Some(t(l, "arrivé à destination", "reached the target", "もくてきちに ついた"));
    }
    if m.starts_with("closest reachable") {
        return Some(t(
            l,
            "case visée inaccessible d'ici : arrêté au plus près",
            "target not reachable from here: stopped as close as possible",
            "ここからは いけない マス：いちばん ちかくで とまった",
        ));
    }
    if m.starts_with("lu :") {
        return Some(t(l, "texte des dialogues que Claude a fait défiler", "dialogue text Claude went through", "Claude が すすめた かいわの テキスト"));
    }
    if m.starts_with("INTERRUPTED") || m.starts_with("PAUSED") {
        return Some(t(
            l,
            "commande interrompue : tu as pris la main (manette ou ordre immédiat)",
            "command interrupted: you took over (controller or immediate order)",
            "コマンド ちゅうだん：あなたが そうさした（コントローラーか そくじ めいれい）",
        ));
    }
    None
}

/// A ./g answer ("←" line): what its lines are (status line, enemy, message, error), else that it is the answer
/// sent back to Claude.
fn answer(body: &str, l: L, out: &mut Vec<String>) {
    for (i, line) in body.lines().enumerate() {
        let s = line.trim();
        let e = if i == 0 && status_line(s, l).is_some() {
            status_line(s, l)
        } else if s.starts_with("ENEMY") {
            Some(t(l, "le Pokémon adverse : espèce, types, niveau, PV", "the opposing Pokémon: species, types, level, HP", "あいての ポケモン：しゅるい・タイプ・レベル・HP"))
        } else if s.starts_with(">>") {
            message(s, l)
        } else if s.starts_with("ERROR") {
            Some(t(l, "erreur renvoyée par le jeu", "error from the game", "ゲームからの エラー"))
        } else {
            None
        };
        if let Some(e) = e {
            out.push(e);
        }
    }
    if out.is_empty() {
        out.push(t(l, "réponse renvoyée à Claude", "answer sent back to Claude", "Claude への こたえ"));
    }
}

/// The explanation of one feed line (its mark and text), or None when there is nothing useful to say.
pub fn explain(mark: &str, body: &str, lang: &str) -> Option<String> {
    let l = match lang {
        "en" => L::En,
        "jp" => L::Jp,
        _ => L::Fr,
    };
    let body = body.trim();
    let mut out: Vec<String> = Vec::new();
    match mark {
        "♦" if body.starts_with("./g") => {
            let cmds: Vec<String> = body.split("&&").map(|c| command(c.trim().trim_start_matches("./g").trim(), l)).collect();
            out.push(t(l, "Claude envoie au jeu : ", "Claude sends to the game: ", "Claude が ゲームに おくる：") + &cmds.join(&t(l, " ; puis ", "; then ", "、つぎに ")));
        }
        // (the window writes its lines in its own language: French or English)
        "♦" if ["ordre", "order", "immediate order"].iter().any(|w| body.to_lowercase().starts_with(w)) => out.push(t(l, "ton ordre, transmis à Claude", "your order, passed to Claude", "あなたの めいれい（Claude に つたえた）")),
        "♦" => out.push(t(l, "Claude utilise un outil", "Claude uses a tool", "Claude が ツールを つかう")),
        "←" => answer(body, l, &mut out),
        "~" => out.push(t(
            l,
            "résumé de la réflexion de Claude (ce qu'il pense avant d'agir)",
            "summary of Claude's thinking (what it considers before acting)",
            "Claude の かんがえの まとめ（こうどうの まえに かんがえる こと）",
        )),
        "»" if body.starts_with("Lit ") || body.starts_with("Reads ") => out.push(t(l, "Claude relit un de ses fichiers", "Claude reads one of its files", "Claude が じぶんの ファイルを よむ")),
        "»" if body.contains("memoire.md") => out.push(t(
            l,
            "Claude met à jour sa mémoire de partie (memoire.md), relue au début de chaque étape",
            "Claude updates its game memory (memoire.md), read again at the start of every step",
            "Claude が ゲームの メモ（memoire.md）を こうしん（ステップの はじめに よみなおす）",
        )),
        "»" => out.push(t(l, "ce que Claude écrit pour toi", "what Claude writes for you", "Claude が あなたに かいた こと")),
        "◘" if body.contains(" analyse ") || body.contains(" looks at ") => out.push(t(
            l,
            "Claude ouvre la capture d'écran du jeu, affichée juste après (une lecture d'image coûte des tokens)",
            "Claude opens the game screenshot, shown next (reading an image costs tokens)",
            "Claude が ゲームの スクリーンショットを ひらく（つぎに ひょうじ。がぞうを よむと トークンを つかう）",
        )),

        "◘" => out.push(t(l, "information du programme (réglage, état)", "program notice (setting, state)", "プログラムの おしらせ（せってい・じょうたい）")),
        "►" => out.push(t(
            l,
            "début d'une étape : un nouveau Claude démarre avec ses instructions (CLAUDE.md) et sa mémoire (memoire.md)",
            "step start: a new Claude starts with its instructions (CLAUDE.md) and its memory (memoire.md)",
            "ステップ かいし：あたらしい Claude が しじ（CLAUDE.md）と メモ（memoire.md）で スタート",
        )),
        "■" if body.contains(" $ ") => out.push(t(l, "fin d'étape : durée, coût, résumé de Claude", "step end: duration, cost, Claude's summary", "ステップ おわり：じかん・コスト・Claude の まとめ")),
        "■" => out.push(t(l, "étape arrêtée", "step stopped", "ステップ ていし")),
        "×" => out.push(t(l, "erreur ou limite atteinte", "error or limit reached", "エラー または げんかいに たっした")),
        _ => {}
    }
    (!out.is_empty()).then(|| out.join(" · "))
}
