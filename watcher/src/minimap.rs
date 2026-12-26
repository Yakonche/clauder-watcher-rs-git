//! The minimap: one square per map cell in the real colour of what is there (average of its pixels in the game,
//! sent by the engine), with marks for what matters to the agent (tall grass, water, one-way ledges as a band on
//! the side you jump towards, doors and stairs, people, the player), centred on the player. The cell under the
//! mouse is described in words (engine labels: tree, path, counter, ledge, passage → destination...).

use crate::model::hex;
use eframe::egui::{pos2, vec2, Color32, Painter, Pos2, Rect, Stroke};
use serde_json::Value;

const FLOOR: Color32 = hex(0x243428);
const WALL: Color32 = hex(0x404656);
const GRASS: Color32 = hex(0x24602e);
const WATER: Color32 = hex(0x1e58a6);
const LEDGE: Color32 = hex(0xbe8a5c);
const DOOR: Color32 = hex(0x704e34);
const DOOR_IN: Color32 = hex(0xf0c27b);
pub const PERSON: Color32 = hex(0xff6b6b);
/// a trainer not beaten yet (the engine's "trainer": "new"): it challenges the player on sight; its mark inside
const TRAINER: Color32 = hex(0xff9a1f);
const TRAINER_MARK: Color32 = hex(0xfff4d6);
pub const PLAYER: Color32 = hex(0xffcb05);
/// an item ball on the ground (a small Poké Ball), and something else drawn as an object (boulder, rock, tree)
const BALL_RED: Color32 = hex(0xe8403a);
const BALL_WHITE: Color32 = hex(0xf2f2f2);
const THING: Color32 = hex(0xa89f94);
// a Strength boulder (grey, its light top) and a Rock Smash rock (brown)
const BOULDER: Color32 = hex(0x9aa3ad);
const BOULDER_LIGHT: Color32 = hex(0xd5dbe1);
const ROCK: Color32 = hex(0xb07a4a);
// the other named things: sign, statue, sheet, amber stone, doll
const WOOD: Color32 = hex(0xc08a50);
const WOOD_DARK: Color32 = hex(0x6b4626);
const STONE: Color32 = hex(0xb8bcc4);
const STONE_DARK: Color32 = hex(0x7d828b);
const PAPER: Color32 = hex(0xf2efe6);
const PAPER_INK: Color32 = hex(0x8a8a8a);
const AMBER: Color32 = hex(0xe0a030);
const DOLL: Color32 = hex(0xf0a0c0);
/// berry trees: soil, sprout, flower, the drop of a stage to water, a ripe berry without its picture, a picked tree
const SOIL: Color32 = hex(0x7a5232);
const SPROUT: Color32 = hex(0x5ccf4a);
const FLOWER: Color32 = hex(0xff9ad5);
const DROP: Color32 = hex(0x4fb4ff);
const BERRY_RED: Color32 = hex(0xd8344a);
const TREE: Color32 = hex(0x2f7a3a);
/// a small tree Cut opens ('C'): a bright crown on the real colour, unlike the forest's trees and walls
const CUT: Color32 = hex(0xc6ef3c);
/// a Headbutt tree ('H', Gen 2): a teal crown with a light dot (the Pokémon that may fall out)
const HEADBUTT: Color32 = hex(0x3fc7b0);
const OUTLINE: Color32 = hex(0x141418);
const HOVER: Color32 = hex(0xffffff);
/// the view's background, round a map smaller than it
const AROUND: Color32 = hex(0x000000);

fn shade(c: Color32, k: f32) -> Color32 {
    let f = |v: u8| ((v as f32 * k).clamp(0.0, 255.0)) as u8;
    Color32::from_rgb(f(c.r()), f(c.g()), f(c.b()))
}

fn mix(a: Color32, b: Color32, t: f32) -> Color32 {
    let f = |x: u8, y: u8| (x as f32 + (y as f32 - x as f32) * t) as u8;
    Color32::from_rgb(f(a.r(), b.r()), f(a.g(), b.g()), f(a.b(), b.b()))
}

/// Side of a map cell in a view of that size: big tiles when there is room, never fewer than 11 rows; whole pixels.
/// `zoom` (the wheel; 1 = that size) makes them bigger or smaller, still whole pixels.
pub fn tile(rect: Rect, ppp: f32, zoom: f32) -> f32 {
    let base = ((rect.height() * ppp / 11.0).min(rect.width() * ppp / 20.0)).clamp(6.0, 40.0).floor();
    (base * zoom).round().clamp(3.0, 160.0) / ppp
}

/// The zoom's bounds (1 = the usual size).
pub const ZOOM_MIN: f32 = 0.2;
pub const ZOOM_MAX: f32 = 6.0;

