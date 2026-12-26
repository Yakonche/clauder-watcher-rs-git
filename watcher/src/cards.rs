//! The "Partie" panel: where the player is, then one card per Pokémon in the style of the games' party
//! screens (party-menu icon, rounded HP bar with its "PV" tag, thin blue experience bar, type pills,
//! moves with PP), the opponent first during a battle. All of it in French or English (F10): the engine sends the
//! names in both languages whatever the ROM's (`fr` / `en`: moves, ability, nature, item; `map_fr` / `map_en`).

use crate::model::{col, hex};
use eframe::egui::{self, pos2, vec2, Align2, Color32, FontFamily, FontId, Painter, Rect, Stroke, StrokeKind, TextureId};
use serde_json::Value;

const CARD: Color32 = hex(0x1e2636);
const CARD_EDGE: Color32 = hex(0x465674);
const ENEMY_CARD: Color32 = hex(0x361e22);
const ENEMY_EDGE: Color32 = hex(0x804048);
/// the battle box's frame (sky blue) and its VS line
const BATTLE_EDGE: Color32 = hex(0x7ec8f0);
const VS_LINE: Color32 = hex(0xe8e8e8);
const ICON_BG: Color32 = hex(0x2c3a54);
const DIM: Color32 = hex(0x96a0b2);
const XP: Color32 = hex(0x40a0f8);

/// The HP bar's colour as the game of that generation picks it: from the bar's 48 pixels (hp × 48 / max, at least
/// 1 while HP is left), green / yellow / red. Gen 1 (pokered GetHealthBarColor) green from 27 px, yellow from 10;
/// Gen 2 (pokecrystal GetHPPal) green from 24, yellow from 10; Gen 3-5 (pokeemerald GetHPBarLevel, pokeplatinum
/// HealthBar_Color: above half, above a fifth) green from 25, yellow from 10.
fn hp_bar_colour(hp: f64, max_hp: f64, gen: i64) -> Color32 {
    [hex(0x58d080), hex(0xf8c838), hex(0xf04838)][hp_level(hp, max_hp, gen)]
}

/// 0 green, 1 yellow, 2 red: hp_bar_colour's level (also the party icons' pace, which the games take from it).
fn hp_level(hp: f64, max_hp: f64, gen: i64) -> usize {
    if max_hp <= 0.0 || hp <= 0.0 {
        return 2;
    }
    let px = ((hp * 48.0 / max_hp).floor() as i64).max(1);
    let green = match gen {
        1 => 27,
        2 => 24,
        _ => 25,
    };
    if px >= green {
        0
    } else if px >= 10 {
        1
    } else {
        2
    }
}

fn hp_colour(frac: f32) -> Color32 {
    if frac > 0.5 {
        hex(0x58d080)
    } else if frac > 0.2 {
        hex(0xf8c838)
    } else {
        hex(0xf04838)
    }
}

pub(crate) fn type_colour(t: &str) -> Color32 {
    hex(match t {
        "NORMAL" => 0xa8a878,
        "FIGHTING" => 0xc03028,
        "FLYING" => 0xa890f0,
        "POISON" => 0xa040a0,
        "GROUND" => 0xe0c068,
        "ROCK" => 0xb8a038,
        "BUG" => 0xa8b820,
        "GHOST" => 0x705898,
        "FIRE" => 0xf08030,
        "WATER" => 0x6890f0,
        "GRASS" => 0x78c850,
        "ELECTRIC" => 0xf8d030,
        "PSYCHIC" => 0xf85888,
        "ICE" => 0x98d8d8,
        "DRAGON" => 0x7038f8,
        "STEEL" => 0xb8b8d0,
        "DARK" => 0x705848,
        _ => 0x68a090,
    })
}

fn type_fr(t: &str) -> &str {
    match t {
        "NORMAL" => "Normal",
        "FIGHTING" => "Combat",
        "FLYING" => "Vol",
        "POISON" => "Poison",
        "GROUND" => "Sol",
        "ROCK" => "Roche",
        "BUG" => "Insecte",
        "GHOST" => "Spectre",
        "FIRE" => "Feu",
        "WATER" => "Eau",
        "GRASS" => "Plante",
        "ELECTRIC" => "Élec",
        "PSYCHIC" => "Psy",
        "ICE" => "Glace",
        "DRAGON" => "Dragon",
        "STEEL" => "Acier",
        "DARK" => "Ténèbres",
        other => other,
    }
}

/// The type's name in the panel's language (`short`: at most 6 letters, for the move pills).
pub(crate) fn type_name(t: &str, lang: &str, short: bool) -> String {
    if lang == "jp" {
        return match t {
            "NORMAL" => "ノーマル", "FIGHTING" => "かくとう", "FLYING" => "ひこう", "POISON" => "どく", "GROUND" => "じめん",
            "ROCK" => "いわ", "BUG" => "むし", "GHOST" => "ゴースト", "STEEL" => "はがね", "FIRE" => "ほのお",
            "WATER" => "みず", "GRASS" => "くさ", "ELECTRIC" => "でんき", "PSYCHIC" => "エスパー", "ICE" => "こおり",
            "DRAGON" => "ドラゴン", "DARK" => "あく", other => other,
        }
        .to_string();
    }
    let en = lang == "en";
    if !en {
        let s = type_fr(t);
        return if short { s.chars().take(6).collect() } else { s.to_string() };
    }
    match (t, short) {
        ("FIGHTING", true) => "Fight".into(),
        ("ELECTRIC", true) => "Elec".into(),
        ("PSYCHIC", true) => "Psych".into(),
        _ => title_case(t),
    }
}

fn status<'a>(s: &'a str, lang: &str) -> (&'a str, Color32) {
    let code = s.split_whitespace().next().unwrap_or("");
    let (fr, jp, c) = match code {
        "PSN" => ("PSN", "どく", hex(0xa040a0)),
        "BRN" => ("BRU", "やけど", hex(0xf08030)),
        "FRZ" => ("GEL", "こおり", hex(0x68c8d8)),
        "PAR" => ("PAR", "まひ", hex(0xd8b020)),
        "SLP" => ("SOM", "ねむり", hex(0x8a8a8a)),
        other => (other, other, hex(0x888888)),
    };
    (tr(lang, fr, code, jp), c)
}

/// The panel's word in its language: French, English or Japanese (the Japanese Green).
fn tr<'a>(lang: &str, fr: &'a str, en: &'a str, jp: &'a str) -> &'a str {
    match lang {
        "en" => en,
        "jp" => jp,
        _ => fr,
    }
}

/// A badge (English name from the engine) in the panel's language.
fn badge<'a>(b: &'a str, lang: &str) -> &'a str {
    if lang == "en" {
        return b;
    }
    if lang == "jp" {
        return match b {
            "Boulder" => "グレー", "Cascade" => "ブルー", "Thunder" => "オレンジ", "Rainbow" => "レインボー",
            "Soul" => "ピンク", "Marsh" => "ゴールド", "Volcano" => "クリムゾン", "Earth" => "グリーン", other => other,
        };
    }
    match b {
        "Stone" | "Boulder" => "Roche",
        "Knuckle" => "Poing",
        "Heat" => "Chaleur",
        "Feather" => "Plume",
        "Mind" => "Esprit",
        "Rain" => "Pluie",
        "Thunder" => "Foudre",
        "Rainbow" => "Prisme",
        "Soul" => "Âme",
        "Marsh" => "Marais",
        "Volcano" => "Volcan",
        "Earth" => "Terre",
        "Zephyr" => "Zéphyr",
        "Hive" => "Essaim",
        "Plain" => "Plaine",
        "Fog" => "Brume",
        "Storm" => "Choc",
        "Mineral" => "Minéral",
        "Rising" => "Lever",
        other => other,
    }
}

