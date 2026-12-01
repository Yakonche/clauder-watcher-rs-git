//! The Partie panel's "Pokédex" tab: the Pokémon seen and caught in the game being played, in the order and with
//! the numbers of the list the game's own Pokédex shows now (regional, or national once the game has it).
//!
//! The engine's `pokedex` (src/pokedex.py) is small and comes with every state: the caught / seen flags as hex (bit
//! national number - 1), the list shown, its counts, and `file`: the game's lists and names, written once by the
//! engine (data/icons/<game>/dex/dex.json), read here once. A grid of party icons (or a list, the switch of the first
//! line): caught ones with a small Poké Ball, seen ones dimmed, the others a dark shadow with no name; the name in the
//! panel's language under the mouse. Only the rows on screen are drawn (`show_rows`); nothing moves by itself.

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
}

impl Book {
    fn read(file: &str) -> Option<Book> {
        let v: Value = serde_json::from_str(&std::fs::read_to_string(file).ok()?).ok()?;
        let names = v["names"]
            .as_array()?
            .iter()
            .map(|n| n.as_array().map(|a| a.iter().map(|s| s.as_str().unwrap_or("?").to_string()).collect()).unwrap_or_default())
            .collect();
        let mut lists = HashMap::new();
        for (k, l) in v["lists"].as_object()? {
            let order = l["order"].as_array()?.iter().filter_map(|n| n.as_u64().map(|n| n as u16)).collect();
            lists.insert(k.clone(), List { order, first: l["first"].as_u64().unwrap_or(1) as u16, own: l["numbers"].as_str() == Some("own") });
        }
        let fields = |k: &str| -> Vec<String> {
            v["show"][k].as_array().map(|a| a.iter().filter_map(|s| s.as_str().map(str::to_string)).collect()).unwrap_or_default()
        };
        Some(Book {
            file: file.to_string(),
            icons: v["icons"].as_str().unwrap_or("").to_string(),
            names,
            lists,
            entries: v["entries"].as_array().cloned().unwrap_or_default(),
            show_seen: fields("seen"),
            show_caught: fields("caught"),
        })
    }