/// The first cell shown (x0, y0), in the rows' own indices, and where it is drawn (its left, top): centred on the
/// player (px, py: rows' indices), then moved by `pan` (cells); never past the map's edges (the pan is cut back to
/// what it did); a map smaller than the view is centred in it.
fn view(rect: Rect, t: f32, mw: i64, mh: i64, px: i64, py: i64, pan: &mut eframe::egui::Vec2) -> (i64, i64, f32, f32, i64, i64) {
    let cols = ((rect.width() / t) as i64).max(1);
    let lines = ((rect.height() / t) as i64).max(1);
    let origin = |centre: i64, shown: i64, size: i64, pan: &mut f32| {
        let base = (centre - shown / 2).min(size - shown).max(0);
        let at = (base + pan.round() as i64).min(size - shown).max(0);
        if at != base + pan.round() as i64 {
            *pan = (at - base) as f32;
        }
        at
    };
    let x0 = origin(px, cols, mw, &mut pan.x);
    let y0 = origin(py, lines, mh, &mut pan.y);
    let ox = rect.left() + ((cols - mw).max(0) as f32 * t / 2.0).floor();
    let oy = rect.top() + ((lines - mh).max(0) as f32 * t / 2.0).floor();
    (x0, y0, ox, oy, cols, lines)
}

/// The wheel over the map: `zoom` times `factor`, the cell under the mouse `m` kept under it (`pan` moved so).
pub fn zoom_at(rect: Rect, ppp: f32, fm: &Value, px: i64, py: i64, m: Pos2, factor: f32, zoom: &mut f32, pan: &mut eframe::egui::Vec2) {
    let Some(rows) = fm["rows"].as_array().filter(|r| !r.is_empty()) else { return };
    let (mh, mw) = (rows.len() as i64, rows[0].as_str().unwrap_or("").chars().count() as i64);
    let (mx0, my0) = origin(fm);
    let (px, py) = (px - mx0, py - my0);
    let t0 = tile(rect, ppp, *zoom);
    let (x0, y0, ox, oy, _, _) = view(rect, t0, mw, mh, px, py, pan);
    // the cell under the mouse, with its fraction
    let (fx, fy) = (x0 as f32 + (m.x - ox) / t0, y0 as f32 + (m.y - oy) / t0);
    let new = (*zoom * factor).clamp(ZOOM_MIN, ZOOM_MAX);
    if tile(rect, ppp, new) == t0 && factor != 1.0 {
        *zoom = new;   // (not a whole pixel more yet: the next notch will be)
        return;
    }
    *zoom = new;
    let t1 = tile(rect, ppp, new);
    let mut free = eframe::egui::Vec2::ZERO;
    let (b0, c0, ox1, oy1, _, _) = view(rect, t1, mw, mh, px, py, &mut free);   // (the view with no pan)
    pan.x = (fx - (m.x - ox1) / t1).round() - b0 as f32;
    pan.y = (fy - (m.y - oy1) / t1).round() - c0 as f32;
}

/// The engine's cell labels (src/mapart.py, the readers' "passage → <map>"), French, with their English.
const LABELS_EN: &[(&str, &str)] = &[
    ("hautes herbes", "tall grass"), ("hautes herbes (marais)", "tall grass (marsh)"),
    ("hautes herbes (boue profonde)", "tall grass (deep mud)"), ("boue", "mud"), ("boue profonde", "deep mud"),
    ("herbes très hautes", "very tall grass"), ("herbe rase", "short grass"),
    ("herbe cendrée", "ash-covered grass"), ("sol de grotte", "cave floor"), ("sol (rencontres)", "floor (encounters)"),
    ("sol (course interdite)", "floor (no running)"), ("sol", "floor"), ("sol / chemin", "ground / path"),
    ("montagne", "mountain"), ("eau (étang)", "water (pond)"), ("eau profonde", "deep water"), ("cascade", "waterfall"),
    ("mer", "sea"), ("flaque", "puddle"), ("eau peu profonde", "shallow water"), ("eau rapide", "fast water"), ("eau", "water"),
    ("eau (plongée impossible)", "water (no diving)"), ("eau (piste cyclable)", "water (Cycling Road)"),
    ("eau / obstacle", "water / obstacle"), ("sable", "sand"), ("sable profond", "deep sand"),
    ("sable (traces de pas)", "sand (footprints)"), ("sable de grotte", "cave sand"), ("algues", "seaweed"),
    ("glace fine", "thin ice"), ("glace fissurée", "cracked ice"), ("glace", "ice"), ("source chaude", "hot spring"),
    ("échelle", "ladder"), ("porte", "door"), ("porte fermée", "closed door"), ("porte sous-marine", "underwater door"),
    ("escalator (monte)", "escalator (up)"), ("escalator (descend)", "escalator (down)"), ("escalier", "stairs"),
    ("escalier de roche", "rock steps"), ("entrée de grotte", "cave entrance"), ("comptoir", "counter"), ("PC", "PC"),
    ("ordinateur", "computer"), ("carte de la région", "region map"), ("télévision", "TV"), ("questionnaire", "questionnaire"),
    ("tapis roulant", "conveyor"), ("sol glissant", "sliding floor"), ("courant", "current"), ("dalle tournante", "spinner tile"),
    ("dalle d'arrêt", "stop tile"), ("bord infranchissable", "impassable edge"), ("trou", "hole"), ("sous un pont", "under a bridge"),
    ("sol fissuré (trou)", "cracked floor (hole)"), ("sol fissuré", "cracked floor"), ("téléporteur", "warp panel"), ("pont", "bridge"),
    ("mangeoire à Pokéblocs", "Pokéblock feeder"), ("machine à sous", "slot machine"), ("roulette", "roulette"),
    ("panneau (chaussures de course)", "sign (Running Shoes)"), ("panneau (Centre Pokémon)", "sign (Pokémon Center)"),
    ("panneau (Boutique)", "sign (Poké Mart)"), ("panneau", "sign"), ("base secrète (emplacement)", "secret base (spot)"),
    ("base secrète", "secret base"), ("terre à baies", "berry soil"), ("pente boueuse", "muddy slope"), ("pente bosselée", "bumpy slope"),
    ("rail (vélo)", "bike rail"), ("bibliothèque", "bookshelf"), ("vase", "vase"), ("poubelle", "trash can"),
    ("étagère de magasin", "shop shelf"), ("plan", "blueprint"), ("plans", "blueprints"), ("bouton (Force)", "button (Strength)"),
    ("salle d'union", "Union Room"), ("placard", "cupboard"), ("cuisine", "kitchen"), ("commode", "dresser"), ("en-cas", "snacks"),
    ("écran (Club Câble)", "screen (Cable Club)"), ("records de combat", "battle records"), ("nourriture", "food"),
    ("tableau", "board"), ("machine", "machine"), ("téléphone", "phone"), ("affiche", "poster"), ("tasse", "cup"),
    ("hublot", "porthole"), ("fenêtre", "window"), ("lumières", "lights"), ("outils", "tools"), ("jeu vidéo", "video game"),
    ("cambriolage", "burglary"), ("écran", "screen"), ("piste cyclable (pente)", "Cycling Road (slope)"),
    ("piste cyclable (herbe)", "Cycling Road (grass)"), ("arbre / végétation", "tree / plants"), ("mur / obstacle", "wall / obstacle"),
    ("arbre", "tree"), ("petit arbre (Coupe)", "small tree (Cut)"), ("rocher / falaise", "rock / cliff"),
    ("étagère / statue", "shelf / statue"), ("paroi rocheuse", "rock wall"), ("bâtiment / mur / clôture", "building / wall / fence"),
    ("mur / meuble", "wall / furniture"), ("personnage / objet", "person / object"), ("obstacle", "obstacle"), ("rebord", "ledge"),
    ("passage", "warp"), ("sortie (carte précédente)", "exit (previous map)"), ("hors carte", "off the map"),
    ("lieu inconnu", "unknown place"), ("scène du jeu", "game scene"), ("arbre (Coup d'Boule)", "tree (Headbutt)"),
    ("tourbillon", "whirlpool"), ("bouée", "buoy"), ("sortie (tapis)", "exit (mat)"), ("radio", "radio"),
    ("brûle-parfum", "incense burner"),
];