/// "+Vit −AtqS" (the engine's French stat names) -> "+Spe −SpA".
fn nature_effect_en(s: &str) -> String {
    s.split(' ')
        .map(|tok| {
            let mut c = tok.chars();
            let sign = c.next().map(String::from).unwrap_or_default();
            let stat = match c.as_str() {
                "Atq" => "Atk",
                "Déf" => "Def",
                "Vit" => "Spe",
                "AtqS" => "SpA",
                "DéfS" => "SpD",
                other => other,
            };
            sign + stat
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn bold(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name("bold".into()))
}

fn regular(size: f32) -> FontId {
    FontId::new(size, FontFamily::Proportional)
}

fn title_case(s: &str) -> String {
    s.split(' ')
        .map(|w| {
            let mut c = w.chars();
            match c.next() {
                Some(f) => f.to_uppercase().collect::<String>() + &c.as_str().to_lowercase(),
                None => String::new(),
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

struct Pen<'a> {
    p: &'a Painter,
}

impl Pen<'_> {
    /// Text whose left edge is x and vertical centre y; returns its width.
    fn text(&self, x: f32, y: f32, s: &str, font: FontId, c: Color32) -> f32 {
        self.p.text(pos2(x, y), Align2::LEFT_CENTER, s, font, c).width()
    }

    fn text_right(&self, x: f32, y: f32, s: &str, font: FontId, c: Color32) -> f32 {
        self.p.text(pos2(x, y), Align2::RIGHT_CENTER, s, font, c).width()
    }

    fn width(&self, s: &str, font: FontId) -> f32 {
        self.p.layout_no_wrap(s.to_string(), font, Color32::WHITE).size().x
    }

    /// A rounded label; returns its right edge.
    fn pill(&self, x: f32, y: f32, label: &str, fill: Color32, font: FontId, h: f32, pad: f32, text: Color32) -> f32 {
        let w = self.width(label, font.clone()) + 2.0 * pad;
        self.p.rect_filled(Rect::from_min_size(pos2(x, y), vec2(w, h)), h / 2.0, fill);
        self.text(x + pad, y + h / 2.0, label, font, text);
        x + w
    }

    /// Game-style bar: optional dark tag ("PV"), then a rounded track with a light rim and the fill.
    fn bar(&self, mut x: f32, y: f32, mut w: f32, h: f32, frac: f32, fill: Color32, tag: Option<(&str, FontId)>) {
        if let Some((label, font)) = tag {
            let tw = self.width(label, font.clone()) + 10.0;
            self.p.rect_filled(Rect::from_min_size(pos2(x, y - 2.0), vec2(tw + h, h + 4.0)), (h + 4.0) / 2.0, hex(0x282830));
            self.text(x + 5.0, y + h / 2.0, label, font, col::GOLD);
            x += tw;
            w -= tw;
        }
        let track = Rect::from_min_size(pos2(x, y), vec2(w.max(h), h));
        self.p.rect_filled(track, h / 2.0, hex(0x1c1c20));
        self.p.rect_stroke(track, h / 2.0, Stroke::new(1.0, hex(0xe1e1e1)), StrokeKind::Inside);
        let inner = frac.clamp(0.0, 1.0) * (w - 4.0);
        if inner > 0.0 {
            let r = Rect::from_min_size(pos2(x + 2.0, y + 2.0), vec2(inner.max(h - 4.0), h - 4.0));
            self.p.rect_filled(r, (h - 4.0) / 2.0, fill);
        }
    }
}

/// The name shown for a Pokémon: its nickname if it has one, else the species in the chosen language.
fn names(mon: &Value, lang: &str) -> (String, Option<String>) {
    let species = mon["species"].as_str().unwrap_or("?");
    let key = match lang {
        "en" => "name_en",
        "jp" => "name_jp",
        _ => "name_fr",
    };
    let local = mon[key].as_str().unwrap_or(species).to_string();
    let nick = mon["nick"].as_str().unwrap_or("");
    if nick.is_empty() || nick.to_uppercase() == species.to_uppercase() {
        (local, None)
    } else {
        (nick.to_string(), Some(local))
    }
}

/// Which cards are unfolded: the Pokémon's uid ("enemy:" + its uid for the opponent's). A click folds / unfolds.
#[derive(Default)]
pub struct Fold {
    pub open: std::collections::HashSet<String>,
    /// the cards unfolded by the battle (the Pokémon on the field): folded again when they leave it
    pub auto: std::collections::HashSet<String>,
    /// the opponents of the battle going on or just over (their keys), whether a battle was on at the last frame,
    /// and the last battle's opponents hidden at the start of the next one (with when it started): the game keeps
    /// the old opponent in memory for a moment, a K.O. card with an empty bar
    pub last_foes: std::collections::HashSet<String>,
    pub was_battle: bool,
    pub stale: Option<(std::collections::HashSet<String>, f64)>,
}

/// Seconds a card takes to slide to its new place (team order changed) or to fold / unfold.
const SLIDE: f32 = 0.35;

/// Which of a party icon's two frames shows now, as in the games' POKéMON menu: the frames swap faster when the
/// Pokémon is in good shape. Ticks (1/60 s) a frame stays: Gen 1 `PartyMonSpeeds` (green, yellow, red HP bar, one
/// more off a Super Game Boy), Gen 2 the party icon's 8 ticks plus `SetPartyMonIconAnimSpeed`'s offsets, Gen 3 and
/// later `sMonIconAnims` (full, green, yellow, red, fainted).
fn second_frame(time: f64, generation: i64, hp: i64, max: i64) -> bool {
    let ratio = if max > 0 { hp as f64 / max as f64 } else { 1.0 };
    // (the HP bar's colour as the game works it out: hp_level)
    let level = if max > 0 { hp_level(hp as f64, max as f64, generation) } else { 0 };
    let (yellow, red) = (level == 1, level == 2);
    let ticks = match generation {
        1 => [6.0, 17.0, 33.0][level],
        2 => [8.0, 72.0, 136.0][level],
        _ if hp <= 0 && max > 0 => 29.0,
        _ if red => 22.0,
        _ if yellow => 14.0,
        _ if ratio < 1.0 => 8.0,
        _ => 6.0,
    };
    (time * 60.0 / ticks) as i64 % 2 == 1
}

/// `anim`: the party icons move (their second frame, <dex>b.png beside the first, when the game has one).
pub fn draw(ui: &mut egui::Ui, g: &Value, lang: &str, fold: &mut Fold, anim: bool, icon: &mut dyn FnMut(&str) -> Option<(TextureId, [usize; 2])>) {
    let rect = ui.available_rect_before_wrap();
    let anim = anim.then(|| g["gen"].as_i64().unwrap_or(3));
    if g.get("map").is_none() {
        let p = ui.painter_at(rect);
        let wait = tr(lang, "en attente de l'émulateur…", "waiting for the emulator…", "エミュレーターを まっています…");
        Pen { p: &p }.text(rect.left() + 10.0, rect.top() + 16.0, wait, regular(15.0), DIM);
        return;
    }
    let w = rect.width();
    let s = (w / 560.0).clamp(0.8, 1.6);
    // where the player is, then the gym badges won on their own labelled rows (on the info line they ran out
    // of the panel and read like types)
    let badges: Vec<&str> = g["badges"].as_array().into_iter().flatten().map(|b| badge(b.as_str().unwrap_or("?"), lang)).collect();
    let (pill_font, pill_h, pill_pad, pill_gap) = (bold(11.0 * s), 16.0 * s, 5.0, 4.0);
    let label_font = regular(13.0 * s);
    let badge_label = tr(lang, "Badges", "Badges", "バッジ");
    let label_w = ui.fonts(|f| f.layout_no_wrap(badge_label.into(), label_font.clone(), Color32::WHITE).size().x) + 10.0;
    let mut badge_rows: Vec<Vec<(&str, f32)>> = Vec::new();
    let room = w - 20.0 - label_w;
    let mut used = f32::MAX;
    for b in &badges {
        let bw = ui.fonts(|f| f.layout_no_wrap(b.to_string(), pill_font.clone(), Color32::WHITE).size().x) + 2.0 * pill_pad;
        if used + bw > room {
            badge_rows.push(Vec::new());
            used = 0.0;
        }
        badge_rows.last_mut().unwrap().push((b, bw));
        used += bw + pill_gap;
    }
    let row_h = pill_h + 4.0 * s;
    let (head, _) = ui.allocate_exact_size(vec2(w, 50.0 * s + badge_rows.len() as f32 * row_h), egui::Sense::hover());
    {
        let p = ui.painter_at(head);
        let pen = Pen { p: &p };
        let (x0, mut y) = (head.left(), head.top() + 4.0);
        let place = g[tr(lang, "map_fr", "map_en", "map_jp")].as_str().or(g["map"].as_str()).unwrap_or("?");
        pen.text(x0 + 10.0, y + 11.0 * s, place, bold(18.0 * s), col::GOLD);
        y += 24.0 * s;
        let mut info = format!(
            "({}, {})   {} ₽   Pokédex {}",
            g["x"],
            g["y"],
            g["money"].as_i64().unwrap_or(0),
            g["dex_owned"].as_i64().unwrap_or(0)
        );
        if let Some(t) = g["playtime"].as_array() {
            let (h, m) = (t[0].as_i64().unwrap_or(0), t.get(1).and_then(Value::as_i64).unwrap_or(0));
            info += &match lang {
                "en" => format!("   Play time {h}:{m:02}"),
                "jp" => format!("   プレイじかん {h}:{m:02}"),
                _ => format!("   Temps de jeu {h} h {m:02}"),
            };
        }
        pen.text(x0 + 10.0, y + 9.0 * s, &info, regular(14.0 * s), DIM);
        y += 22.0 * s;
        for (i, row) in badge_rows.iter().enumerate() {
            if i == 0 {
                pen.text(x0 + 10.0, y + pill_h / 2.0, badge_label, label_font.clone(), DIM);
            }
            let mut bx = x0 + 10.0 + label_w;
            for (b, _) in row {
                bx = pen.pill(bx, y, b, hex(0xe5c07b), pill_font.clone(), pill_h, pill_pad, Color32::BLACK) + pill_gap;
            }
            y += row_h;
        }
    }
    ui.add_space(2.0);
    // the cards: opponent first, then the team; each keyed by its Pokémon so it slides when the order changes.
    // (key, Pokémon, battle kind for an opponent's, in the battle box)
    let mut items: Vec<(String, &Value, Option<&str>, bool)> = Vec::new();
    // (plural in a double battle, Gen 3 on: two opponents on the field)
    let double = g["enemies"].as_array().is_some_and(|a| a.iter().filter(|e| e.is_object()).count() >= 2);
    let kind = match (g["battle"].as_i64(), double) {
        (Some(1), false) => tr(lang, "sauvage", "wild", "やせい"),
        (Some(1), true) => tr(lang, "sauvages", "wild", "やせい"),
        (Some(2), false) => tr(lang, "dresseur", "trainer", "トレーナー"),
        (Some(2), true) => tr(lang, "dresseurs", "trainers", "トレーナー"),
        _ => "",
    };
    let in_battle = g["battle"].as_i64().unwrap_or(0) != 0;
    // the opponent's Pokémon on the field (two in a double battle), keyed by which Pokémon it is: a new one
    // sent out is a new card
    let foes: Vec<&Value> = match g["enemies"].as_array() {
        Some(a) => a.iter().filter(|e| e.is_object()).collect(),
        None => [&g["enemy"]].into_iter().filter(|e| e.is_object()).collect(),
    };
    // a battle that starts: the last one's opponents still read are not shown (up to 10 s, or until another one
    // is read)
    let now = ui.ctx().input(|i| i.time);
    if in_battle && !fold.was_battle {
        fold.stale = Some((std::mem::take(&mut fold.last_foes), now));
    }
    fold.was_battle = in_battle;
    let mut shown_foes = std::collections::HashSet::new();
    for (i, e) in foes.into_iter().enumerate() {
        let key = format!("enemy:{}", e["uid"].as_str().map(str::to_string).unwrap_or_else(|| format!("{i}:{}:{}", e["species"], e["level"])));
        if let Some((old, t0)) = &fold.stale {
            if old.contains(&key) && now - t0 < 10.0 {
                continue;
            }
        }
        shown_foes.insert(key.clone());
        items.push((key, e, Some(kind), in_battle));
    }
    if in_battle && !shown_foes.is_empty() {
        // (a new opponent read: the old ones are no longer kept back)
        if fold.stale.as_ref().is_some_and(|(old, _)| !shown_foes.is_subset(old)) {
            fold.stale = None;
        }
        fold.last_foes.extend(shown_foes);
    }
    // during a battle: the team's Pokémon on the field in the battle box with the opponent's, then the others in
    // party order, the K.O. ones last (a fainted one still in its battle slot until replaced counts as K.O.);
    // out of battle, party order
    // (K.O. once the game's bar is empty too: the card does not leave the battle box while its bar still drains)
    let ko = |mon: &Value| mon["hp"].as_i64() == Some(0) && mon["hp_shown"].as_i64().unwrap_or(0) == 0;
    let fights = |mon: &Value| in_battle && mon["active"].as_bool() == Some(true) && !ko(mon);
    let mut team: Vec<(usize, &Value)> = g["party"].as_array().into_iter().flatten().enumerate().collect();
    if in_battle {
        team.sort_by_key(|(i, mon)| (if fights(mon) { 0 } else if ko(mon) { 2 } else { 1 }, *i));
    }
    for (i, mon) in team {
        let mut key = mon["uid"].as_str().map(str::to_string).unwrap_or_else(|| format!("{i}:{}", mon["species"]));
        while items.iter().any(|(k, _, _, _)| *k == key) {
            key.push('+'); // two identical ids (should not happen): keep them apart
        }
        items.push((key, mon, None, fights(mon)));
    }
    // during a battle the cards of the Pokémon on the field unfold by themselves (theirs and the opponent's),
    // and fold again when they leave it (switch, faint, end of battle); a click still folds / unfolds any card.
    // A wild opponent's stays folded (its moves, opened by a click), but while a catch is tried: the engine sends
    // `balls` then (game_peek.peek_balls), shown under its card
    let wild = g["battle"].as_i64() == Some(1);
    let catching = wild && g["balls"].as_array().is_some_and(|b| !b.is_empty());
    let fighting: std::collections::HashSet<String> =
        items.iter().filter(|it| it.3 && !(wild && it.2.is_some() && !catching)).map(|it| it.0.clone()).collect();
    if fighting != fold.auto {
        for k in fold.auto.difference(&fighting) {
            fold.open.remove(k);
        }
        for k in fighting.difference(&fold.auto) {
            fold.open.insert(k.clone());
        }
        fold.auto = fighting;
    }
    // a wild battle: the balls of the bag with their chance per throw, under the opponent's card (the engine's
    // `balls` rows, the same as the agent's BALLS block)
    let no_balls: Vec<Value> = Vec::new();
    let balls: &[Value] = g["balls"].as_array().filter(|_| g["battle"].as_i64() == Some(1)).unwrap_or(&no_balls);
    let first_foe = items.first().filter(|it| it.2.is_some()).map(|it| it.0.clone());
    let balls_of = |key: &str| if first_foe.as_deref() == Some(key) { balls } else { &[] };
    let ctx = ui.ctx().clone();
    // "Combat · Dresseur" / "Combat · Sauvage", plural in a double battle (the opponents' cards carry no pill)
    let kind_title = match (g["battle"].as_i64(), double) {
        (Some(1), false) => tr(lang, "Sauvage", "Wild", "やせい"),
        (Some(1), true) => tr(lang, "Sauvages", "Wild", "やせい"),
        (Some(2), false) => tr(lang, "Dresseur", "Trainer", "トレーナー"),
        (Some(2), true) => tr(lang, "Dresseurs", "Trainers", "トレーナー"),
        _ => "",
    };
    let battle_title = format!("{}{}", tr(lang, "Combat", "Battle", "たたかい"), if kind_title.is_empty() { String::new() } else { format!(" · {kind_title}") });
    egui::ScrollArea::vertical().id_salt("team").auto_shrink([false, false]).show(ui, |ui| {
        let w = ui.available_width();
        let gap = 8.0 * s;
        // the battle box: a titled frame around the cards in it (title on its top line), the cards inset
        let (box_top, box_bottom, inset) = (16.0 * s, 10.0 * s, 10.0 * s);
        // inside it, a line with "VS" in its middle between the opponent's cards and the team's
        let vs_h = 22.0 * s;
        let mut layout = Vec::new();
        let mut y = 0.0;
        let (mut was_boxed, mut was_foe) = (false, false);
        for (key, mon, enemy, boxed) in &items {
            if *boxed && !was_boxed {
                y += box_top;
            } else if !*boxed && was_boxed {
                y += box_bottom;
            } else if *boxed && enemy.is_none() && was_foe {
                y += vs_h - gap; // the first of the team in the box, after the opponent's
            }
            was_boxed = *boxed;
            was_foe = *boxed && enemy.is_some();
            let open = fold.open.contains(key);
            let target_h = card_height(mon, s, enemy.is_some(), open, balls_of(key).len());
            let shown_h = ctx.animate_value_with_time(egui::Id::new(("card-h", key)), target_h, SLIDE);
            let shown_y = ctx.animate_value_with_time(egui::Id::new(("card-y", key)), y, SLIDE);
            let shown_in = ctx.animate_value_with_time(egui::Id::new(("card-in", key)), if *boxed { inset } else { 0.0 }, SLIDE);
            layout.push((shown_y, shown_h, shown_in));
            y += target_h + gap;
        }
        if was_boxed {
            y += box_bottom;
        }
        let (area, _) = ui.allocate_exact_size(vec2(w, y.max(1.0)), egui::Sense::hover());
        battle_frame(ui, g, lang, s, area, &items, &layout, (box_top, box_bottom), &battle_title);
        for ((key, mon, enemy, _), (cy, ch, cin)) in items.iter().zip(layout) {
            let box_ = Rect::from_min_size(pos2(area.left() + 6.0 + cin, area.top() + cy), vec2(w - 12.0 - 2.0 * cin, ch));
            let resp = ui.interact(box_, egui::Id::new(("card", key)), egui::Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand);
            if resp.clicked() && !fold.open.remove(key) {
                fold.open.insert(key.clone());
            }
            let p = ui.painter().with_clip_rect(box_.intersect(ui.clip_rect()));
            let open = fold.open.contains(key);
            card(&Pen { p: &p }, box_, mon, s, *enemy, open, resp.hovered(), lang, anim, g["gen"].as_i64().unwrap_or(3), !balls_of(key).is_empty(), true, icon);
            if open {
                ball_rows(&Pen { p: &p }, box_, balls_of(key), s, lang);
            }
        }
    });
}

/// The battle box's frame, around where the boxed cards are now (it follows them while they slide): its title, a
/// trainer's party balls, the VS line. `items` and `layout` as `draw` lays the cards out; `(box_top, box_bottom)`
/// the box's margins above and below its cards.
#[allow(clippy::too_many_arguments)]
fn battle_frame(
    ui: &egui::Ui,
    g: &Value,
    lang: &str,
    s: f32,
    area: Rect,
    items: &[(String, &Value, Option<&str>, bool)],
    layout: &[(f32, f32, f32)],
    (box_top, box_bottom): (f32, f32),
    battle_title: &str,
) {
    let boxed: Vec<_> = items.iter().zip(layout).filter(|(it, _)| it.3).map(|(_, l)| *l).collect();
    let (Some(top), Some(bottom)) = (
        boxed.iter().map(|l| l.0).reduce(f32::min),
        boxed.iter().map(|l| l.0 + l.1).reduce(f32::max),
    ) else {
        return;
    };
    let frame = Rect::from_min_max(
        pos2(area.left() + 2.0, area.top() + top - box_top + 6.0 * s),
        pos2(area.right() - 2.0, area.top() + bottom + box_bottom - 2.0 * s),
    );
    let p = ui.painter().with_clip_rect(ui.clip_rect());
    p.rect_stroke(frame, 12.0 * s, Stroke::new(1.5, BATTLE_EDGE), StrokeKind::Inside);
    let galley = p.layout_no_wrap(battle_title.to_string(), bold(13.0 * s), col::RED);
    let at = pos2(frame.left() + 16.0 * s, frame.top() - galley.size().y / 2.0);
    p.rect_filled(Rect::from_min_size(at - vec2(5.0, 0.0), galley.size() + vec2(10.0, 0.0)), 0.0, col::BG);
    let title_end = at.x + galley.size().x;
    p.galley(at, galley, col::RED);
    foe_party_balls(ui, &p, g, lang, s, frame, title_end);
    // the VS line, halfway between the opponent's last card and the team's first (as they are now)
    let side = |foe: bool| items.iter().zip(layout).filter(move |(it, _)| it.3 && it.2.is_some() == foe).map(|(_, l)| *l);
    if let (Some(foe_end), Some(team_top)) = (side(true).map(|l| l.0 + l.1).reduce(f32::max), side(false).map(|l| l.0).reduce(f32::min)) {
        let ly = area.top() + (foe_end + team_top) / 2.0;
        p.line_segment([pos2(frame.left() + 14.0 * s, ly), pos2(frame.right() - 14.0 * s, ly)], Stroke::new(1.5, VS_LINE));
        let vs = p.layout_no_wrap("VS".into(), bold(14.0 * s), col::GOLD);
        let at = pos2(frame.center().x - vs.size().x / 2.0, ly - vs.size().y / 2.0);
        p.rect_filled(Rect::from_min_size(at - vec2(8.0, 0.0), vs.size() + vec2(16.0, 0.0)), 0.0, col::BG);
        p.galley(at, vs, col::GOLD);
    }
}

/// A trainer's battle: one ball per Pokémon of his party after the battle box's title (ending at `title_end` on the
/// frame's top line), as the game shows them (grey: K.O.).
fn foe_party_balls(ui: &egui::Ui, p: &Painter, g: &Value, lang: &str, s: f32, frame: Rect, title_end: f32) {
    let foe_balls: Vec<&str> = if g["battle"].as_i64() == Some(2) {
        g["foe_party"].as_array().map(|a| a.iter().filter_map(Value::as_str).collect()).unwrap_or_default()
    } else {
        Vec::new()
    };
    if foe_balls.is_empty() {
        return;
    }
    let (r, step) = (5.5 * s, 15.0 * s);
    let x0 = title_end + 10.0 * s;
    // (its background joins the title's, so the frame's line does not show between them)
    let row = Rect::from_min_max(pos2(title_end + 5.0, frame.top() - r - 2.0 * s), pos2(x0 + step * foe_balls.len() as f32, frame.top() + r + 2.0 * s));
    p.rect_filled(row, 0.0, col::BG);
    for (k, state) in foe_balls.iter().enumerate() {
        party_ball(p, pos2(x0 + r + step * k as f32, frame.top()), r, state);
    }
    let ko = foe_balls.iter().filter(|b| **b == "ko").count();
    let n = foe_balls.len();
    ui.interact(row, egui::Id::new("foe-balls"), egui::Sense::hover()).on_hover_text(match lang {
        "en" => format!("the trainer's team: {n} Pokémon, {ko} fainted"),
        "jp" => format!("あいての てもち: {n}ひき（ひんし {ko}）"),
        _ => format!("l'équipe du dresseur : {n} Pokémon, {ko} K.O."),
    });
}

/// Height of a card, folded (icon, name, level, types, HP, experience) or unfolded (stats, ability, moves…).
/// One ball of a trainer's party (the engine's `foe_party`): "ok" red and white, "status" amber and white,
/// "ko" grey, as the games grey a fainted Pokémon's ball.
fn party_ball(p: &Painter, c: egui::Pos2, r: f32, state: &str) {
    let (top, bottom, line) = match state {
        "ko" => (hex(0x4a4f57), hex(0x6b7079), hex(0x2a2d33)),
        "status" => (hex(0xd89a2b), hex(0xf2efe6), hex(0x1a1a1a)),
        _ => (hex(0xe0453a), hex(0xf2efe6), hex(0x1a1a1a)),
    };
    p.circle_filled(c, r, bottom);
    let arc: Vec<egui::Pos2> = (0..=16)
        .map(|k| {
            let a = std::f32::consts::PI * (1.0 + k as f32 / 16.0);
            pos2(c.x + r * a.cos(), c.y + r * a.sin())
        })
        .collect();
    p.add(egui::Shape::convex_polygon(arc, top, Stroke::NONE));
    p.line_segment([pos2(c.x - r, c.y), pos2(c.x + r, c.y)], Stroke::new((r * 0.22).max(1.0), line));
    p.circle_stroke(c, r, Stroke::new((r * 0.18).max(1.0), line));
    p.circle_filled(c, r * 0.32, bottom);
    p.circle_stroke(c, r * 0.32, Stroke::new((r * 0.16).max(1.0), line));
}

/// A shiny's mark: three gold four-point stars twinkling out of step (the sparkles the games show as a shiny comes
/// out), in a `size` square from `at`; returns its right edge. Keeps the window repainting while one is shown.
fn shiny_sparkles(p: &Painter, at: egui::Pos2, size: f32) -> f32 {
    let t = p.ctx().input(|i| i.time) as f32;
    p.ctx().request_repaint_after(std::time::Duration::from_millis(40));
    // (centre as a share of the square, radius as a share of its side, phase)
    for (x, y, r, phase) in [(0.42, 0.58, 0.40, 0.0), (0.86, 0.22, 0.20, 2.1), (0.12, 0.16, 0.15, 4.2)] {
        let twinkle = 0.5 + 0.5 * (t * std::f32::consts::TAU / 1.4 + phase).sin();   // (0..1, a 1.4 s cycle)
        let c = at + vec2(x * size, y * size);
        let rad = r * size * (0.55 + 0.45 * twinkle);
        star4(p, c, rad, col::GOLD.gamma_multiply(0.6 + 0.4 * twinkle));
        if r > 0.3 {
            p.circle_filled(c, rad * 0.18, Color32::from_white_alpha((150.0 + 105.0 * twinkle) as u8));   // (its glint)
        }
    }
    at.x + size
}

/// A four-point star (not convex: drawn as triangles from its centre), centre c, radius r.
fn star4(p: &Painter, c: egui::Pos2, r: f32, colour: Color32) {
    let k = r * 0.3;
    let pts = [c + vec2(0.0, -r), c + vec2(k, -k), c + vec2(r, 0.0), c + vec2(k, k), c + vec2(0.0, r), c + vec2(-k, k), c + vec2(-r, 0.0), c + vec2(-k, -k)];
    for i in 0..8 {
        p.add(egui::Shape::convex_polygon(vec![c, pts[i], pts[(i + 1) % 8]], colour, Stroke::NONE));
    }
}

/// The Pokérus pill's colour (the games' summary pages write PKRS in purple).
const PKRS: Color32 = Color32::from_rgb(0xd0, 0x70, 0xf0);
/// A card's HP bar: seconds to drain to a new HP (the games drain theirs in about that long)...
const HP_SLIDE_SECS: f32 = 0.7;
/// ... or to follow the game's own bar (`hp_shown`) from one look at the game to the next (worker::poll_game, 250 ms).
const HP_FOLLOW_SECS: f32 = 0.25;

/// A Pokémon cured of Pokérus: a small purple smiling face (the summary page's mark from Gen 3), centre c, radius r.
fn pokerus_cured(p: &Painter, c: egui::Pos2, r: f32) {
    let ink = Color32::from_rgb(0x2a, 0x1a, 0x38);
    p.circle_filled(c, r, PKRS);
    p.circle_stroke(c, r, Stroke::new((r * 0.12).max(1.0), ink));
    for dx in [-0.35, 0.35] {
        p.circle_filled(c + vec2(dx * r, -0.25 * r), (r * 0.13).max(1.0), ink);
    }
    let smile: Vec<egui::Pos2> = (0..=10)
        .map(|k| {
            let a = std::f32::consts::PI * (0.15 + 0.7 * k as f32 / 10.0);
            pos2(c.x + 0.5 * r * a.cos(), c.y + 0.05 * r + 0.45 * r * a.sin())
        })
        .collect();
    p.add(egui::Shape::line(smile, Stroke::new((r * 0.14).max(1.0), ink)));
}

fn card_height(mon: &Value, s: f32, is_enemy: bool, open: bool, balls: usize) -> f32 {
    let (pad, line) = (10.0 * s, 22.0 * s);
    let txt = |k: &str| mon[k].as_str().unwrap_or("").to_string();
    let mut h = pad * 2.0 + line + 20.0 * s;
    if !is_enemy {
        h += 12.0 * s; // experience
    }
    if open {
        h += balls_height(balls, s); // (the balls' table: folded away with the rest)
        let rows = mon["moves"].as_array().map(|m| m.len()).unwrap_or(0).div_ceil(2) as f32;
        h += rows * 21.0 * s;
        if mon["stats"].is_object() {
            h += 18.0 * s;
        }
        if !txt("ability").is_empty() || !txt("nature").is_empty() || !txt("item").is_empty() {
            h += 18.0 * s;
        }
    }
    h
}

/// Height of a ball row and of the whole table (a rule, a title line, the rows) at the bottom of a card.
const BALL_ROW: f32 = 17.0;
fn balls_height(rows: usize, s: f32) -> f32 {
    if rows == 0 { 0.0 } else { (8.0 + BALL_ROW * (rows as f32 + 1.0)) * s }
}

/// The balls of the bag against this wild Pokémon, at the bottom of its card: name and number, the ball's
/// multiplier now with its condition, the chance of capture per throw. The one the agent's `catch` throws by
/// itself is marked in gold; the Master Ball is never that one (kept for legendaries).
fn ball_rows(pen: &Pen, box_: Rect, balls: &[Value], s: f32, lang: &str) {
    if balls.is_empty() {
        return;
    }
    let (pad, row) = (10.0 * s, BALL_ROW * s);
    let (left, right) = (box_.left() + pad, box_.right() - pad);
    let top = box_.bottom() - pad - balls_height(balls.len(), s) + 8.0 * s;
    let (f_small, f_tiny) = (regular(13.0 * s), bold(11.0 * s));
    pen.p.line_segment([pos2(left, top - 3.0 * s), pos2(right, top - 3.0 * s)], Stroke::new(1.0, ENEMY_EDGE));
    let mut y = top + row / 2.0;
    pen.text(left, y, tr(lang, "BALLS", "BALLS", "ボール"), f_tiny.clone(), DIM);
    pen.text_right(right, y, tr(lang, "chance par lancer", "chance per throw", "つかまえる かくりつ"), f_tiny.clone(), DIM);
    for b in balls {
        y += row;
        let txt = |k: &str| b[k].as_str().unwrap_or("");
        let (pick, master) = (b["pick"].as_bool() == Some(true), b["master"].as_bool() == Some(true));
        let mut x = left;
        if pick {
            // (a drawn mark: the chosen font may have no arrow glyph)
            let tip = [pos2(x, y - 4.0 * s), pos2(x + 6.0 * s, y), pos2(x, y + 4.0 * s)];
            pen.p.add(egui::Shape::convex_polygon(tip.to_vec(), col::GOLD, Stroke::NONE));
        }
        x += 11.0 * s;
        x += pen.text(x, y, txt("name"), f_small.clone(), if pick { col::GOLD } else { col::TEXT }) + 5.0;
        x += pen.text(x, y, &format!("x{}", b["qty"].as_i64().unwrap_or(0)), f_small.clone(), DIM) + 10.0 * s;
        // the chance first measured, then drawn last over whatever of the note runs that far
        let (value, colour) = ball_chance(b, master, lang);
        if !master {
            let strong = txt("mult") != "×1" && !txt("mult").is_empty();
            x += pen.text(x, y, txt("mult"), f_small.clone(), if strong { col::TEXT } else { DIM }) + 6.0;
            pen.text(x, y, txt("note"), f_tiny.clone(), DIM);
        }
        let vw = pen.width(&value, f_small.clone());
        pen.p.rect_filled(Rect::from_min_max(pos2(right - vw - 8.0, y - row / 2.0), pos2(right + 2.0, y + row / 2.0)), 0.0, ENEMY_CARD);
        pen.text_right(right, y, &value, f_small.clone(), colour);
    }
}

/// A ball row's right column and its colour: the Master Ball's sure catch (or kept for legendaries), else the
/// chance of capture per throw.
fn ball_chance(b: &Value, master: bool, lang: &str) -> (String, Color32) {
    if master {
        let ok = b["allowed"].as_bool() == Some(true);
        let label = if ok {
            tr(lang, "capture sûre", "sure catch", "かならず つかまる")
        } else {
            tr(lang, "gardée : légendaires", "kept for legendaries", "でんせつ ようにとっておく")
        };
        return (label.to_string(), if ok { col::GOLD } else { DIM });
    }
    match b["chance"].as_f64() {
        Some(c) => {
            let pct = if c >= 0.995 { "100".to_string() } else if c < 0.005 { "<1".to_string() } else { format!("{}", (c * 100.0).round() as i64) };
            (if lang == "fr" { format!("{pct} %") } else { format!("{pct}%") }, hp_colour(c as f32))
        }
        None => ("?".to_string(), DIM),
    }
}

/// A boxed Pokémon's whole card in a bubble at `at` (under it to the right; on the other side when it would leave
/// the window): the Boîte tab's hover, the team card's look unfolded (the engine works its stats out: a box keeps none).
pub fn bubble(ctx: &egui::Context, at: egui::Pos2, mon: &Value, lang: &str, icon: &mut dyn FnMut(&str) -> Option<(TextureId, [usize; 2])>) {
    let s = 0.9;
    let size = vec2(460.0 * s, card_height(mon, s, false, true, 0));
    let screen = ctx.screen_rect();
    let mut min = at + vec2(16.0, 18.0);
    if min.x + size.x > screen.right() - 8.0 {
        min.x = at.x - 12.0 - size.x;
    }
    if min.y + size.y > screen.bottom() - 8.0 {
        min.y = at.y - 12.0 - size.y;
    }
    let ppp = ctx.pixels_per_point();
    let r = Rect::from_min_size(pos2((min.x.max(8.0) * ppp).round() / ppp, (min.y.max(8.0) * ppp).round() / ppp), size);
    let p = ctx.layer_painter(egui::LayerId::new(egui::Order::Tooltip, egui::Id::new("box-card")));
    p.rect_filled(r.translate(vec2(0.0, 3.0)).expand(2.0), 14.0 * s, Color32::from_black_alpha(110));
    let clip = p.with_clip_rect(r.expand(1.0));
    // (a boxed Pokémon's HP are mostly full: green in every generation)
    card(&Pen { p: &clip }, r, mon, s, None, true, false, lang, None, mon["gen"].as_i64().unwrap_or(3), false, false, icon);
    if mon["shiny"].as_bool() == Some(true) {
        clip.rect_stroke(r, 12.0 * s, Stroke::new(2.0, col::GOLD), StrokeKind::Inside);
    }
}

/// Something to unfold on this card?
fn foldable(mon: &Value, is_enemy: bool, balls: bool) -> bool {
    !is_enemy || balls || mon["stats"].is_object() || mon["moves"].as_array().is_some_and(|m| !m.is_empty())
}

/// One Pokémon in `box_` (its height may be mid-animation: the painter clips what does not fit yet).
#[allow(clippy::too_many_arguments)]
fn card(
    pen: &Pen,
    box_: Rect,
    mon: &Value,
    s: f32,
    enemy: Option<&str>,
    open: bool,
    hovered: bool,
    lang: &str,
    anim: Option<i64>,
    gen: i64,
    balls: bool,
    fold_mark: bool,
    icon: &mut dyn FnMut(&str) -> Option<(TextureId, [usize; 2])>,
) {
    let (x, y, w) = (box_.left(), box_.top(), box_.width());
    let en = lang == "en";
    // a name in the panel's language (the engine's `fr` / `en` blocks; the ROM's own name when there is none)
    let block = tr(lang, "fr", "en", "jp");
    let local = |k: &str| mon[block][k].as_str().or(mon[k].as_str()).unwrap_or("").to_string();
    let (f_name, f_small, f_tiny) = (bold(17.0 * s), regular(13.0 * s), bold(11.0 * s));
    let (pad, line) = (10.0 * s, 22.0 * s);
    let is_enemy = enemy.is_some();
    let moves: Vec<&Value> = mon["moves"].as_array().map(|m| m.iter().collect()).unwrap_or_default();
    let txt = |k: &str| mon[k].as_str().unwrap_or("").to_string();
    let extra = !txt("ability").is_empty() || !txt("nature").is_empty() || !txt("item").is_empty();
    let (fill, edge) = if is_enemy { (ENEMY_CARD, ENEMY_EDGE) } else { (CARD, CARD_EDGE) };
    pen.p.rect_filled(box_, 12.0 * s, fill);
    pen.p.rect_stroke(box_, 12.0 * s, Stroke::new(if hovered { 2.5 } else { 2.0 }, if hovered { col::GOLD } else { edge }), StrokeKind::Inside);
    if fold_mark && foldable(mon, is_enemy, balls) {
        // a small chevron at the top right: pointing down = more below (click), up = click to fold
        let c = pos2(x + w - pad - 6.0 * s, y + pad + line / 2.0);
        let (dx, dy) = (5.0 * s, if open { -3.0 * s } else { 3.0 * s });
        let stroke = Stroke::new(2.0, if hovered { col::GOLD } else { DIM });
        pen.p.line_segment([pos2(c.x - dx, c.y - dy), pos2(c.x, c.y + dy)], stroke);
        pen.p.line_segment([pos2(c.x, c.y + dy), pos2(c.x + dx, c.y - dy)], stroke);
    }
    // the party-menu icon, on the left of the name and HP rows
    let icon_side = line + 20.0 * s;
    let left = x + pad;
    let ibox = Rect::from_min_size(pos2(left, y + pad), vec2(icon_side, icon_side));
    pen.p.rect_filled(ibox, 8.0 * s, ICON_BG);
    // (its second frame when it is that frame's turn and the file is there)
    let second = anim.is_some_and(|generation| {
        let time = pen.p.ctx().input(|i| i.time);
        second_frame(time, generation, mon["hp"].as_i64().unwrap_or(1), mon["max_hp"].as_i64().unwrap_or(1))
    });
    let shown = mon["icon"].as_str().and_then(|path| {
        let other = if second { path.strip_suffix(".png").and_then(|stem| icon(&format!("{stem}b.png"))) } else { None };
        other.or_else(|| icon(path))
    });
    if let Some((tex, [iw, ih])) = shown {
        // whole multiples of the icon's pixels: crisp (16 px Game Boy icons, 32 px GBA icons)
        let ppp = pen.p.ctx().pixels_per_point();
        // (shrunk to the box when bigger than it: the Gen 1 / Gen 2 front pics are up to 56 px)
        let fit = (icon_side * ppp) / iw.max(ih) as f32;
        let k = if fit >= 1.0 { fit.floor() } else { fit };
        let size = vec2(iw as f32 * k / ppp, ih as f32 * k / ppp);
        let r = Rect::from_center_size(ibox.center(), size);
        pen.p.image(tex, r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
    }
    // the held item: its bag picture at the icon's bottom right corner (as the games mark it); no backing disc, and
    // whole multiples of its pixels only from twice its size (below that a whole multiple would leave it as small as
    // before: a 24 px Gen 3 picture stays 24 px up to a 48 px box)
    if let Some((tex, [iw, ih])) = mon["item_icon"].as_str().and_then(|path| icon(path)) {
        let ppp = pen.p.ctx().pixels_per_point();
        let side = icon_side * 0.62;
        let fit = (side * ppp) / iw.max(ih) as f32;
        let k = if fit >= 2.0 { fit.floor() } else { (iw.max(ih) as f32 * fit).round() / iw.max(ih) as f32 };
        let size = vec2(iw as f32 * k / ppp, ih as f32 * k / ppp);
        // (its box past the icon box's corner by a fifth: the pictures' transparent margins would leave the item
        // short of the corner otherwise)
        let c = ibox.right_bottom() - size * 0.3;
        let min = ((c - size / 2.0).to_vec2() * ppp).round() / ppp;
        pen.p.image(tex, Rect::from_min_size(min.to_pos2(), size), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
    }
    let (mut cx, mut cy) = (left + icon_side + 8.0 * s, y + pad);
    let right = x + w - pad;
    // (no pill on an opponent's card: its red card says it, the battle box's title says wild / trainer)
    let (name, species) = names(mon, lang);
    cx += pen.text(cx, cy + line / 2.0, &name, f_name.clone(), col::TEXT) + 6.0;
    // an opponent's species in the Pokédex or not (the engine's `owned`, when the game's Pokédex is readable): a
    // red Poké Ball by its name as the games show it, a greyed one when never caught (the owner's choice over an
    // empty outline)
    if let Some(owned) = mon["owned"].as_bool().filter(|_| is_enemy) {
        let r = 7.5 * s;
        party_ball(pen.p, pos2(cx + r, cy + line / 2.0), r, if owned { "ok" } else { "ko" });
        cx += 2.0 * r + 8.0;
    }
    match mon["gender"].as_u64() {
        Some(0) => cx += pen.text(cx, cy + line / 2.0, "♂", f_name.clone(), hex(0x6890f0)) + 6.0,
        Some(1) => cx += pen.text(cx, cy + line / 2.0, "♀", f_name.clone(), hex(0xf85888)) + 6.0,
        _ => {}
    }
    if let Some(sp) = species {
        cx += pen.text(cx, cy + line / 2.0, &format!("({sp})"), f_small.clone(), DIM) + 6.0;
    }
    let level = format!("{}{}", tr(lang, "N.", "Lv.", "Lv."), mon["level"].as_i64().unwrap_or(0));
    cx += pen.text(cx, cy + line / 2.0, &level, f_name.clone(), col::GOLD) + 10.0;
    for t in mon["types"].as_array().into_iter().flatten() {
        let t = t.as_str().unwrap_or("?");
        cx = pen.pill(cx, cy + 3.0, &type_name(t, lang, false), type_colour(t), f_tiny.clone(), 17.0 * s, 6.0, Color32::BLACK) + 5.0;
    }
    let st = txt("status");
    if !st.is_empty() {
        let (label, c) = status(&st, lang);
        cx = pen.pill(cx + 4.0, cy + 3.0, label, c, f_tiny.clone(), 17.0 * s, 6.0, Color32::BLACK) + 5.0;
    }
    if mon["shiny"].as_bool() == Some(true) {
        cx = shiny_sparkles(pen.p, pos2(cx + 4.0, cy + 1.0), 21.0 * s) + 1.0;
    }
    // Pokérus (src/pokerus.py): "PKRS" while infected, a smiling face once cured, as the game's summary page
    match mon["pokerus"].as_str() {
        Some("infected") => {
            // (an outline: a filled lavender pill read as the Flying type's)
            let (h, pad) = (17.0 * s, 6.0);
            let r = Rect::from_min_size(pos2(cx + 4.0, cy + 3.0), vec2(pen.width("PKRS", f_tiny.clone()) + 2.0 * pad, h));
            pen.p.rect_stroke(r, h / 2.0, Stroke::new((1.6 * s).max(1.0), PKRS), StrokeKind::Inside);
            pen.text(r.left() + pad, r.center().y, "PKRS", f_tiny.clone(), PKRS);
        }
        Some("cured") => pokerus_cured(pen.p, pos2(cx + 4.0 + 8.5 * s, cy + 3.0 + 8.5 * s), 8.0 * s),
        _ => {}
    }
    cy += line + 4.0 * s;
    // HP
    let (hp, max_hp) = (mon["hp"].as_f64().unwrap_or(0.0), mon["max_hp"].as_f64().unwrap_or(0.0));
    // the bar and the number slide to a new HP (one value per Pokémon: its side, species, name and level; a new
    // opponent starts at its own HP, not the last one's). Gen 1/2 battles give `hp_shown` while the battle's HP bars
    // are on screen: the HP the game's own bar shows as it drains (ram_base.shown_hp); the card follows it, smoothed
    // over one look at the game (0.25 s, worker::poll_game). Otherwise the card drains over 0.7 s from the new HP
    let (target, secs) = match mon["hp_shown"].as_f64() {
        Some(shown) => (shown, HP_FOLLOW_SECS),
        None => (hp, HP_SLIDE_SECS),
    };
    let id = egui::Id::new(("hp-slide", is_enemy, mon["dex"].as_i64(), name.clone(), mon["level"].as_i64(), max_hp as i64));
    let hp = pen.p.ctx().animate_value_with_time(id, target as f32, secs) as f64;
    let frac = if max_hp > 0.0 { (hp / max_hp) as f32 } else { 0.0 };
    let num = format!("{}/{}", hp.round() as i64, max_hp as i64);
    // (the room of the full number: the bar keeps its length while the number slides)
    let num_w = pen.width(&format!("{}/{}", max_hp as i64, max_hp as i64), f_small.clone()).max(pen.width(&num, f_small.clone())) + 8.0;
    let bar_x = left + icon_side + 8.0 * s;
    // (the colour the game gives the bar, by its own thresholds)
    let hp_c = hp_bar_colour(hp.round(), max_hp, gen);
    pen.bar(bar_x, cy, right - bar_x - num_w, 12.0 * s, frac, hp_c, Some((tr(lang, "PV", "HP", "HP"), f_tiny.clone())));
    pen.text_right(right, cy + 6.0 * s, &num, f_small.clone(), hp_c);
    cy += 20.0 * s;
    if !is_enemy {
        // experience
        let (exp, lo, hi) = (mon["exp"].as_f64().unwrap_or(0.0), mon["exp_level"].as_f64().unwrap_or(0.0), mon["exp_next"].as_f64().unwrap_or(0.0));
        let span = (hi - lo).max(1.0);
        let done = exp - lo;
        let xp = if hi > 0.0 { (done / span) as f32 } else { 1.0 };
        let xp_txt = format!("{} {}/{}", tr(lang, "XP", "EXP", "けいけんち"), done as i64, span as i64);
        let xw = pen.width(&xp_txt, f_tiny.clone());
        pen.bar(bar_x + 30.0 * s, cy, right - bar_x - 30.0 * s - xw - 10.0, 6.0 * s, xp, XP, None);
        pen.text_right(right, cy + 3.0 * s, &xp_txt, f_tiny.clone(), XP);
        cy += 12.0 * s;
    }
    if !open {
        return;
    }
    // the same unfolded part for the team and the opponent (whose battle copy gives its stats, ability,
    // moves and PP too; no experience)
    let stats = &mon["stats"];
    if stats.is_object() {
        let gen2 = stats.get("SPD_DEF").is_some();
        let l = |fr: &'static str, en_: &'static str, jp: &'static str| tr(lang, fr, en_, jp);
        let mut parts = vec![
            (l("Atq", "Atk", "こうげき"), "ATK", hex(0xe06c75)),
            (l("Déf", "Def", "ぼうぎょ"), "DEF", hex(0xe5c07b)),
            (if gen2 { l("AtqS", "SpA", "とくこう") } else { l("Spé", "Spc", "とくしゅ") }, "SPC", hex(0xc678dd)),
        ];
        if gen2 {
            parts.push((l("DéfS", "SpD", "とくぼう"), "SPD_DEF", hex(0xc678dd)));
        }
        parts.push((l("Vit", "Spe", "すばやさ"), "SPD", hex(0x56b6c2)));
        let mut sx = left;
        for (label, k, c) in parts {
            sx += pen.text(sx, cy + 8.0 * s, label, f_small.clone(), DIM) + 4.0;
            pen.text(sx, cy + 8.0 * s, &stats[k].to_string(), f_name.clone(), c);
            sx += 44.0 * s;
        }
        cy += 18.0 * s;
    }
    if extra {
        // ability, nature (+raised −lowered stat), held item
        let effect = if en { nature_effect_en(&txt("nature_effect")) } else { txt("nature_effect") };
        let nature = [title_case(&local("nature")), effect].iter().filter(|x| !x.is_empty()).cloned().collect::<Vec<_>>().join(" ");
        let mut sx = left;
        let rows = [
            (tr(lang, "Talent", "Ability", "とくせい"), title_case(&local("ability")), hex(0x98c379)),
            (tr(lang, "Nature", "Nature", "せいかく"), nature, hex(0xe5c07b)),
            (tr(lang, "Objet", "Item", "もちもの"), title_case(&local("item")), hex(0x61afef)),
        ];
        for (label, value, c) in rows {
            if value.is_empty() {
                continue;
            }
            sx += pen.text(sx, cy + 8.0 * s, label, f_small.clone(), DIM) + 4.0;
            sx += pen.text(sx, cy + 8.0 * s, &value, f_small.clone(), c) + 14.0 * s;
        }
        cy += 18.0 * s;
    }
    // moves, two columns: type, name, PP left (an old engine sent the opponent's as bare names)
    let col_w = (w - 2.0 * pad) / 2.0;
    for (i, mv) in moves.iter().enumerate() {
        let (mx, my) = (left + (i % 2) as f32 * col_w, cy + (i / 2) as f32 * 21.0 * s);
        let t = mv["type"].as_str().unwrap_or("?");
        let ex = pen.pill(mx, my + 2.0, &type_name(t, lang, true), type_colour(t), f_tiny.clone(), 16.0 * s, 4.0, Color32::BLACK);
        let name = mon[block]["moves"][i].as_str().or(mv["name"].as_str()).or(mv.as_str()).unwrap_or("");
        pen.text(ex + 5.0, my + 10.0 * s, &title_case(name), f_small.clone(), col::TEXT);
        let (pp, max_pp) = (mv["pp"].as_f64().unwrap_or(0.0), mv["max_pp"].as_f64().unwrap_or(0.0));
        if max_pp > 0.0 {
            let pf = (pp / max_pp) as f32;
            pen.text_right(mx + col_w - 8.0, my + 10.0 * s, &format!("{}/{}", pp as i64, max_pp as i64), f_tiny.clone(), hp_colour(pf));
        }
    }
}