    /// The party icon's file of a species (the same path as the team cards': one texture for both).
    fn icon_path(&self, n: u16) -> String {
        std::path::Path::new(&self.icons).join(format!("{n}.png")).to_string_lossy().into_owned()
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
    }
    if st.book.as_ref().map(|b| b.file.as_str()) != Some(file) {
        let retry = st.failed.as_ref().map_or(true, |(f, at)| f != file || at.elapsed().as_secs() >= 3);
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
    let number = |place: usize, n: u16| if list.own { place as u16 + list.first } else { n };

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
    // caught and seen of the list, on a thin bar
    let width = ui.available_width() - 12.0;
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
    ui.add_space(4.0);

    // the species under the mouse: (written number, national number, what is known)
    let mut hover: Option<(u16, u16, Known)> = None;
    let mut test_at = None;
    let ppp = ui.ctx().pixels_per_point();
    let sheet = Sheet { book, order: &list.order, known: &known, number: &number, lang, width, ppp };
    if st.list {
        sheet.list_view(ui, &mut hover, icon);
    } else {
        sheet.grid_view(ui, st.test_hover, &mut hover, &mut test_at, icon);
    }
    if let (Some((num, n, k)), Some(at)) = (hover, test_at.or(ui.ctx().pointer_latest_pos())) {
        let name = if k == Known::Unknown { word("pas encore vu", "not seen yet", "まだ みていない") } else { book.name(n, lang) };
        let state = match k {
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

/// What the list's lines and the grid's tiles are drawn from: the book, the list's order, what the game knows of a
/// species and the number written for it (by its place in the list and its national number), their width.
struct Sheet<'a> {
    book: &'a Book,
    order: &'a [u16],
    known: &'a dyn Fn(u16) -> Known,
    number: &'a dyn Fn(usize, u16) -> u16,
    lang: &'a str,
    width: f32,
    ppp: f32,
}

impl Sheet<'_> {
    /// One line per species; `hover`: the species under the mouse (written number, national number, what is known).
    fn list_view(&self, ui: &mut egui::Ui, hover: &mut Option<(u16, u16, Known)>, icon: IconOf) {
        let small = mono(SIDE - 2.0);
        let row_h = (fonts::px(SIDE) + 12.0).max(28.0);
        let num_w = ui.fonts(|f| f.layout_no_wrap("000".into(), small.clone(), Color32::WHITE).size().x);
        egui::ScrollArea::vertical().id_salt("dex-list").auto_shrink([false, false]).show_rows(ui, row_h, self.order.len(), |ui, rows| {
            for i in rows {
                let n = self.order[i];
                let k = (self.known)(n);
                let (rect, resp) = ui.allocate_exact_size(vec2(self.width, row_h), Sense::hover());
                let pt = ui.painter();
                if resp.hovered() {
                    pt.rect_filled(rect, 5.0, HOVER);
                    *hover = Some(((self.number)(i, n), n, k));
                } else if i % 2 == 1 {
                    pt.rect_filled(rect, 5.0, STRIPE);
                }
                self.list_line(pt, rect, (i, n, k), row_h, num_w, &mut *icon);
            }
        });
    }

    /// A list line in `rect` (species `n` at place `i`, known `k`): its number, icon, name, and a ball when caught
    /// or "vu" when seen.
    fn list_line(&self, pt: &egui::Painter, rect: Rect, (i, n, k): (usize, u16, Known), row_h: f32, num_w: f32, icon: IconOf) {
        let (font, small) = (mono(SIDE), mono(SIDE - 2.0));
        let y = rect.center().y;
        let c = if k == Known::Unknown { col::TIME } else { col::GREY };
        pt.text(pos2(rect.left() + 8.0, y), Align2::LEFT_CENTER, format!("{:03}", (self.number)(i, n)), small.clone(), c);
        let side = row_h - 4.0;
        let slot = Rect::from_min_size(pos2(rect.left() + 16.0 + num_w, rect.top() + 2.0), vec2(side * 1.2, side));
        species_icon(pt, slot, icon(&self.book.icon_path(n)), k, self.ppp);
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
    /// under the mouse; `test_hover` (test): the first species caught instead, its tile's centre in `test_at`.
    fn grid_view(&self, ui: &mut egui::Ui, test_hover: bool, hover: &mut Option<(u16, u16, Known)>, test_at: &mut Option<egui::Pos2>, icon: IconOf) {
        let gap = 4.0;
        let cols = (((self.width + gap) / (50.0 + gap)).floor() as usize).max(1);
        let tile_w = ((self.width - gap * (cols - 1) as f32) / cols as f32).floor();
        let num_h = fonts::px(SIDE - 3.0) + 2.0;
        let icon_h = 34.0;
        let tile_h = 4.0 + icon_h + num_h + 3.0;
        let rows = self.order.len().div_ceil(cols);
        let tiles = Tiles { cols, tile_w, tile_h, gap, icon_h };
        egui::ScrollArea::vertical().id_salt("dex-grid").auto_shrink([false, false]).show_rows(ui, tile_h, rows, |ui, range| {
            for r in range {
                let (row, _) = ui.allocate_exact_size(vec2(self.width, tile_h), Sense::hover());
                self.grid_row(ui, row, r, &tiles, test_hover, hover, test_at, &mut *icon);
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
            let Some(&n) = self.order.get(i) else { break };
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
            pt.rect(rect, 6.0, fill, Stroke::new(1.0, if on { col::GREY } else { LINE }), StrokeKind::Inside);
            let slot = Rect::from_min_size(rect.min + vec2(2.0, 4.0), vec2(t.tile_w - 4.0, t.icon_h));
            species_icon(pt, slot, icon(&self.book.icon_path(n)), k, self.ppp);
            let c = match k {
                Known::Caught => col::LIGHT,
                Known::Seen => col::GREY,
                Known::Unknown => col::TIME,
            };
            pt.text(pos2(rect.center().x, rect.bottom() - 3.0), Align2::CENTER_BOTTOM, format!("{:03}", (self.number)(i, n)), tiny.clone(), c);
            if k == Known::Caught {
                ball(pt, pos2(rect.right() - 7.5, rect.top() + 7.5), 4.5);
            }
            if on || (test_hover && test_at.is_none() && k == Known::Caught) {
                *hover = Some(((self.number)(i, n), n, k));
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
    let lines = page.map(|(e, shown, more)| page_lines(ctx, e, shown, more, lang)).unwrap_or_default();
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
fn page_lines(ctx: &egui::Context, e: &Value, shown: &[String], more: bool, lang: &str) -> Vec<PageLine> {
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
            out.push(PageLine::Text(f.layout(t, small.clone(), col::TEXT, PAGE_W)));
        }
        if more {
            let t = match lang {
                "en" => "the rest of its page shows once caught, as in the game",
                "jp" => "つかまえると ずかんの のこりが みられます",
                _ => "le reste de sa fiche s'affiche une fois capturé, comme dans le jeu",
            };
            out.push(PageLine::Text(f.layout(t.to_string(), mono(SIDE - 3.0), col::DIM, PAGE_W)));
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

/// The height as the panel's language writes it: metres in French ("0,7 m"), the English ROM's own feet and inches
/// in English (2'04"; worked out from the metres when that ROM is metric).
fn height(e: &Value, lang: &str) -> Option<String> {
    let dm = e["height"].as_f64()?;
    Some(match lang {
        "en" => {
            let inches = e["imperial"][0].as_f64().unwrap_or((dm * 3.937_008).round());
            format!("Height {}'{:02}\"", (inches / 12.0).floor() as i64, (inches % 12.0) as i64)
        }
        "jp" => format!("たかさ {:.1}m", dm / 10.0),
        _ => format!("Taille {} m", format!("{:.1}", dm / 10.0).replace('.', ",")),
    })
}

/// The weight: kilograms in French, the English ROM's own pounds in English.
fn weight(e: &Value, lang: &str) -> Option<String> {
    let hg = e["weight"].as_f64()?;
    Some(match lang {
        "en" => {
            let lb10 = e["imperial"][1].as_f64().unwrap_or((hg * 2.204_623).round());
            format!("Weight {:.1} lbs", lb10 / 10.0)
        }
        "jp" => format!("おもさ {:.1}kg", hg / 10.0),
        _ => format!("Poids {} kg", format!("{:.1}", hg / 10.0).replace('.', ",")),
    })
}

/// Small toggles in a right-to-left layout (first item rightmost), as the panel's others (ui.rs `toggles`).
/// Returns the clicked, unselected item.
fn toggles(ui: &mut egui::Ui, items: &[(&str, bool, &str)]) -> Option<usize> {
    let mut picked = None;
    ui.spacing_mut().item_spacing.x = 2.0;
    let caps = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), mono(12.0), Color32::WHITE)).mesh_bounds;
    let h = (caps.height() + 10.0).round();
    for (i, (label, on, tip)) in items.iter().enumerate() {
        let colour = if *on { Color32::BLACK } else { col::GREY };
        let galley = ui.painter().layout_no_wrap(label.to_string(), mono(12.0), colour);
        let (rect, resp) = ui.allocate_exact_size(vec2(galley.size().x + 12.0, h), Sense::click());
        if *on {
            ui.painter().rect_filled(rect, 3.0, col::CLAUDE);
        } else if resp.hovered() {
            ui.painter().rect_filled(rect, 3.0, hex(0x2a2f38));
        }
        let ink = if galley.mesh_bounds.is_positive() { galley.mesh_bounds } else { caps };
        let at = pos2(rect.center().x - galley.size().x / 2.0, (rect.center().y - ink.center().y).round());
        ui.painter().galley(at, galley, colour);
        if resp.on_hover_text(*tip).clicked() && !*on {
            picked = Some(i);
        }
    }
    ui.spacing_mut().item_spacing.x = 8.0;
    picked
}