/// A cell label in the window's language: the engine writes them in French (an unknown one is left so).
pub fn label(fr: &str) -> String {
    if !crate::model::en() {
        return fr.to_string();
    }
    let word = |w: &str| LABELS_EN.iter().find(|(f, _)| *f == w).map(|(_, e)| e.to_string());
    if let Some(e) = word(fr) {
        return e;
    }
    // "rebord (saut ↘)", "passage → Bourg Palette" (the map's own name), "tapis roulant ←"
    if let Some(dir) = fr.strip_prefix("rebord (saut ").and_then(|r| r.strip_suffix(')')) {
        return format!("ledge (jump {dir})");
    }
    if let Some((head, rest)) = fr.split_once(" → ") {
        return format!("{} → {}", word(head).unwrap_or_else(|| head.to_string()), word(rest).unwrap_or_else(|| rest.to_string()));
    }
    if let Some((head, arrow)) = fr.rsplit_once(' ').filter(|(_, a)| ["→", "←", "↑", "↓"].contains(a)) {
        if let Some(e) = word(head) {
            return format!("{e} {arrow}");
        }
    }
    fr.to_string()
}

/// The map's first cell in map coordinates: rows / colors / kinds start there ("origin": the DS maps send only the
/// part shown of a matrix whose coordinates run into the hundreds; Gen 1 / 3: (0, 0)). The cells below are indexed
/// from it ("local"); the player, the objects and the words said keep map coordinates.
fn origin(fm: &Value) -> (i64, i64) {
    let o = &fm["origin"];
    (o[0].as_i64().unwrap_or(0), o[1].as_i64().unwrap_or(0))
}

/// The object on the cell (x, y) (local), from the engine's "objects" (readers that tell them apart): "kind"
/// ("person", "item", "thing", "berry"), "facing" ("up", "down", "left", "right"; absent when not known); a person
/// who is a trainer its "trainer" ("new": not beaten yet, "beaten"); a berry tree also its "berry", "state" (empty /
/// growing / ripe / picked), "stage", "water", "hours", "count", "icon".
fn object_at(fm: &Value, x: i64, y: i64) -> Option<&Value> {
    let (ox, oy) = origin(fm);
    let (x, y) = (x + ox, y + oy);
    fm["objects"].as_array()?.iter().find(|o| o["x"].as_i64() == Some(x) && o["y"].as_i64() == Some(y))
}

