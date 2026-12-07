//! The Partie panel's "Pokédex" tab: the Pokémon seen and caught in the game being played, in the order and with
//! the numbers of the list the game's own Pokédex shows now (regional, or national once the game has it).
//!
//! The engine's `pokedex` (src/pokedex.py) is small and comes with every state: the caught / seen flags as hex (bit
//! national number - 1), the list shown, its counts, and `file`: the game's lists and names, written once by the
//! engine (data/icons/<game>/dex/dex.json), read here once. A grid of party icons (or a list, the switch of the first
//! line): caught ones with a small Poké Ball, seen ones dimmed, the others a dark shadow with no name; the name in the
//! panel's language under the mouse. Only the rows on screen are drawn (`show_rows`); nothing moves by itself.
//!
//! A line of filters over the bar: a search (a name in any language, or a number), the order (the regional list, the
//! national one, by name), what is known (caught, not caught...), a type, a generation, the shiny ones the player has
//! (team and PC: the engine's `shiny` flags; no game's Pokédex before Gen 5 records a shiny). A click on a species
//! pins its card over the list: its pictures, normal and shiny, its page, and its forms (dex.json's "forms" names, the
//! peek's `forms`: what the game's Pokédex recorded and the forms the player has; pictures data/icons/<game>/forms/).

use crate::fonts::{self, mono};
use crate::model::{col, hex, tr};
use crate::ui::IconOf;
use eframe::egui::{self, pos2, vec2, Align, Align2, Color32, FontFamily, FontId, Rect, RichText, Sense, Shape, Stroke, StrokeKind, TextureId};
use serde_json::Value;
use std::collections::HashMap;
use std::time::Instant;

/// The panel's text size (ui.rs SIDE_SIZE).
const SIDE: f32 = 14.0;
const TILE: Color32 = hex(0x131820);
const TILE_DARK: Color32 = hex(0x0f1216);
const HOVER: Color32 = hex(0x1d2733);
const LINE: Color32 = hex(0x2a3340);
/// every other line of the list
const STRIPE: Color32 = hex(0x13161b);
/// a species never seen: its icon multiplied by this (a dark shadow, its inside too dark to tell)
const SHADOW: Color32 = hex(0x1c222b);
/// a species seen, not caught: its icon dimmed
const SEEN_TINT: Color32 = hex(0x7a7a7a);

/// One list of the book: national numbers in the game's order; the number written is `first` + the place in the
/// list (`own`) or the national number.
struct List {
    order: Vec<u16>,
    first: u16,
    own: bool,
}

/// A game's lists and names (dex.json), read once.
struct Book {
    file: String,
    icons: String,
    /// per national number: [French, English(, Japanese)]
    names: Vec<Vec<String>>,
    lists: HashMap<String, List>,
    /// per national number: what the game's own Pokédex page says (category, height, weight, types, text); Null
    /// when the engine could not read it (an older book: none)
    entries: Vec<Value>,
    /// the fields the game's page shows of a species only seen, and of one caught
    show_seen: Vec<String>,
    show_caught: Vec<String>,
    /// per national number: its types (the filter; empty when not known)
    types: Vec<Vec<String>>,
    /// the species with forms in this game: per form number, [French, English]
    forms: HashMap<u16, Vec<Vec<String>>>,
}

impl Book {
    fn read(file: &str) -> Option<Book> {
        let v: Value = serde_json::from_str(&std::fs::read_to_string(file).ok()?).ok()?;
        let names: Vec<Vec<String>> = v["names"]
            .as_array()?
            .iter()
            .map(|n| n.as_array().map(|a| a.iter().map(|s| s.as_str().unwrap_or("?").to_string()).collect()).unwrap_or_default())
            .collect();
        let mut lists = HashMap::new();
        for (k, l) in v["lists"].as_object()? {
            let order = l["order"].as_array()?.iter().filter_map(|n| n.as_u64().map(|n| n as u16)).collect();
            lists.insert(k.clone(), List { order, first: l["first"].as_u64().unwrap_or(1) as u16, own: l["numbers"].as_str() == Some("own") });
        }
        // (Gen 1 / 2 have no national list of their own: the numbers in order, for the order picker)
        let size = names.len().saturating_sub(1) as u16;
        lists.entry("national".to_string()).or_insert_with(|| List { order: (1..=size).collect(), first: 1, own: false });
        let strings = |v: &Value| -> Vec<String> { v.as_array().map(|a| a.iter().filter_map(|s| s.as_str().map(str::to_string)).collect()).unwrap_or_default() };
        let fields = |k: &str| strings(&v["show"][k]);
        let types = v["types"].as_array().map(|a| a.iter().map(strings).collect()).unwrap_or_default();
        let forms = v["forms"]
            .as_object()
            .map(|o| o.iter().filter_map(|(k, f)| Some((k.parse().ok()?, f.as_array()?.iter().map(strings).collect()))).collect())
            .unwrap_or_default();
        Some(Book {
            file: file.to_string(),
            icons: v["icons"].as_str().unwrap_or("").to_string(),
            names,
            lists,
            entries: v["entries"].as_array().cloned().unwrap_or_default(),
            show_seen: fields("seen"),
            show_caught: fields("caught"),
            types,
            forms,
        })
    }

    /// The party icon's file of a species (the same path as the team cards': one texture for both).
    fn icon_path(&self, n: u16) -> String {
        std::path::Path::new(&self.icons).join(format!("{n}.png")).to_string_lossy().into_owned()
    }

    /// A form's picture (icons.py: forms/<n>-<form>.png).
    fn form_path(&self, n: u16, f: u16) -> String {
        std::path::Path::new(&self.icons).join("forms").join(format!("{n}-{f}.png")).to_string_lossy().into_owned()
    }

    /// Its shiny party icon (icons.py: <n>s.png; not there for Gen 1, which has none).
    fn shiny_path(&self, n: u16) -> String {
        std::path::Path::new(&self.icons).join(format!("{n}s.png")).to_string_lossy().into_owned()
    }

    /// Whether the search `q` (folded, `fold`) finds species `n`, written `num`: a number, or a part of its name in
    /// any of the languages.
    fn found(&self, n: u16, num: u16, q: &str) -> bool {
        if let Ok(v) = q.parse::<u16>() {
            return v == num || v == n;
        }
        self.names.get(n as usize).is_some_and(|row| row.iter().any(|s| fold(s).contains(q)))
    }

    fn name(&self, n: u16, lang: &str) -> &str {
        let row = self.names.get(n as usize).map(Vec::as_slice).unwrap_or(&[]);
        let i = match lang {
            "en" => 1,
            "jp" if row.len() > 2 => 2,
            "jp" => 1,
            _ => 0,
        };
        row.get(i).or(row.first()).map(String::as_str).unwrap_or("?")
    }
}

/// The tab's own state, kept between frames: the book read, the view picked.
#[derive(Default)]
pub struct DexState {
    book: Option<Book>,
    /// a file that could not be read, and when (tried again a few seconds later)
    failed: Option<(String, Instant)>,
    /// one line per species instead of the grid
    list: bool,
    started: bool,
    /// test (OPEN=dex-hover): the bubble of the first species caught, as if the mouse were on it
    test_hover: bool,
    /// the order picked (None: the list the game's own Pokédex shows)
    order: Option<Order>,
    /// what is shown of the list (`SHOW`'s place: all, caught...)
    show: usize,
    /// a type, a generation (1...) picked; the search's text; the shiny ones only
    kind: Option<String>,
    gen: Option<u16>,
    search: String,
    shiny: bool,
    /// the species clicked (national number): its card over the list
    pick: Option<u16>,
    /// test (OPEN=dex-card): the first species caught pinned; (OPEN=dex-forms) the first one with forms seen
    test_pick: bool,
    test_forms: bool,
}

/// The order of the list: the regional Pokédex's, the national one's, by name (the game's list, by name).
#[derive(Clone, Copy, PartialEq)]
enum Order {
    Regional,
    National,
    Name,
}

/// What the list shows: [French, English, Japanese].
const SHOW: [[&str; 3]; 5] = [
    ["tous", "all", "ぜんぶ"],
    ["capturés", "caught", "つかまえた"],
    ["pas capturés", "not caught", "まだ つかまえていない"],
    ["vus, pas capturés", "seen, not caught", "みただけ"],
    ["jamais vus", "never seen", "まだ みていない"],
];

/// The last national number of each generation.
const GEN_END: [u16; 5] = [151, 251, 386, 493, 649];

/// The types in the games' own order.
const TYPE_ORDER: [&str; 17] = [
    "NORMAL", "FIRE", "WATER", "GRASS", "ELECTRIC", "ICE", "FIGHTING", "POISON", "GROUND", "FLYING", "PSYCHIC", "BUG", "ROCK", "GHOST",
    "DRAGON", "DARK", "STEEL",
];

fn gen_of(n: u16) -> u16 {
    GEN_END.iter().position(|&e| n <= e).map_or(6, |g| g as u16 + 1)
}

/// A text for the search: in small letters, without accents (Bulbizarre = bulbizarre, Évoli = evoli).
fn fold(s: &str) -> String {
    s.chars()
        .flat_map(char::to_lowercase)
        .map(|c| match c {
            'à' | 'â' | 'ä' | 'á' => 'a',
            'é' | 'è' | 'ê' | 'ë' => 'e',
            'î' | 'ï' | 'í' => 'i',
            'ô' | 'ö' | 'ó' => 'o',
            'ù' | 'û' | 'ü' | 'ú' => 'u',
            'ç' => 'c',
            c => c,
        })
        .collect()
}

/// What the game knows of a species.
#[derive(Clone, Copy, PartialEq)]
enum Known {
    Caught,
    Seen,
    Unknown,
}

fn bits(text: &str) -> Vec<u8> {
    (0..text.len() / 2).map(|i| u8::from_str_radix(text.get(2 * i..2 * i + 2).unwrap_or("00"), 16).unwrap_or(0)).collect()
}

fn bit(v: &[u8], n: u16) -> bool {
    n > 0 && v.get((n as usize - 1) / 8).is_some_and(|b| b >> ((n - 1) % 8) & 1 == 1)
}