/// A berry tree in words: "arbre à baies : Baie Oran, en fleur, à arroser, stade suivant dans ~4 h".
fn berry_words(o: &Value) -> String {
    use crate::model::tr;
    let name = o["berry"].as_str().unwrap_or("");
    let hours = o["hours"].as_f64();
    let what = match o["state"].as_str().unwrap_or("") {
        "empty" => tr("terreau vide (on peut y planter une baie)", "empty soil (a berry can be planted)").to_string(),
        "picked" => crate::trf!("{} : déjà cueilli aujourd'hui", "{}: already picked today", name),
        "ripe" => {
            let n = o["count"].as_u64().map(|n| format!(" ×{n}")).unwrap_or_default();
            let fall = hours.map(|h| crate::trf!(" (tombent dans ~{} h)", " (fall in ~{} h)", h)).unwrap_or_default();
            format!("{name}{n} : {}{fall}", tr("prêt à cueillir", "ready to pick"))
        }
        _ => {
            let stage = match o["stage"].as_str().unwrap_or("") {
                "planted" => tr("planté", "planted"),
                "sprouted" => tr("pousse", "sprouted"),
                "taller" => tr("grandit", "growing taller"),
                _ => tr("en fleur", "flowering"),
            };
            let water = if o["water"].as_bool() == Some(true) { tr(", à arroser", ", needs watering") } else { "" };
            let next = hours.map(|h| crate::trf!(", stade suivant dans ~{} h", ", next stage in ~{} h", h)).unwrap_or_default();
            format!("{name}, {stage}{water}{next}")
        }
    };
    format!("{} {what}", tr("arbre à baies :", "berry tree:"))
}

/// An object in words: "personnage, regarde vers le haut", "objet au sol", "rocher / arbre / chose".
fn object_words(o: &Value) -> String {
    use crate::model::tr;
    let facing = o["facing"].as_str().unwrap_or("");
    match o["kind"].as_str().unwrap_or("person") {
        "item" => tr("objet au sol", "item on the ground").to_string(),
        // (its name when the engine knows it: "rocher (Force : le pousser)", "papier"...)
        "thing" => match (o["what"].as_str(), o["what_en"].as_str()) {
            (Some(fr), Some(en)) => tr(fr, en).to_string(),
            _ => tr("chose (rocher, arbre, panneau…)", "thing (boulder, tree, sign…)").to_string(),
        },
        "berry" => berry_words(o),
        _ => {
            let look = match facing {
                "up" => tr(", regarde vers le haut", ", looking up"),
                "down" => tr(", regarde vers le bas", ", looking down"),
                "left" => tr(", regarde vers la gauche", ", looking left"),
                "right" => tr(", regarde vers la droite", ", looking right"),
                _ => "",
            };
            let who = match o["trainer"].as_str() {
                Some("new") => tr("dresseur pas encore battu (il te défie s'il te voit)", "trainer not beaten yet (challenges you on sight)"),
                Some("beaten") => tr("dresseur déjà battu", "trainer already beaten"),
                _ => tr("personnage", "person"),
            };
            format!("{who}{look}")
        }
    }
}

/// What the cell (x, y) (local) of the map is, in words: "(x, y) label" in map coordinates (the engine's label for
/// its kind, else the meaning of its character); the player's own cell (px, py: map coordinates) is "toi" ("you").
pub fn describe(fm: &Value, x: i64, y: i64, px: i64, py: i64) -> String {
    let (ox, oy) = origin(fm);
    let what = if (x + ox, y + oy) == (px, py) {
        crate::model::tr("toi", "you").to_string()
    } else if let Some(o) = object_at(fm, x, y) {
        object_words(o)
    } else {
        let k = fm["kinds"].get(y as usize).and_then(|r| r.get(x as usize)).and_then(Value::as_u64);
        let fr = k.and_then(|k| fm["labels"].get(k as usize)).and_then(Value::as_str).map(str::to_string).unwrap_or_else(|| {
            let ch = fm["rows"].get(y as usize).and_then(Value::as_str).and_then(|r| r.chars().nth(x as usize)).unwrap_or(' ');
            match ch {
                '#' => "obstacle",
                '"' => "hautes herbes",
                '~' => "eau",
                'D' => "passage",
                'T' => "arbre",
                'C' => "petit arbre (Coupe)",
                'H' => "arbre (Coup d'Boule)",
                'N' => "personnage / objet",
                '!' => "dresseur pas encore battu",
                'v' | '^' | '<' | '>' => "rebord",
                _ => "sol",
            }
            .to_string()
        });
        label(&fr)
    };
    format!("({}, {}) {what}", x + ox, y + oy)
}

/// Draws the map; returns the description of the cell under `mouse` (map coordinates and label). `pan`: how far
/// the owner moved the view away from the player, in cells (wheel, drag); brought back inside the map here.
/// `head`: the player's own sprite's head (full_map's "player_icon" as a texture), drawn instead of the plain dot;
/// `icons`: the objects' pictures by path (a berry tree's fruit: its "icon").
#[allow(clippy::too_many_arguments)]
pub fn draw(
    p: &Painter,
    rect: Rect,
    fm: &Value,
    px: i64,
    py: i64,
    mouse: Option<Pos2>,
    pan: &mut eframe::egui::Vec2,
    zoom: f32,
    head: Option<(eframe::egui::TextureId, [usize; 2])>,
    icons: &std::collections::HashMap<String, (eframe::egui::TextureId, [usize; 2])>,
) -> Option<String> {
    let rows = fm["rows"].as_array().filter(|r| !r.is_empty())?;
    let rows: Vec<Vec<char>> = rows.iter().map(|r| r.as_str().unwrap_or("").chars().collect()).collect();
    // (the player in the rows' own indices; `describe` takes map coordinates back)
    let (mx0, my0) = origin(fm);
    let (px, py) = (px - mx0, py - my0);
    let (mh, mw) = (rows.len() as i64, rows[0].len() as i64);
    let colours = fm["colors"].as_array();
    let real = |x: i64, y: i64| -> Option<Color32> {
        let v = colours?.get(y as usize)?.get(x as usize)?.as_u64()? as u32;
        Some(hex(v))
    };
    let ppp = p.ctx().pixels_per_point();
    let t = tile(rect, ppp, zoom);
    let (x0, y0, ox, oy, cols, lines) = view(rect, t, mw, mh, px, py, pan);
    let cell = |x: i64, y: i64| Rect::from_min_size(pos2(ox + (x - x0) as f32 * t, oy + (y - y0) as f32 * t), vec2(t, t));
    // (round a map smaller than the view, centred in it: black, as the void round a room in the game)
    p.rect_filled(rect, 0.0, AROUND);
    let band = (t / 3.0).max(2.0 / ppp);
    // (one more column and row than whole cells fit: the last ones cut by the painter's clip, no empty band)
    for y in y0..mh.min(y0 + lines + 1) {
        for x in x0..mw.min(x0 + cols + 1) {
            let r = cell(x, y);
            let ch = rows[y as usize].get(x as usize).copied().unwrap_or('#');
            let base = real(x, y).unwrap_or(match ch {
                '#' => WALL,
                '"' => GRASS,
                '~' => WATER,
                _ => FLOOR,
            });
            p.rect_filled(r, 0.0, base);
            cell_marks(p, r, ch, base, (t, ppp, band), fm, (x, y), icons);
        }
    }
    // the player last, a little bigger, so it stays visible on any tile
    if (x0..=x0 + cols).contains(&px) && (y0..=y0 + lines).contains(&py) {
        let c = cell(px, py).center();
        match head {
            Some((tex, [w, h])) => {
                // the head alone (the owner: no dot behind it), a little bigger than a cell; whole multiples of its
                // pixels: sharp
                let k = ((t * 1.4 * ppp) / w.max(h) as f32).floor().max(1.0) / ppp;
                let size = vec2(w as f32 * k, h as f32 * k);
                let min = ((c - size / 2.0).to_vec2() * ppp).round() / ppp;
                let uv = Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0));
                p.image(tex, Rect::from_min_size(min.to_pos2(), size), uv, Color32::WHITE);
            }
            None => {
                p.circle(c, t / 2.0, PLAYER, Stroke::new((t / 8.0).max(1.0), OUTLINE));
            }
        }
    }
    // the cell under the mouse
    let m = mouse.filter(|m| rect.contains(*m))?;
    let (x, y) = (x0 + ((m.x - ox) / t).floor() as i64, y0 + ((m.y - oy) / t).floor() as i64);
    if !(0..mw).contains(&x) || !(0..mh).contains(&y) || x > x0 + cols || y > y0 + lines {
        return None;
    }
    p.rect_stroke(cell(x, y), 0.0, Stroke::new(1.5, HOVER), eframe::egui::StrokeKind::Inside);
    Some(describe(fm, x, y, px + mx0, py + my0))
}