pub fn view(ui: &mut egui::Ui, g: &Value, lang: &str, st: &mut DexState, icon: IconOf) {
    let word = |fr: &'static str, en: &'static str, jp: &'static str| match lang {
        "en" => en,
        "jp" => jp,
        _ => fr,
    };
    let font = mono(SIDE);
    let small = mono(SIDE - 2.0);
    let d = &g["pokedex"];
    if d["none"].as_bool() == Some(true) {
        let t = word("Pas de Pokédex dans ce jeu (Donjon Mystère).", "No Pokédex in this game (Mystery Dungeon).", "このゲームには ずかんが ありません");
        ui.label(RichText::new(t).font(font).color(col::DIM));
        return;
    }
    let file = d["file"].as_str().unwrap_or("");
    if file.is_empty() {
        let t = word(
            "Pokédex illisible pour l'instant (écran titre, ou l'équipe pas encore lue)",
            "Pokédex not readable yet (title screen, or the team not read yet)",
            "ずかんは まだ よめません",
        );
        ui.label(RichText::new(t).font(font).color(col::DIM));
        return;
    }
    if !st.started {
        st.started = true;
        // (test: OPEN=dex-list starts on the list view)
        let open = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
        st.list = open == "dex-list";
        st.test_hover = open == "dex-hover";
        st.test_pick = open == "dex-card";
        st.test_forms = open == "dex-forms";
        if open == "dex-filter" {
            // (caught ones, by name)
            st.show = 1;
            st.order = Some(Order::Name);
        }
    }
    if st.book.as_ref().map(|b| b.file.as_str()) != Some(file) {
        let retry = st.failed.as_ref().is_none_or(|(f, at)| f != file || at.elapsed().as_secs() >= 3);
        if retry {
            st.book = Book::read(file);
            st.failed = st.book.is_none().then(|| (file.to_string(), Instant::now()));
        }
    }
    let key = d["list"].as_str().unwrap_or("");
    let Some((book, list)) = st.book.as_ref().and_then(|b| b.lists.get(key).map(|l| (b, l))) else {
        let t = word("Pokédex : liste illisible", "Pokédex: list not readable", "ずかん：よめません");
        ui.label(RichText::new(t).font(font).color(col::DIM));
        return;
    };
    let (owned, seen) = (bits(d["owned"].as_str().unwrap_or("")), bits(d["seen"].as_str().unwrap_or("")));
    let known = |n: u16| {
        if bit(&owned, n) {
            Known::Caught
        } else if bit(&seen, n) {
            Known::Seen
        } else {
            Known::Unknown
        }
    };
    let shiny_bits = bits(d["shiny"].as_str().unwrap_or(""));
    let shiny = |n: u16| bit(&shiny_bits, n);

    // first line: the list's name, its counts, the view switch
    let title = match key {
        "johto" => word("Pokédex de Johto", "Johto Pokédex", "ジョウトずかん"),
        "hoenn" => word("Pokédex de Hoenn", "Hoenn Pokédex", "ホウエンずかん"),
        "sinnoh" => word("Pokédex de Sinnoh", "Sinnoh Pokédex", "シンオウずかん"),
        "unova" => word("Pokédex d'Unys", "Unova Pokédex", "イッシュずかん"),
        "national" => word("Pokédex National", "National Pokédex", "ぜんこくずかん"),
        _ => word("Pokédex de Kanto", "Kanto Pokédex", "ポケモンずかん"),
    };
    let bold = FontId::new(SIDE, FontFamily::Name("bold".into()));
    let size = d["size"].as_u64().unwrap_or(list.order.len() as u64);
    let (seen_n, owned_n) = (d["seen_n"].as_u64().unwrap_or(0), d["owned_n"].as_u64().unwrap_or(0));
    // (the panel's width, taken before anything is laid out: the filters' line must not widen it)
    let width = ui.available_width() - 12.0;
    let mut pick = None;
    ui.horizontal(|ui| {
        ui.label(RichText::new(title).font(bold.clone()).color(col::GOLD));
        ui.add_space(8.0);
        ui.label(RichText::new(word("vus", "seen", "みつけた")).font(small.clone()).color(col::GREY));
        ui.label(RichText::new(seen_n.to_string()).font(font.clone()).color(col::LIGHT));
        ui.add_space(4.0);
        ui.label(RichText::new(word("pris", "caught", "つかまえた")).font(small.clone()).color(col::GREY));
        ui.label(RichText::new(format!("{owned_n} / {size}")).font(font.clone()).color(col::CLAUDE));
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
            ui.add_space(12.0);
            // (laid out from the right: the last one first)
            let views = [
                (tr("grille", "grid"), !st.list, tr("une icône par Pokémon", "one icon per Pokémon")),
                (tr("liste", "list"), st.list, tr("une ligne par Pokémon", "one line per Pokémon")),
            ];
            if let Some(i) = toggles(ui, &views) {
                pick = Some(i == 1);
            }
        });
    });
    if let Some(l) = pick {
        st.list = l;
    }
    // the filters
    let regional = book.lists.keys().find(|k| *k != "national").cloned().unwrap_or_default();
    let two = book.lists.get(&regional).zip(book.lists.get("national")).is_some_and(|(r, n)| r.order != n.order);
    let follow = if key == "national" || !two { Order::National } else { Order::Regional };
    let order = st.order.unwrap_or(follow);
    let gens = GEN_END.iter().filter(|&&e| e <= book.names.len().saturating_sub(1) as u16).count() as u16;
    let kinds: Vec<&str> = TYPE_ORDER.iter().copied().filter(|t| book.types.iter().any(|v| v.iter().any(|x| x == t))).collect();
    ui.add_space(2.0);
    ui.horizontal_wrapped(|ui| {
        ui.set_max_width(width);
        ui.spacing_mut().item_spacing.y = 4.0;
        // (a combo box is laid out in a child ui, which the wrapping does not move: a new row when it would not fit)
        let fit = |ui: &mut egui::Ui, w: f32| {
            if ui.available_size_before_wrap().x < w {
                ui.end_row();
            }
        };
        let hint = word("chercher : nom, n°", "search: name, No.", "なまえ・ばんごう");
        ui.add(egui::TextEdit::singleline(&mut st.search).hint_text(hint).font(small.clone()).desired_width(140.0));
        let region = match regional.as_str() {
            "johto" => "Johto",
            "hoenn" => "Hoenn",
            "sinnoh" => "Sinnoh",
            "unova" => word("Unys", "Unova", "イッシュ"),
            _ => "Kanto",
        };
        let mut items = Vec::new();
        if two {
            items.push((Order::Regional, region, word("l'ordre du Pokédex régional", "the regional Pokédex's order", "ちほうずかんの じゅん")));
            items.push((Order::National, word("National", "National", "ぜんこく"), word("l'ordre du Pokédex national (tous les Pokémon du jeu)", "the National Pokédex's order (all the game's Pokémon)", "ぜんこくずかんの じゅん")));
        } else {
            items.push((Order::National, "n°", word("l'ordre du Pokédex", "the Pokédex's order", "ずかんの じゅん")));
        }
        items.push((Order::Name, "A→Z", word("par nom", "by name", "なまえじゅん")));
        fit(ui, 200.0);
        let shown: Vec<(&str, bool, &str)> = items.iter().map(|(o, l, t)| (*l, *o == order, *t)).collect();
        if let Some(i) = toggles(ui, &shown) {
            let o = items[i].0;
            st.order = (o != follow).then_some(o);
        }
        ui.spacing_mut().item_spacing.x = 6.0;
        let pick_word = |w: &[&'static str; 3]| match lang {
            "en" => w[1],
            "jp" => w[2],
            _ => w[0],
        };
        fit(ui, 155.0);
        egui::ComboBox::from_id_salt("dex-show").width(120.0).selected_text(RichText::new(pick_word(&SHOW[st.show])).font(small.clone()).color(if st.show > 0 { col::LIGHT } else { col::GREY })).show_ui(ui, |ui| {
            for (i, w) in SHOW.iter().enumerate() {
                ui.selectable_value(&mut st.show, i, RichText::new(pick_word(w)).font(small.clone()));
            }
        });
        if !kinds.is_empty() {
            let label = st.kind.as_deref().map_or_else(|| word("tous types", "all types", "すべての タイプ").to_string(), |t| crate::cards::type_name(t, lang, false));
            let c = st.kind.as_deref().map_or(col::GREY, crate::cards::type_colour);
            fit(ui, 145.0);
            egui::ComboBox::from_id_salt("dex-type").width(110.0).selected_text(RichText::new(label).font(small.clone()).color(c)).show_ui(ui, |ui| {
                ui.selectable_value(&mut st.kind, None, RichText::new(word("tous types", "all types", "すべての タイプ")).font(small.clone()));
                for t in &kinds {
                    let text = RichText::new(crate::cards::type_name(t, lang, false)).font(small.clone()).color(crate::cards::type_colour(t));
                    ui.selectable_value(&mut st.kind, Some(t.to_string()), text);
                }
            });
        }
        if gens > 1 {
            let gen_word = |g: u16| match lang {
                "en" => format!("Gen {g}"),
                "jp" => format!("だい{g}せだい"),
                _ => format!("{g}G"),
            };
            let label = st.gen.map_or_else(|| word("toutes gén.", "all gens", "すべての せだい").to_string(), gen_word);
            fit(ui, 135.0);
            egui::ComboBox::from_id_salt("dex-gen").width(100.0).selected_text(RichText::new(label).font(small.clone()).color(if st.gen.is_some() { col::LIGHT } else { col::GREY })).show_ui(ui, |ui| {
                ui.selectable_value(&mut st.gen, None, RichText::new(word("toutes gén.", "all gens", "すべての せだい")).font(small.clone()));
                for g in 1..=gens {
                    let first = if g == 1 { 1 } else { GEN_END[g as usize - 2] + 1 };
                    let text = format!("{}  ({first:03}-{:03})", gen_word(g), GEN_END[g as usize - 1]);
                    ui.selectable_value(&mut st.gen, Some(g), RichText::new(text).font(small.clone()));
                }
            });
        }
        ui.spacing_mut().item_spacing.x = 2.0;
        let tip = word(
            "seulement les Pokémon possédés en shiny (équipe et boîtes du PC), en shiny",
            "only the Pokémon the player has shiny (team and PC boxes), drawn shiny",
            "いろちがいを もっている ポケモン",
        );
        fit(ui, 110.0);
        if gens > 1 && chip(ui, "★ Shiny", st.shiny, tip) {
            st.shiny = !st.shiny;
        }
        let any = st.show > 0 || st.kind.is_some() || st.gen.is_some() || st.shiny || !st.search.trim().is_empty();
        if any && chip(ui, "×", false, word("effacer les filtres", "clear the filters", "けす")) {
            (st.show, st.kind, st.gen, st.shiny) = (0, None, None, false);
            st.search.clear();
        }
        ui.spacing_mut().item_spacing.x = 8.0;
    });
    ui.add_space(2.0);
    // caught and seen of the list, on a thin bar
    let (bar, _) = ui.allocate_exact_size(vec2(width, 6.0), Sense::hover());
    let part = |k: u64| bar.width() * (k as f32 / size.max(1) as f32).min(1.0);
    let p = ui.painter();
    p.rect_filled(bar.shrink2(vec2(0.0, 1.0)), 2.0, hex(0x2c323c));
    p.rect_filled(Rect::from_min_size(bar.min + vec2(0.0, 1.0), vec2(part(seen_n), 4.0)), 2.0, hex(0x56606e));
    p.rect_filled(Rect::from_min_size(bar.min + vec2(0.0, 1.0), vec2(part(owned_n), 4.0)), 2.0, col::CLAUDE);
    // the whole count, when the game's list is a regional one and Pokémon out of it are known
    let (seen_all, owned_all) = (d["seen_all"].as_u64().unwrap_or(0), d["owned_all"].as_u64().unwrap_or(0));
    if key != "national" && (seen_all > seen_n || owned_all > owned_n) {
        let t = match lang {
            "en" => format!("all Pokémon: {seen_all} seen, {owned_all} caught"),
            "jp" => format!("ぜんぶ：みつけた {seen_all}　つかまえた {owned_all}"),
            _ => format!("tous les Pokémon : {seen_all} vus, {owned_all} pris"),
        };
        ui.label(RichText::new(t).font(small.clone()).color(col::DIM));
    }

    // the rows shown: (written number, national number), the filters applied
    let base = match st.order {
        Some(Order::Regional) => book.lists.get(&regional),
        Some(Order::National) => book.lists.get("national"),
        _ => None,
    }
    .unwrap_or(list);
    let q = fold(st.search.trim());
    let mut rows: Vec<(u16, u16)> = base
        .order
        .iter()
        .enumerate()
        .map(|(i, &n)| (if base.own { i as u16 + base.first } else { n }, n))
        .filter(|&(num, n)| {
            let k = known(n);
            let show = match st.show {
                1 => k == Known::Caught,
                2 => k != Known::Caught,
                3 => k == Known::Seen,
                4 => k == Known::Unknown,
                _ => true,
            };
            show && st.kind.as_ref().is_none_or(|t| book.types.get(n as usize).is_some_and(|v| v.contains(t)))
                && st.gen.is_none_or(|g| gen_of(n) == g)
                && (!st.shiny || shiny(n))
                && (q.is_empty() || book.found(n, num, &q))
        })
        .collect();
    if order == Order::Name {
        // (a species never seen has no name to sort by: at the end, by number)
        rows.sort_by_cached_key(|&(num, n)| if known(n) == Known::Unknown { (1, String::new(), num) } else { (0, fold(book.name(n, lang)), num) });
    }
    if rows.len() != base.order.len() {
        let t = match lang {
            "en" => format!("{} of {} shown", rows.len(), base.order.len()),
            "jp" => format!("{} / {}", rows.len(), base.order.len()),
            _ => format!("{} affichés sur {}", rows.len(), base.order.len()),
        };
        ui.label(RichText::new(t).font(small.clone()).color(col::DIM));
    }
    ui.add_space(4.0);
    let ppp = ui.ctx().pixels_per_point();
    if st.test_pick && st.pick.is_none() {
        st.pick = rows.iter().find(|r| known(r.1) == Known::Caught).map(|r| r.1);
    }
    if st.test_forms && st.pick.is_none() {
        let mut with: Vec<u16> = book.forms.keys().copied().collect();
        with.sort_by_key(|&n| (known(n) == Known::Unknown, d["forms"][n.to_string()].is_null(), n));
        st.pick = with.first().copied();
    }
    if let Some(n) = st.pick {
        let num = rows.iter().find(|r| r.1 == n).map_or(n, |r| r.0);
        let fd = &d["forms"][n.to_string()];
        if card(ui, book, (num, n, known(n)), (shiny(n), fd), (lang, width, ppp), &mut *icon) {
            st.pick = None;
        }
        ui.add_space(4.0);
    }

    // the species under the mouse: (written number, national number, what is known); the one clicked
    let mut hover: Option<(u16, u16, Known)> = None;
    let mut click = None;
    let mut test_at = None;
    let sheet = Sheet { book, rows: &rows, known: &known, shiny: &shiny, shiny_icons: st.shiny, pick: st.pick, lang, width, ppp };
    if st.list {
        sheet.list_view(ui, &mut hover, &mut click, icon);
    } else {
        sheet.grid_view(ui, st.test_hover, (&mut hover, &mut click), &mut test_at, icon);
    }
    if let Some(n) = click {
        st.pick = (st.pick != Some(n)).then_some(n);
    }
    if let (Some((num, n, k)), Some(at)) = (hover, test_at.or(ui.ctx().pointer_latest_pos())) {
        let name = if k == Known::Unknown { word("pas encore vu", "not seen yet", "まだ みていない") } else { book.name(n, lang) };
        let state = match k {
            Known::Caught if shiny(n) => Some(word("capturé · ★ shiny", "caught · ★ shiny", "つかまえた · ★")),
            Known::Caught => Some(word("capturé", "caught", "つかまえた")),
            Known::Seen => Some(word("vu", "seen", "みた")),
            Known::Unknown => None,
        };
        let entry = book.entries.get(n as usize).filter(|e| e.is_object() && k != Known::Unknown);
        let shown: &[String] = if k == Known::Caught { &book.show_caught } else { &book.show_seen };
        // (seen only: the game keeps the rest of its page for a species caught; the bubble says so)
        let more = k == Known::Seen && entry.is_some() && book.show_caught.iter().any(|f| !book.show_seen.contains(f));
        let page = entry.map(|e| (e, shown, more));
        bubble(ui.ctx(), at, &format!("{} {num:03}", word("N°", "No.", "No.")), name, state, k, page, lang);
    }
}