/// What a cell shows over its ground colour `base`, by its character `ch` (wall edge, grass, water, ledge, Cut tree,
/// Headbutt tree, door, object at map index (x, y)); `(t, ppp, band)`: the cell's size, pixels per point, a ledge's band.
#[allow(clippy::too_many_arguments)]
fn cell_marks(
    p: &Painter,
    r: Rect,
    ch: char,
    base: Color32,
    (t, ppp, band): (f32, f32, f32),
    fm: &Value,
    (x, y): (i64, i64),
    icons: &std::collections::HashMap<String, (eframe::egui::TextureId, [usize; 2])>,
) {
    match ch {
        '#' => {
            // blocked: a darker bottom edge, so walls read as raised
            let e = (t / 6.0).max(1.0 / ppp);
            p.rect_filled(Rect::from_min_max(pos2(r.left(), r.bottom() - e), r.max), 0.0, shade(base, 0.6));
        }
        '"' => {
            let tip = mix(base, Color32::from_rgb(200, 255, 170), 0.45);
            for k in [0.25, 0.75] {
                let bx = r.left() + t * k;
                p.line_segment([pos2(bx, r.top() + t / 3.0), pos2(bx, r.bottom() - t / 5.0)], Stroke::new(1.0, tip));
            }
        }
        '~' => {
            let wave = mix(base, Color32::WHITE, 0.45);
            p.line_segment([pos2(r.left() + 1.0, r.center().y), pos2(r.right() - 1.0, r.center().y)], Stroke::new(1.0, wave));
        }
        'v' => {
            p.rect_filled(Rect::from_min_max(pos2(r.left(), r.bottom() - band), r.max), 0.0, LEDGE);
        }
        '^' => {
            p.rect_filled(Rect::from_min_max(r.min, pos2(r.right(), r.top() + band)), 0.0, LEDGE);
        }
        '<' => {
            p.rect_filled(Rect::from_min_max(r.min, pos2(r.left() + band, r.bottom())), 0.0, LEDGE);
        }
        '>' => {
            p.rect_filled(Rect::from_min_max(pos2(r.right() - band, r.top()), r.max), 0.0, LEDGE);
        }
        'C' => {
            // blocked until cut: the wall's dark edge, and a bright crown with a notch (the cut)
            let e = (t / 6.0).max(1.0 / ppp);
            p.rect_filled(Rect::from_min_max(pos2(r.left(), r.bottom() - e), r.max), 0.0, shade(base, 0.6));
            let c = r.center();
            p.circle(c, (t / 2.0 - t / 7.0).max(1.0 / ppp), CUT, Stroke::new((t / 12.0).max(1.0 / ppp), OUTLINE));
            if t >= 6.0 {
                let k = t / 5.0;
                p.line_segment([c + vec2(-k, k), c + vec2(k, -k)], Stroke::new((t / 10.0).max(1.0 / ppp), OUTLINE));
            }
        }
        'H' => {
            let e = (t / 6.0).max(1.0 / ppp);
            p.rect_filled(Rect::from_min_max(pos2(r.left(), r.bottom() - e), r.max), 0.0, shade(base, 0.6));
            let c = r.center();
            p.circle(c, (t / 2.0 - t / 7.0).max(1.0 / ppp), HEADBUTT, Stroke::new((t / 12.0).max(1.0 / ppp), OUTLINE));
            if t >= 6.0 {
                p.circle_filled(c, t / 9.0, Color32::from_rgb(240, 250, 240));
            }
        }
        'D' => {
            let m = t / 4.0;
            p.rect_filled(r.shrink(m / 2.0), 0.0, DOOR);
            p.rect_filled(Rect::from_min_max(pos2(r.left() + m, r.top() + m), pos2(r.right() - m, r.bottom() - m / 2.0)), 0.0, DOOR_IN);
        }
        'N' => match object_at(fm, x, y) {
            Some(o) if o["kind"] == "berry" => berry(p, r, t, ppp, o, icons),
            o => object(p, r, t, ppp, o.map_or(("person", "", false, ""), |o| {
                (o["kind"].as_str().unwrap_or("person"), o["facing"].as_str().unwrap_or(""), o["trainer"] == "new",
                 o["thing"].as_str().unwrap_or(""))
            })),
        },
        _ => {}
    }
}

/// A berry tree in its cell: brown soil; growing, a green sprout taller at each stage (a pink flower last) and a blue
/// drop when its stage is not watered yet; ripe, its fruit's bag picture (else a red berry); picked today (Gen 2),
/// that picture faded on a green tree.
fn berry(p: &Painter, r: Rect, t: f32, ppp: f32, o: &Value, icons: &std::collections::HashMap<String, (eframe::egui::TextureId, [usize; 2])>) {
    let c = r.center();
    let state = o["state"].as_str().unwrap_or("");
    let pic = o["icon"].as_str().and_then(|path| icons.get(path)).copied();
    let image = |tint: Color32, scale: f32| -> bool {
        let Some((tex, [w, h])) = pic else { return false };
        let fit = (t * scale * ppp) / w.max(h) as f32;
        let k = if fit >= 1.0 { fit.floor() } else { fit } / ppp;
        let size = vec2(w as f32 * k, h as f32 * k);
        let min = ((c - size / 2.0).to_vec2() * ppp).round() / ppp;
        p.image(tex, Rect::from_min_size(min.to_pos2(), size), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), tint);
        true
    };
    match state {
        "ripe" => {
            if !image(Color32::WHITE, 1.1) {
                let rad = t / 3.2;
                p.circle(c + vec2(0.0, t / 12.0), rad, BERRY_RED, Stroke::new(1.0, OUTLINE));
                p.line_segment([c - vec2(0.0, rad * 0.6), c - vec2(-rad * 0.5, rad * 1.3)], Stroke::new((t / 10.0).max(1.0), SPROUT));
            }
        }
        "picked" => {
            p.circle(c, t / 2.0 - t / 8.0, TREE, Stroke::new(1.0, OUTLINE));
            if !image(Color32::from_white_alpha(90), 0.7) {
                p.circle_filled(c, t / 7.0, shade(BERRY_RED, 0.5));
            }
        }
        _ => growing(p, r, c, t, ppp, o),
    }
}