/// What the list's lines and the grid's tiles are drawn from: the book, the rows shown (written number, national
/// number), what the game knows of a species, whether the player has it shiny (`shiny_icons`: drawn shiny, the filter
/// on), the species pinned, their width.
struct Sheet<'a> {
    book: &'a Book,
    rows: &'a [(u16, u16)],
    known: &'a dyn Fn(u16) -> Known,
    shiny: &'a dyn Fn(u16) -> bool,
    shiny_icons: bool,
    pick: Option<u16>,
    lang: &'a str,
    width: f32,
    ppp: f32,
}

impl Sheet<'_> {
    /// A species' picture: its shiny one when the shiny filter is on (the normal one when there is none).
    fn picture(&self, n: u16, icon: IconOf) -> Option<(TextureId, [usize; 2])> {
        let shiny = (self.shiny_icons && (self.shiny)(n)).then(|| icon(&self.book.shiny_path(n))).flatten();
        shiny.or_else(|| icon(&self.book.icon_path(n)))
    }

    /// One line per species; `hover`: the species under the mouse (written number, national number, what is known);
    /// `click`: the one clicked.
    fn list_view(&self, ui: &mut egui::Ui, hover: &mut Option<(u16, u16, Known)>, click: &mut Option<u16>, icon: IconOf) {
        let small = mono(SIDE - 2.0);
        let row_h = (fonts::px(SIDE) + 12.0).max(28.0);
        let num_w = ui.fonts(|f| f.layout_no_wrap("000".into(), small.clone(), Color32::WHITE).size().x);
        egui::ScrollArea::vertical().id_salt("dex-list").auto_shrink([false, false]).show_rows(ui, row_h, self.rows.len(), |ui, rows| {
            for i in rows {
                let (num, n) = self.rows[i];
                let k = (self.known)(n);
                let (rect, resp) = ui.allocate_exact_size(vec2(self.width, row_h), Sense::click());
                let pt = ui.painter();
                if resp.hovered() {
                    pt.rect_filled(rect, 5.0, HOVER);
                    *hover = Some((num, n, k));
                } else if i % 2 == 1 {
                    pt.rect_filled(rect, 5.0, STRIPE);
                }
                if self.pick == Some(n) {
                    pt.rect_stroke(rect, 5.0, Stroke::new(1.5, col::GOLD), StrokeKind::Inside);
                }
                if resp.clicked() {
                    *click = Some(n);
                }
                self.list_line(pt, rect, (num, n, k), row_h, num_w, &mut *icon);
            }
        });
    }

    /// A list line in `rect` (species `n` written `num`, known `k`): its number, icon, name, and a ball when caught
    /// (a star before it when the player has it shiny) or "vu" when seen.
    fn list_line(&self, pt: &egui::Painter, rect: Rect, (num, n, k): (u16, u16, Known), row_h: f32, num_w: f32, icon: IconOf) {
        let (font, small) = (mono(SIDE), mono(SIDE - 2.0));
        let y = rect.center().y;
        let c = if k == Known::Unknown { col::TIME } else { col::GREY };
        pt.text(pos2(rect.left() + 8.0, y), Align2::LEFT_CENTER, format!("{num:03}"), small.clone(), c);
        let side = row_h - 4.0;
        let slot = Rect::from_min_size(pos2(rect.left() + 16.0 + num_w, rect.top() + 2.0), vec2(side * 1.2, side));
        species_icon(pt, slot, self.picture(n, icon), k, self.ppp);
        if (self.shiny)(n) {
            pt.text(pos2(rect.right() - 28.0, y), Align2::RIGHT_CENTER, "★", small.clone(), col::GOLD);
        }
        let (name, c) = match k {
            Known::Unknown => ("?????", col::TIME),
            Known::Seen => (self.book.name(n, self.lang), col::GREY),
            Known::Caught => (self.book.name(n, self.lang), col::LIGHT),
        };
        pt.text(pos2(slot.right() + 10.0, y), Align2::LEFT_CENTER, name, font, c);
        match k {
            Known::Caught => ball(pt, pos2(rect.right() - 16.0, y), 6.0),
            Known::Seen => {
                let seen = match self.lang {
                    "en" => "seen",
                    "jp" => "みた",
                    _ => "vu",
                };
                pt.text(pos2(rect.right() - 8.0, y), Align2::RIGHT_CENTER, seen, small, col::DIM);
            }
            Known::Unknown => {}
        }
    }

    /// Tiles: as many columns as fit, all the same width; one row of tiles per `show_rows` row. `hover`: the species
    /// under the mouse, `click` the one clicked; `test_hover` (test): the first species caught instead, its tile's
    /// centre in `test_at`.
    fn grid_view(&self, ui: &mut egui::Ui, test_hover: bool, (hover, click): (&mut Option<(u16, u16, Known)>, &mut Option<u16>), test_at: &mut Option<egui::Pos2>, icon: IconOf) {
        let gap = 4.0;
        let cols = (((self.width + gap) / (50.0 + gap)).floor() as usize).max(1);
        let tile_w = ((self.width - gap * (cols - 1) as f32) / cols as f32).floor();
        let num_h = fonts::px(SIDE - 3.0) + 2.0;
        let icon_h = 34.0;
        let tile_h = 4.0 + icon_h + num_h + 3.0;
        let rows = self.rows.len().div_ceil(cols);
        let tiles = Tiles { cols, tile_w, tile_h, gap, icon_h };
        egui::ScrollArea::vertical().id_salt("dex-grid").auto_shrink([false, false]).show_rows(ui, tile_h, rows, |ui, range| {
            for r in range {
                let (row, resp) = ui.allocate_exact_size(vec2(self.width, tile_h), Sense::click());
                let clicked = resp.clicked();
                self.grid_row(ui, row, r, &tiles, test_hover, hover, test_at, &mut *icon);
                if let Some(at) = clicked.then(|| resp.interact_pointer_pos()).flatten() {
                    let c = ((at.x - row.left()) / (tiles.tile_w + tiles.gap)).floor() as usize;
                    if let Some(&(_, n)) = self.rows.get(r * cols + c.min(cols - 1)) {
                        *click = Some(n);
                    }
                }
            }
        });
    }

    /// Row `r` of the grid's tiles in `row`: each species' icon, number, and a ball when caught; `hover` and `test_at`
    /// as `grid_view`'s.
    #[allow(clippy::too_many_arguments)]
    fn grid_row(
        &self,
        ui: &mut egui::Ui,
        row: Rect,
        r: usize,
        t: &Tiles,
        test_hover: bool,
        hover: &mut Option<(u16, u16, Known)>,
        test_at: &mut Option<egui::Pos2>,
        icon: IconOf,
    ) {
        let tiny = mono(SIDE - 3.0);
        for c in 0..t.cols {
            let i = r * t.cols + c;
            let Some(&(num, n)) = self.rows.get(i) else { break };
            let k = (self.known)(n);
            let rect = Rect::from_min_size(pos2(row.left() + c as f32 * (t.tile_w + t.gap), row.top()), vec2(t.tile_w, t.tile_h));
            let on = ui.rect_contains_pointer(rect);
            let pt = ui.painter();
            let fill = if on {
                HOVER
            } else if k == Known::Unknown {
                TILE_DARK
            } else {
                TILE
            };
            let edge = if self.pick == Some(n) {
                Stroke::new(1.5, col::GOLD)
            } else {
                Stroke::new(1.0, if on { col::GREY } else { LINE })
            };
            pt.rect(rect, 6.0, fill, edge, StrokeKind::Inside);
            let slot = Rect::from_min_size(rect.min + vec2(2.0, 4.0), vec2(t.tile_w - 4.0, t.icon_h));
            species_icon(pt, slot, self.picture(n, &mut *icon), k, self.ppp);
            if (self.shiny)(n) {
                pt.text(pos2(rect.left() + 4.0, rect.top() + 2.0), Align2::LEFT_TOP, "★", tiny.clone(), col::GOLD);
            }
            let c = match k {
                Known::Caught => col::LIGHT,
                Known::Seen => col::GREY,
                Known::Unknown => col::TIME,
            };
            pt.text(pos2(rect.center().x, rect.bottom() - 3.0), Align2::CENTER_BOTTOM, format!("{num:03}"), tiny.clone(), c);
            if k == Known::Caught {
                ball(pt, pos2(rect.right() - 7.5, rect.top() + 7.5), 4.5);
            }
            if on || (test_hover && test_at.is_none() && k == Known::Caught) {
                *hover = Some((num, n, k));
                *test_at = (!on).then(|| rect.center());
            }
        }
    }
}

/// The grid's measures: its columns, a tile's width and height, the gap between tiles, a tile's icon height.
struct Tiles {
    cols: usize,
    tile_w: f32,
    tile_h: f32,
    gap: f32,
    icon_h: f32,
}

/// A species' party icon in `slot`, at a whole number of screen pixels per picture pixel when it fits: as it is when
/// caught, dimmed when only seen, a dark shadow when never seen; a "?" while the picture is not there.
fn species_icon(p: &egui::Painter, slot: Rect, tex: Option<(TextureId, [usize; 2])>, k: Known, ppp: f32) {
    let Some((tex, [w, h])) = tex else {
        let c = if k == Known::Unknown { col::TIME } else { col::GREY };
        p.text(slot.center(), Align2::CENTER_CENTER, "?", mono(SIDE + 2.0), c);
        return;
    };
    let fit = (slot.width() * ppp / w as f32).min(slot.height() * ppp / h as f32);
    let scale = if fit >= 1.0 { fit.floor() } else { fit };
    let size = vec2(w as f32, h as f32) * scale / ppp;
    let min = ((slot.center() - size / 2.0).to_vec2() * ppp).round() / ppp;
    let tint = match k {
        Known::Caught => Color32::WHITE,
        Known::Seen => SEEN_TINT,
        Known::Unknown => SHADOW,
    };
    p.image(tex, Rect::from_min_size(min.to_pos2(), size), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), tint);
}