/// A berry tree not ripe yet (berry's last case): its soil with furrows, the sprout of its stage, the drop when
/// that stage is not watered yet.
fn growing(p: &Painter, r: Rect, c: Pos2, t: f32, ppp: f32, o: &Value) {
    let soil = r.shrink(t / 8.0);
    p.rect(soil, t / 8.0, SOIL, Stroke::new(1.0, OUTLINE), eframe::egui::StrokeKind::Inside);
    let furrow = Stroke::new((t / 14.0).max(1.0 / ppp), shade(SOIL, 0.7));
    for k in [0.35, 0.65] {
        let y = soil.top() + soil.height() * k;
        p.line_segment([pos2(soil.left() + t / 8.0, y), pos2(soil.right() - t / 8.0, y)], furrow);
    }
    let tall = match o["stage"].as_str().unwrap_or("") {
        "planted" => 0.12,
        "sprouted" => 0.3,
        "taller" => 0.5,
        "flowering" => 0.55,
        _ => return, // empty soil
    };
    let foot = pos2(c.x, soil.bottom() - t / 8.0);
    let top = foot - vec2(0.0, t * tall);
    let stem = Stroke::new((t / 9.0).max(1.0), SPROUT);
    p.line_segment([foot, top], stem);
    if tall >= 0.3 {
        let leaf = t * tall * 0.45;
        p.line_segment([foot - vec2(0.0, t * tall * 0.45), foot - vec2(leaf, t * tall * 0.75)], stem);
        p.line_segment([foot - vec2(0.0, t * tall * 0.45), foot - vec2(-leaf, t * tall * 0.75)], stem);
    }
    if o["stage"] == "flowering" {
        p.circle(top, t / 7.0, FLOWER, Stroke::new(1.0, OUTLINE));
    }
    if o["water"].as_bool() == Some(true) {
        // a drop in the top right corner: watering this stage gives more berries
        let d = pos2(r.right() - t / 5.0, r.top() + t / 4.0);
        let rad = (t / 8.0).max(1.5 / ppp);
        p.add(eframe::egui::Shape::convex_polygon(
            vec![d - vec2(0.0, rad * 2.0), d + vec2(rad * 0.95, rad * 0.1), d - vec2(rad * 0.95, -rad * 0.1)],
            DROP,
            Stroke::NONE,
        ));
        p.circle_filled(d + vec2(0.0, rad * 0.3), rad, DROP);
    }
}

/// An object in its cell: a person a red disc with a dark notch on the side it looks to; an item a small Poké
/// Ball; a thing by its name (`thing`): a Strength boulder a round grey stone with a light top, a Rock Smash rock a
/// brown one with a crack, a Cut tree the drawn map's 'C' crown; anything else a grey rounded block.
fn object(p: &Painter, r: Rect, t: f32, ppp: f32, (kind, facing, fresh, thing): (&str, &str, bool, &str)) {
    let c = r.center();
    let rad = t / 2.0 - t / 6.0;
    match kind {
        "item" => {
            let rad = rad * 0.85;
            p.circle_filled(c, rad, BALL_WHITE);
            let top: Vec<Pos2> = (0..=12).map(|i| std::f32::consts::PI * i as f32 / 12.0).map(|a| c + vec2(a.cos() * rad, -a.sin() * rad)).collect();
            p.add(eframe::egui::Shape::convex_polygon(top, BALL_RED, Stroke::NONE));
            p.line_segment([c - vec2(rad, 0.0), c + vec2(rad, 0.0)], Stroke::new((rad * 0.25).max(1.0), OUTLINE));
            p.circle_stroke(c, rad, Stroke::new(1.0, OUTLINE));
            p.circle_filled(c, rad * 0.32, BALL_WHITE);
        }
        "thing" => thing_shape(p, r, c, t, ppp, thing),
        _ => {
            p.circle(c, rad, if fresh { TRAINER } else { PERSON }, Stroke::new(1.0, OUTLINE));
            if fresh {
                // a trainer not beaten yet: an exclamation mark inside (the games' own when one spots the player)
                let k = rad * 0.55;
                let w = (rad * 0.28).max(1.0);
                p.line_segment([c - vec2(0.0, k), c + vec2(0.0, k * 0.25)], Stroke::new(w, TRAINER_MARK));
                p.circle_filled(c + vec2(0.0, k * 0.8), w * 0.6, TRAINER_MARK);
            }
            // where it looks: a dark triangle against that side of the disc (a trainer sees along it)
            let d = match facing {
                "up" => vec2(0.0, -1.0),
                "down" => vec2(0.0, 1.0),
                "left" => vec2(-1.0, 0.0),
                "right" => vec2(1.0, 0.0),
                _ => return,
            };
            let side = vec2(-d.y, d.x);
            let tip = c + d * (rad + t / 6.0);
            let base = c + d * (rad * 0.25);
            let pts = vec![tip, base + side * rad * 0.7, base - side * rad * 0.7];
            p.add(eframe::egui::Shape::convex_polygon(pts, OUTLINE, Stroke::NONE));
        }
    }
}