/// A small Poké Ball (caught): red over white, its black band and button.
fn ball(p: &egui::Painter, c: egui::Pos2, r: f32) {
    let ink = Stroke::new(1.0, hex(0x101010));
    p.circle_filled(c, r, hex(0xf2f2f2));
    let top: Vec<egui::Pos2> = (0..=12).map(|i| std::f32::consts::PI * i as f32 / 12.0).map(|a| c + vec2(a.cos() * r, -a.sin() * r)).collect();
    p.add(Shape::convex_polygon(top, hex(0xe0403a), Stroke::NONE));
    p.line_segment([c - vec2(r, 0.0), c + vec2(r, 0.0)], Stroke::new((r * 0.25).max(1.0), hex(0x101010)));
    p.circle_stroke(c, r, ink);
    p.circle_filled(c, r * 0.36, hex(0xf2f2f2));
    p.circle_stroke(c, r * 0.36, ink);
}

/// The bubble at the mouse `at` (under it to the right; on the other side when it would leave the window): the
/// number, the name, caught / seen.
#[allow(clippy::too_many_arguments)]
fn bubble(ctx: &egui::Context, at: egui::Pos2, num: &str, name: &str, state: Option<&str>, k: Known, page: Option<(&Value, &[String], bool)>, lang: &str) {
    let bold = FontId::new(SIDE, FontFamily::Name("bold".into()));
    let lines = page.map(|(e, shown, more)| page_lines(ctx, e, shown, more, lang, PAGE_W)).unwrap_or_default();
    let (num_g, name_g, state_g) = ctx.fonts(|f| {
        (
            f.layout_no_wrap(num.to_string(), mono(SIDE - 2.0), col::GREY),
            f.layout_no_wrap(name.to_string(), bold, if k == Known::Unknown { col::DIM } else { col::GOLD }),
            state.map(|s| f.layout_no_wrap(s.to_string(), mono(SIDE - 2.0), if k == Known::Caught { col::CLAUDE } else { col::GREY })),
        )
    });
    let line_h = name_g.size().y.max(num_g.size().y);
    let head_w = num_g.size().x + 10.0 + name_g.size().x + state_g.as_ref().map_or(0.0, |s| 12.0 + s.size().x);
    let w = lines.iter().map(PageLine::width).fold(head_w, f32::max);
    let body: f32 = lines.iter().map(|l| l.height() + 5.0).sum();
    let size = vec2(w, line_h + body) + vec2(20.0, 12.0);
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
    let pt = ctx.layer_painter(egui::LayerId::new(egui::Order::Tooltip, egui::Id::new("dex-bubble")));
    pt.rect_filled(r.translate(vec2(0.0, 3.0)).expand(2.0), 10.0, Color32::from_black_alpha(110));
    pt.rect_filled(r, 8.0, hex(0x0f1216));
    pt.rect_stroke(r, 8.0, Stroke::new(1.5, if k == Known::Caught { col::CLAUDE } else { LINE }), StrokeKind::Inside);
    let y = r.top() + 6.0 + line_h / 2.0;
    let mut x = r.left() + 10.0;
    for g in [Some(num_g), Some(name_g), state_g].into_iter().flatten() {
        let gw = g.size().x;
        pt.galley(pos2(x, y - g.size().y / 2.0), g, Color32::WHITE);
        x += gw + 11.0;
    }
    let mut y = r.top() + 6.0 + line_h + 5.0;
    for l in lines {
        let h = l.height();
        l.paint(&pt, pos2(r.left() + 10.0, y));
        y += h + 5.0;
    }
}

/// The card of the species clicked (`n`, written `num`, known `k`), over the list: its party pictures, normal and
/// shiny, its number, name, what the game knows and whether the player has it shiny, its page as the bubble's, its
/// forms (`fd`: the peek's `forms` of this species). `width`: the list's. True when its × is clicked.
fn card(ui: &mut egui::Ui, book: &Book, (num, n, k): (u16, u16, Known), (shiny, fd): (bool, &Value), (lang, width, ppp): (&str, f32, f32), icon: IconOf) -> bool {
    let word = |fr: &'static str, en: &'static str, jp: &'static str| match lang {
        "en" => en,
        "jp" => jp,
        _ => fr,
    };
    let small = mono(SIDE - 2.0);
    let bold = FontId::new(SIDE, FontFamily::Name("bold".into()));
    let edge = if k == Known::Caught { col::CLAUDE } else { LINE };
    let shown = egui::Frame::new().fill(hex(0x0f1216)).stroke(Stroke::new(1.5, edge)).corner_radius(8).inner_margin(egui::Margin::same(8)).show(ui, |ui| {
        ui.set_width(width - 16.0);
        ui.horizontal_top(|ui| {
            // the two pictures, each with its word under it (a species never seen: its shadow only; Gen 1: no shiny one)
            let normal = icon(&book.icon_path(n));
            let shiny_pic = (k != Known::Unknown).then(|| icon(&book.shiny_path(n))).flatten();
            let pics = [(normal, word("Normal", "Normal", "ふつう")), (shiny_pic, "★ Shiny")];
            for (tex, label) in pics.iter().filter(|(t, _)| t.is_some() || k == Known::Unknown).take(if k == Known::Unknown { 1 } else { 2 }) {
                ui.vertical(|ui| {
                    let (slot, _) = ui.allocate_exact_size(vec2(72.0, 60.0), Sense::hover());
                    ui.painter().rect_filled(slot, 6.0, TILE);
                    species_icon(ui.painter(), slot.shrink(4.0), *tex, k, ppp);
                    if k != Known::Unknown {
                        ui.add_sized(vec2(72.0, 14.0), egui::Label::new(RichText::new(*label).font(mono(SIDE - 3.0)).color(col::GREY)));
                    }
                });
            }
            ui.add_space(4.0);
            ui.vertical(|ui| {
                ui.set_width(ui.available_width() - 28.0);
                ui.horizontal_wrapped(|ui| {
                    ui.label(RichText::new(format!("{} {num:03}", word("N°", "No.", "No."))).font(small.clone()).color(col::GREY));
                    let name = if k == Known::Unknown { word("pas encore vu", "not seen yet", "まだ みていない") } else { book.name(n, lang) };
                    ui.label(RichText::new(name).font(bold.clone()).color(if k == Known::Unknown { col::DIM } else { col::GOLD }));
                    let state = match k {
                        Known::Caught => Some((word("capturé", "caught", "つかまえた"), col::CLAUDE)),
                        Known::Seen => Some((word("vu", "seen", "みた"), col::GREY)),
                        Known::Unknown => None,
                    };
                    if let Some((s, c)) = state {
                        ui.label(RichText::new(s).font(small.clone()).color(c));
                    }
                    if shiny {
                        let t = word("★ possédé en shiny", "★ owned shiny", "★ いろちがい");
                        ui.label(RichText::new(t).font(small.clone()).color(col::GOLD)).on_hover_text(word(
                            "un shiny de cette espèce est dans l'équipe ou une boîte du PC",
                            "a shiny one of this species is in the team or a PC box",
                            "てもちか ボックスに いろちがいが いる",
                        ));
                    }
                });
                if k != Known::Unknown {
                    let shown: &[String] = if k == Known::Caught { &book.show_caught } else { &book.show_seen };
                    let more = k == Known::Seen && book.show_caught.iter().any(|f| !book.show_seen.contains(f));
                    if let Some(e) = book.entries.get(n as usize).filter(|e| e.is_object()) {
                        for l in page_lines(ui.ctx(), e, shown, more, lang, ui.available_width()) {
                            let (r, _) = ui.allocate_exact_size(vec2(l.width(), l.height()), Sense::hover());
                            l.paint(ui.painter(), r.min);
                        }
                    } else if let Some(t) = book.types.get(n as usize).filter(|t| !t.is_empty() && k == Known::Caught) {
                        // (no page read: the types alone, as the filter knows them)
                        let pills = ui.fonts(|f| {
                            t.iter()
                                .map(|t| (crate::cards::type_colour(t), f.layout_no_wrap(crate::cards::type_name(t, lang, false), FontId::new(SIDE - 3.0, FontFamily::Name("bold".into())), Color32::BLACK)))
                                .collect::<Vec<_>>()
                        });
                        let l = PageLine::Types(pills);
                        let (r, _) = ui.allocate_exact_size(vec2(l.width(), l.height()), Sense::hover());
                        l.paint(ui.painter(), r.min);
                    }
                }
            });
        });
        if k != Known::Unknown {
            forms_part(ui, book, n, fd, (lang, ppp), icon);
        }
    });
    // its × in the top right corner, over the frame (laid out in it, it widened the card)
    let at = Rect::from_center_size(pos2(shown.response.rect.right() - 14.0, shown.response.rect.top() + 14.0), vec2(20.0, 20.0));
    let resp = ui.interact(at, ui.id().with("dex-card-close"), Sense::click());
    if resp.hovered() {
        ui.painter().rect_filled(at, 3.0, hex(0x2a2f38));
    }
    ui.painter().text(at.center(), Align2::CENTER_CENTER, "×", mono(SIDE), if resp.hovered() { col::LIGHT } else { col::GREY });
    resp.on_hover_text(word("fermer", "close", "とじる")).clicked()
}