/// A thing in its cell (object's "thing" case), by its name: boulder, rock, Cut tree, sign, statue, sheet, amber
/// stone, doll, greyed ball, else a grey rounded block.
fn thing_shape(p: &Painter, r: Rect, c: Pos2, t: f32, ppp: f32, thing: &str) {
    let line = Stroke::new((t / 12.0).max(1.0 / ppp), OUTLINE);
    let big = t / 2.0 - t / 10.0;
    match thing {
        "boulder" => {
            p.circle(c, big, BOULDER, line);
            p.circle_filled(c + vec2(-big * 0.3, -big * 0.35), big * 0.3, BOULDER_LIGHT);
        }
        "rock" => {
            p.circle(c, big * 0.9, ROCK, line);
            if t >= 6.0 {
                // the crack Rock Smash opens
                let k = big * 0.55;
                let crack = Stroke::new((t / 14.0).max(1.0 / ppp), OUTLINE);
                p.line_segment([c + vec2(-k * 0.2, -k), c + vec2(k * 0.15, -k * 0.1)], crack);
                p.line_segment([c + vec2(k * 0.15, -k * 0.1), c + vec2(-k * 0.25, k * 0.45)], crack);
            }
        }
        "cut" => {
            p.circle(c, big, CUT, line);
            if t >= 6.0 {
                let k = t / 5.0;
                p.line_segment([c + vec2(-k, k), c + vec2(k, -k)], Stroke::new((t / 10.0).max(1.0 / ppp), OUTLINE));
            }
        }
        // a sign: a wooden board on its post
        "sign" => {
            p.rect_filled(Rect::from_center_size(c + vec2(0.0, big * 0.45), vec2(t / 7.0, big)), 0.0, WOOD_DARK);
            p.rect(Rect::from_center_size(c - vec2(0.0, big * 0.2), vec2(big * 1.8, big * 1.1)), t / 12.0, WOOD, line, eframe::egui::StrokeKind::Inside);
        }
        // a statue: a grey pillar on its base
        "statue" | "triangle" => {
            p.rect(Rect::from_center_size(c + vec2(0.0, big * 0.7), vec2(big * 1.7, big * 0.5)), 0.0, STONE_DARK, line, eframe::egui::StrokeKind::Inside);
            p.rect(Rect::from_center_size(c - vec2(0.0, big * 0.2), vec2(big * 1.0, big * 1.5)), t / 10.0, STONE, line, eframe::egui::StrokeKind::Inside);
        }
        // a sheet: paper, clipboard, Pokédex, town map
        "paper" | "clipboard" | "pokedex" | "town_map" => sheet(p, c, t, ppp, big, line),
        // a fossil, the Old Amber, a gem, the meteorite: an amber stone
        "fossil" | "old_amber" | "gem" | "meteorite" => {
            let pts = vec![c + vec2(0.0, -big), c + vec2(big * 0.85, 0.0), c + vec2(0.0, big), c - vec2(big * 0.85, 0.0)];
            p.add(eframe::egui::Shape::convex_polygon(pts, AMBER, line));
        }
        // a doll / cushion: a pink body and head
        "doll" => {
            p.circle(c + vec2(0.0, big * 0.25), big * 0.75, DOLL, line);
            p.circle(c - vec2(0.0, big * 0.55), big * 0.45, DOLL, line);
        }
        // a Poké Ball that is no item: the item's ball, greyed
        "ball" => {
            let rad = big * 0.8;
            p.circle_filled(c, rad, hex(0xc8c8c8));
            let top: Vec<Pos2> = (0..=12).map(|i| std::f32::consts::PI * i as f32 / 12.0).map(|a| c + vec2(a.cos() * rad, -a.sin() * rad)).collect();
            p.add(eframe::egui::Shape::convex_polygon(top, hex(0x8a8a8a), Stroke::NONE));
            p.circle_stroke(c, rad, Stroke::new(1.0, OUTLINE));
        }
        _ => {
            p.rect(r.shrink(t / 5.0), t / 6.0, THING, Stroke::new(1.0, OUTLINE), eframe::egui::StrokeKind::Inside);
        }
    }
}

/// A sheet (paper, clipboard, Pokédex, town map): the page, and its lines of ink when the cell is big enough.
fn sheet(p: &Painter, c: Pos2, t: f32, ppp: f32, big: f32, line: Stroke) {
    p.rect(Rect::from_center_size(c, vec2(big * 1.3, big * 1.7)), t / 14.0, PAPER, line, eframe::egui::StrokeKind::Inside);
    if t >= 8.0 {
        for k in [-0.4, 0.0, 0.4] {
            p.line_segment([c + vec2(-big * 0.4, big * k), c + vec2(big * 0.4, big * k)], Stroke::new((t / 18.0).max(1.0 / ppp), PAPER_INK));
        }
    }
}

/// The text map (`./g map`: two lines of column numbers, then each row after its number on 4 characters): the
/// character under `at` (a point of the laid out text, from its top left corner) -> its box in the text and what
/// it is: a map cell described like the drawn map's, or a row / column number.
pub fn text_hit(galley: &eframe::egui::Galley, at: eframe::egui::Vec2, fm: &Value, px: i64, py: i64) -> Option<(Rect, String)> {
    let (line, row) = galley.rows.iter().enumerate().find(|(_, r)| (r.rect.top()..r.rect.bottom()).contains(&at.y))?;
    let col = row.glyphs.iter().position(|g| (g.pos.x..g.pos.x + g.advance_width).contains(&at.x))?;
    let g = &row.glyphs[col];
    let boxed = Rect::from_min_max(pos2(g.pos.x, row.rect.top()), pos2(g.pos.x + g.advance_width, row.rect.bottom()));
    let rows = fm["rows"].as_array()?;
    let (mh, mw) = (rows.len() as i64, rows.first()?.as_str()?.chars().count() as i64);
    let (x, y) = (col as i64 - 4, line as i64 - 2);
    let (ox, oy) = origin(fm);
    let what = match ((0..mw).contains(&x), (0..mh).contains(&y)) {
        (true, true) => describe(fm, x, y, px, py),
        (true, false) if y < 0 => crate::trf!("colonne x = {}", "column x = {}", x + ox),
        (false, true) if x < 0 => crate::trf!("ligne y = {}", "row y = {}", y + oy),
        _ => return None,
    };
    Some((boxed, what))
}