/// The species' forms in its card, when it has some in this game: a small tile per form, its picture bright when
/// caught (the game's own record: Gen 2 and HG/SS Unown) or in the team or a PC box, dimmed when only seen, a shadow
/// when neither; a ball when the player has it, a star when the player has it shiny (gold) or the game saw it shiny
/// (grey, Gen 5). `fd`: the peek's `forms` of the species.
fn forms_part(ui: &mut egui::Ui, book: &Book, n: u16, fd: &Value, (lang, ppp): (&str, f32), icon: IconOf) {
    let Some(names) = book.forms.get(&n).filter(|f| f.len() > 1) else { return };
    let word = |fr: &'static str, en: &'static str, jp: &'static str| match lang {
        "en" => en,
        "jp" => jp,
        _ => fr,
    };
    let set = |key: &str| -> Vec<u16> { fd[key].as_array().map(|a| a.iter().filter_map(|v| v.as_u64().map(|v| v as u16)).collect()).unwrap_or_default() };
    let (seen, caught, shiny, have, have_shiny) = (set("seen"), set("caught"), set("shiny"), set("have"), set("have_shiny"));
    let state = |f: u16| {
        if caught.contains(&f) || have.contains(&f) || have_shiny.contains(&f) {
            Known::Caught
        } else if seen.contains(&f) || shiny.contains(&f) {
            Known::Seen
        } else {
            Known::Unknown
        }
    };
    let name = |f: usize| names[f].get(if lang == "fr" { 0 } else { 1 }).or(names[f].first()).map_or("?", String::as_str);
    let count = (0..names.len() as u16).filter(|&f| state(f) != Known::Unknown).count();
    let tiny = mono(SIDE - 3.0);
    ui.add_space(6.0);
    ui.horizontal(|ui| {
        let t = format!("{}  {count} / {}", word("Formes", "Forms", "すがた"), names.len());
        ui.label(RichText::new(t).font(FontId::new(SIDE - 1.0, FontFamily::Name("bold".into()))).color(col::LIGHT));
        let legend = word(
            "vive : capturée ou possédée · terne : vue · ● possédée · ★ shiny",
            "bright: caught or owned · dim: seen · ● owned · ★ shiny",
            "あかるい：つかまえた・もっている　くらい：みた",
        );
        ui.label(RichText::new(legend).font(tiny.clone()).color(col::DIM));
    });
    ui.horizontal_wrapped(|ui| {
        ui.spacing_mut().item_spacing = vec2(4.0, 4.0);
        for f in 0..names.len() {
            let (label, k) = (name(f), state(f as u16));
            let f16 = f as u16;
            let text_w = ui.fonts(|fo| fo.layout_no_wrap(label.to_string(), tiny.clone(), Color32::WHITE).size().x);
            let (rect, resp) = ui.allocate_exact_size(vec2((text_w + 10.0).max(44.0), 52.0), Sense::hover());
            let pt = ui.painter();
            pt.rect(rect, 5.0, if k == Known::Unknown { TILE_DARK } else { TILE }, Stroke::new(1.0, if resp.hovered() { col::GREY } else { LINE }), StrokeKind::Inside);
            // (form 0's picture is the species' own, when the forms' one is not there; a form the ROM has no picture
            // of (Arceus' types, Spiky-eared Pichu): its name alone, in the middle)
            let tex = icon(&book.form_path(n, f16)).or_else(|| (f == 0).then(|| icon(&book.icon_path(n))).flatten());
            let c = match k {
                Known::Caught => col::LIGHT,
                Known::Seen => col::GREY,
                Known::Unknown => col::TIME,
            };
            if tex.is_some() {
                species_icon(pt, Rect::from_min_size(rect.min + vec2(2.0, 3.0), vec2(rect.width() - 4.0, 32.0)), tex, k, ppp);
                pt.text(pos2(rect.center().x, rect.bottom() - 3.0), Align2::CENTER_BOTTOM, label, tiny.clone(), c);
            } else {
                pt.text(rect.center(), Align2::CENTER_CENTER, label, tiny.clone(), c);
            }
            if have.contains(&f16) || have_shiny.contains(&f16) {
                ball(pt, pos2(rect.right() - 6.5, rect.top() + 6.5), 3.5);
            }
            let star = if have_shiny.contains(&f16) { Some(col::GOLD) } else { shiny.contains(&f16).then_some(col::GREY) };
            if let Some(c) = star {
                pt.text(pos2(rect.left() + 3.0, rect.top() + 1.0), Align2::LEFT_TOP, "★", tiny.clone(), c);
            }
            let mut what = Vec::new();
            if seen.contains(&f16) {
                what.push(word("vue", "seen", "みた"));
            }
            if shiny.contains(&f16) {
                what.push(word("vue en shiny", "seen shiny", "いろちがいを みた"));
            }
            if caught.contains(&f16) {
                what.push(word("capturée", "caught", "つかまえた"));
            }
            if have.contains(&f16) {
                what.push(word("dans l'équipe ou le PC", "in the team or the PC", "てもち・ボックス"));
            }
            if have_shiny.contains(&f16) {
                what.push(word("shiny dans l'équipe ou le PC", "shiny in the team or the PC", "いろちがいを もっている"));
            }
            if what.is_empty() {
                what.push(word("pas encore vue", "not seen yet", "まだ みていない"));
            }
            resp.on_hover_text(format!("{} {label} : {}", book.name(n, lang), what.join(", ")));
        }
    });
}

/// The widest a bubble's text gets (the description wraps there).
const PAGE_W: f32 = 340.0;

/// One line of the bubble's page: text, or type pills.
enum PageLine {
    Text(std::sync::Arc<egui::Galley>),
    Types(Vec<(Color32, std::sync::Arc<egui::Galley>)>),
}

impl PageLine {
    fn width(&self) -> f32 {
        match self {
            PageLine::Text(g) => g.size().x,
            PageLine::Types(t) => t.iter().map(|(_, g)| g.size().x + 17.0).sum(),
        }
    }

    fn height(&self) -> f32 {
        match self {
            PageLine::Text(g) => g.size().y,
            PageLine::Types(t) => t.first().map_or(0.0, |(_, g)| g.size().y + 4.0),
        }
    }

    fn paint(self, p: &egui::Painter, at: egui::Pos2) {
        match self {
            PageLine::Text(g) => p.galley(at, g, Color32::WHITE),
            PageLine::Types(t) => {
                let mut x = at.x;
                for (fill, g) in t {
                    let r = Rect::from_min_size(pos2(x, at.y), g.size() + vec2(12.0, 4.0));
                    p.rect_filled(r, r.height() / 2.0, fill);
                    let gw = g.size().x;
                    p.galley(pos2(x + 6.0, at.y + 2.0), g, Color32::BLACK);
                    x += gw + 17.0;
                }
            }
        }
    }
}

/// The game's own Pokédex page in the bubble, only the fields `shown` (what the game shows of this species now):
/// the category, the types, height and weight, the description; `more`: a line saying the rest comes once caught.
fn page_lines(ctx: &egui::Context, e: &Value, shown: &[String], more: bool, lang: &str, wrap: f32) -> Vec<PageLine> {
    let has = |f: &str| shown.iter().any(|s| s == f);
    // a text in the panel's language, else the ROM's own (the other-language ROM not there)
    let local = |v: &Value| -> Option<String> {
        let code = match lang {
            "en" => "E",
            "jp" => "J",
            _ => "F",
        };
        let o = v.as_object()?;
        let t = o.get(code).or_else(|| o.get("E")).or_else(|| o.values().next())?.as_str()?;
        (!t.is_empty()).then(|| t.to_string())
    };
    let bold = |size: f32| FontId::new(size, FontFamily::Name("bold".into()));
    let small = mono(SIDE - 2.0);
    let mut out = Vec::new();
    ctx.fonts(|f| {
        if let Some(c) = has("category").then(|| local(&e["category"])).flatten() {
            let c = title(&c);
            let t = match lang {
                "en" => format!("{c} Pokémon"),
                "jp" => format!("{c}ポケモン"),
                _ => format!("Pokémon {c}"),
            };
            out.push(PageLine::Text(f.layout_no_wrap(t, bold(SIDE - 1.0), col::LIGHT)));
        }
        if has("types") {
            let pills: Vec<_> = e["types"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .map(|t| (crate::cards::type_colour(t), f.layout_no_wrap(crate::cards::type_name(t, lang, false), bold(SIDE - 3.0), Color32::BLACK)))
                .collect();
            if !pills.is_empty() {
                out.push(PageLine::Types(pills));
            }
        }
        let sizes: Vec<String> = [has("height").then(|| height(e, lang)).flatten(), has("weight").then(|| weight(e, lang)).flatten()]
            .into_iter()
            .flatten()
            .collect();
        if !sizes.is_empty() {
            out.push(PageLine::Text(f.layout_no_wrap(sizes.join("   "), small.clone(), col::GREY)));
        }
        if let Some(t) = has("text").then(|| local(&e["text"])).flatten() {
            out.push(PageLine::Text(f.layout(t, small.clone(), col::TEXT, wrap)));
        }
        if more {
            let t = match lang {
                "en" => "the rest of its page shows once caught, as in the game",
                "jp" => "つかまえると ずかんの のこりが みられます",
                _ => "le reste de sa fiche s'affiche une fois capturé, comme dans le jeu",
            };
            out.push(PageLine::Text(f.layout(t.to_string(), mono(SIDE - 3.0), col::DIM, wrap)));
        }
    });
    out
}

/// "GRAINE" -> "Graine" (the Game Boy and GBA ROMs write it in capitals); a word in mixed case is left as it is.
fn title(s: &str) -> String {
    if s.chars().any(char::is_lowercase) {
        return s.to_string();
    }
    s.split(' ')
        .map(|w| {
            let mut c = w.chars();
            c.next().map(|f| f.to_uppercase().collect::<String>() + &c.as_str().to_lowercase()).unwrap_or_default()
        })
        .collect::<Vec<_>>()
        .join(" ")
}

/// The height as the panel's language writes it: metres in French ("0,7 m"), feet and inches in English (2'04"). The
/// numbers come ready from dex.json (src/units.py: decimetres, and inches as the English game shows them): nothing is
/// converted here.
fn height(e: &Value, lang: &str) -> Option<String> {
    let dm = e["height"].as_i64()?;
    Some(match lang {
        "en" => {
            let inches = e["imperial"][0].as_i64()?;
            format!("Height {}'{:02}\"", inches / 12, inches % 12)
        }
        "jp" => format!("たかさ {}.{}m", dm / 10, dm % 10),
        _ => format!("Taille {},{} m", dm / 10, dm % 10),
    })
}

/// The weight: kilograms in French, pounds in English (hectograms and tenths of a pound from dex.json).
fn weight(e: &Value, lang: &str) -> Option<String> {
    let hg = e["weight"].as_i64()?;
    Some(match lang {
        "en" => {
            let lb10 = e["imperial"][1].as_i64()?;
            format!("Weight {}.{} lbs", lb10 / 10, lb10 % 10)
        }
        "jp" => format!("おもさ {}.{}kg", hg / 10, hg % 10),
        _ => format!("Poids {},{} kg", hg / 10, hg % 10),
    })
}

/// Small toggles in a right-to-left layout (first item rightmost), as the panel's others (ui.rs `toggles`); in a
/// left-to-right one, first item leftmost. Returns the clicked, unselected item.
fn toggles(ui: &mut egui::Ui, items: &[(&str, bool, &str)]) -> Option<usize> {
    let mut picked = None;
    ui.spacing_mut().item_spacing.x = 2.0;
    for (i, (label, on, tip)) in items.iter().enumerate() {
        if chip(ui, label, *on, tip) && !*on {
            picked = Some(i);
        }
    }
    ui.spacing_mut().item_spacing.x = 8.0;
    picked
}

/// One small toggle (`on`: filled); true when clicked.
fn chip(ui: &mut egui::Ui, label: &str, on: bool, tip: &str) -> bool {
    let caps = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), mono(12.0), Color32::WHITE)).mesh_bounds;
    let h = (caps.height() + 10.0).round();
    let colour = if on { Color32::BLACK } else { col::GREY };
    let galley = ui.painter().layout_no_wrap(label.to_string(), mono(12.0), colour);
    let (rect, resp) = ui.allocate_exact_size(vec2(galley.size().x + 12.0, h), Sense::click());
    if on {
        ui.painter().rect_filled(rect, 3.0, col::CLAUDE);
    } else if resp.hovered() {
        ui.painter().rect_filled(rect, 3.0, hex(0x2a2f38));
    }
    let ink = if galley.mesh_bounds.is_positive() { galley.mesh_bounds } else { caps };
    let at = pos2(rect.center().x - galley.size().x / 2.0, (rect.center().y - ink.center().y).round());
    ui.painter().galley(at, galley, colour);
    resp.on_hover_text(tip).clicked()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn search_and_generations() {
        assert_eq!(fold("Évoli Mâchouille"), "evoli machouille");
        assert_eq!((gen_of(1), gen_of(151), gen_of(152), gen_of(386), gen_of(387), gen_of(649)), (1, 1, 2, 3, 4, 5));
    }
}
