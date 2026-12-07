//! The Partie panel's "Boîte" tab: the Pokémon stored in the PC's boxes of the game being played, one box at a
//! time: in places (a grid, as Gen 3 to 5's storage screen has it: 6 columns, 5 for the 20 places of a Gen 1 / 2 box) or
//! in a list (as Gen 1 / 2's PC shows it: number, icon, name, nickname, item, level); "cases" / "liste" switch them.
//!
//! The engine's `boxes` (src/boxes.py) is small and comes with every state: the file holding the boxes
//! (runtime/boxes-<game>.json), its `stamp` (it changes with the content), the game's current box, the count. The
//! file is read again only when the stamp changes. The tab starts on the game's current box and follows it when the
//! game changes box; ◀ ▶ and the box picker show the others. Each Pokémon: its party icon, its level, a star when
//! shiny, an egg drawn for an egg; its name (panel's language), nickname, level, gender and item in a bubble under
//! the mouse. Nothing moves by itself (no repaint asked).
//!
//! A right click picks a Pokémon (several, from any box: a gold frame and tick): under the box, an order for the
//! agent about them (box_orders.rs); `view` returns it.

use crate::box_orders::{Orders, When};
use crate::fonts::{self, mono};
use crate::model::{col, hex};
use crate::ui::IconOf;
use eframe::egui::{self, pos2, vec2, Align, Align2, Color32, FontFamily, FontId, Rect, RichText, Sense, Shape, Stroke, StrokeKind, TextureId};
use serde_json::Value;
use std::time::Instant;

/// The panel's text size (ui.rs SIDE_SIZE).
const SIDE: f32 = 14.0;
const TILE: Color32 = hex(0x131820);
const TILE_EMPTY: Color32 = hex(0x0f1216);
const HOVER: Color32 = hex(0x1d2733);
const LINE: Color32 = hex(0x2a3340);
/// every other line of the list
const STRIPE: Color32 = hex(0x13161b);

/// The tab's own state, kept between frames: the boxes read from the engine's file, the box shown.
#[derive(Default)]
pub struct BoxState {
    /// the file read and its stamp
    file: String,
    stamp: u64,
    data: Option<Value>,
    /// a file that could not be read, and when (tried again a few seconds later)
    failed: Option<Instant>,
    /// the box picked in the panel (None: the game's current box)
    pick: Option<usize>,
    /// the game's current box last seen (a change: the tab follows the game again)
    current: Option<usize>,
    started: bool,
    /// test (OPEN=boxes-hover): the bubble of the first Pokémon, as if the mouse were on it
    test_hover: bool,
    /// test (OPEN=boxes-narrow): drawn in the narrowest panel (360 points), whatever the window's size
    test_narrow: bool,
    /// the list picked instead of the places (OPEN=boxes-list)
    list: bool,
    /// the Pokémon picked with a right click and the order about them
    orders: Orders,
}

fn word<'a>(lang: &str, fr: &'a str, en: &'a str) -> &'a str {
    if lang == "en" {
        en
    } else {
        fr
    }
}

fn bold(size: f32) -> FontId {
    FontId::new(fonts::px(size), FontFamily::Name("bold".into()))
}

/// A Pokémon's species name in the panel's language.
pub(crate) fn name<'a>(m: &'a Value, lang: &str) -> &'a str {
    let key = match lang {
        "en" => "name_en",
        "jp" => "name_jp",
        _ => "name_fr",
    };
    m[key].as_str().or(m["name_fr"].as_str()).or(m["species"].as_str()).unwrap_or("?")
}

/// The level as the panel writes it ("" for an egg).
pub(crate) fn level(m: &Value, lang: &str) -> String {
    if m["egg"].as_bool() == Some(true) {
        String::new()
    } else {
        format!("{}{}", word(lang, "N.", "Lv"), m["level"].as_u64().unwrap_or(0))
    }
}

/// Draws the tab; returns the order written about the Pokémon picked, and when it goes.
pub fn view(ui: &mut egui::Ui, g: &Value, lang: &str, st: &mut BoxState, icon: IconOf) -> Option<(String, When)> {
    if st.test_narrow {
        // (test: the narrowest panel, 360 points with its margins, in a window of any size)
        let r = Rect::from_min_size(ui.cursor().min, vec2(360.0 - 14.0, ui.available_height()));
        let mut child = ui.new_child(egui::UiBuilder::new().max_rect(r).layout(egui::Layout::top_down(Align::Min)));
        return tab(&mut child, g, lang, st, icon);
    }
    tab(ui, g, lang, st, icon)
}

fn tab(ui: &mut egui::Ui, g: &Value, lang: &str, st: &mut BoxState, icon: IconOf) -> Option<(String, When)> {
    let font = mono(SIDE);
    let small = mono(SIDE - 2.0);
    let b = &g["boxes"];
    if b["none"].as_bool() == Some(true) {
        let t = word(lang, "Pas de boîtes de PC dans ce jeu (Donjon Mystère).", "No PC boxes in this game (Mystery Dungeon).");
        ui.label(RichText::new(t).font(font).color(col::DIM));
        return None;
    }
    let file = b["file"].as_str().unwrap_or("");
    if file.is_empty() {
        let t = word(lang, "boîtes du PC illisibles pour l'instant (écran titre, ou pas encore lues)", "PC boxes not readable yet (title screen, or not read yet)");
        ui.label(RichText::new(t).font(font).color(col::DIM));
        return None;
    }
    let stamp = b["stamp"].as_u64().unwrap_or(0);
    if st.file != file || st.stamp != stamp || st.data.is_none() {
        if st.failed.map_or(true, |at| at.elapsed().as_secs() >= 3) {
            let read = std::fs::read_to_string(file).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()).filter(|v| v["boxes"].is_array());
            st.failed = read.is_none().then(Instant::now);
            if read.is_some() {
                st.data = read;
                st.file = file.to_string();
                st.stamp = stamp;
            }
        }
    }
    let Some(data) = st.data.as_ref() else {
        ui.label(RichText::new(word(lang, "boîtes du PC : fichier illisible", "PC boxes: file not readable")).font(font).color(col::DIM));
        return None;
    };
    let boxes = data["boxes"].as_array().map(Vec::as_slice).unwrap_or(&[]);
    if boxes.is_empty() {
        return None;
    }
    let n = boxes.len();
    let current = (b["current"].as_u64().or(data["current"].as_u64()).unwrap_or(0) as usize).min(n - 1);
    if !st.started {
        st.started = true;
        // (tests: OPEN=boxes-<k> starts on box k, boxes-hover shows the first Pokémon's bubble, boxes-narrow)
        let open = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
        st.pick = open.strip_prefix("boxes-").and_then(|k| k.parse::<usize>().ok()).filter(|k| (1..=n).contains(k)).map(|k| k - 1);
        st.test_hover = open == "boxes-hover";
        st.test_narrow = open == "boxes-narrow";
        st.list = open == "boxes-list";
        st.current = Some(current);
        if open.starts_with("boxes-pick") {
            st.orders.test_picks(current, &boxes[current], &open);
        }
    }

    // the game changed box (the agent at the PC): the tab follows it
    if st.current != Some(current) {
        st.pick = None;
        st.current = Some(current);
    }
    let shown = st.pick.unwrap_or(current).min(n - 1);
    let capacity = data["capacity"].as_u64().unwrap_or(30) as usize;
    // (the places' columns: the engine's; a file of an older engine says 1 for Gen 1 / 2's list)
    let grid = match data["grid"].as_u64().unwrap_or(6) as usize {
        g if g > 1 => g,
        _ if capacity % 6 == 0 => 6,
        _ => 5,
    };
    let mons = boxes[shown]["mons"].as_array().map(Vec::as_slice).unwrap_or(&[]);
    let count = |k: usize| boxes[k]["mons"].as_array().map_or(0, |a| a.iter().filter(|m| !m.is_null()).count());

    // first line: ◀ the box's name ▶, its count, the box picker, the way back to the game's box
    let mut go: Option<usize> = None;
    ui.horizontal(|ui| {
        ui.spacing_mut().item_spacing.x = 4.0;
        if arrow(ui, true, word(lang, "boîte précédente", "previous box")) {
            go = Some((shown + n - 1) % n);
        }
        let title = boxes[shown]["name"].as_str().unwrap_or("?");
        ui.label(RichText::new(title).font(bold(SIDE + 1.0)).color(col::GOLD));
        if arrow(ui, false, word(lang, "boîte suivante", "next box")) {
            go = Some((shown + 1) % n);
        }
        ui.add_space(6.0);
        ui.label(RichText::new(format!("{}/{capacity}", count(shown))).font(font.clone()).color(col::LIGHT));
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
            ui.add_space(10.0);
            let label = format!("{} {}/{n}", word(lang, "boîte", "box"), shown + 1);
            if let Some(k) = box_pick(ui, label, boxes, (shown, current), lang, &count) {
                go = Some(k);
            }
            if shown != current && back_button(ui, lang) {
                go = Some(current);
            }
        });
    });
    if let Some(k) = go {
        st.pick = (k != current).then_some(k);
    }
    let total: usize = (0..n).map(count).sum();
    let here = if shown == current { word(lang, " · la boîte du jeu", " · the game's box") } else { "" };
    let line = match lang {
        "en" => format!("{total} Pokémon in {n} boxes{here}"),
        _ => format!("{total} Pokémon en {n} boîtes{here}"),
    };
    ui.horizontal(|ui| {
        ui.label(RichText::new(line).font(small.clone()).color(col::DIM));
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
            ui.add_space(10.0);
            view_pick(ui, &mut st.list, lang);
        });
    });
    ui.add_space(4.0);

    // the box above, the order panel below it (its height: last frame's)
    st.orders.keep_valid(boxes);
    let full = ui.available_rect_before_wrap();
    let panel_h = st.orders.height.max(fonts::px(SIDE) + 8.0).min(full.height() * 0.6);
    let split = full.bottom() - panel_h;
    let top_down = |r: Rect| egui::UiBuilder::new().max_rect(r).layout(egui::Layout::top_down(Align::Min));
    let mut box_ui = ui.new_child(top_down(Rect::from_min_max(full.min, pos2(full.right(), split))));
    let width = box_ui.available_width() - 12.0;
    let ppp = ui.ctx().pixels_per_point();
    let picked: Vec<usize> = (0..capacity).filter(|&k| st.orders.is_picked(shown, k)).collect();
    let mut ptr = Pointer::default();
    let places = Places { mons, capacity, lang, width, ppp, test_hover: st.test_hover, picked };
    if st.list {
        places.list_view(&mut box_ui, &mut ptr, icon);
    } else {
        places.grid_view(&mut box_ui, grid, &mut ptr, icon);
    }
    if let Some(k) = ptr.right {
        st.orders.toggle(shown, k, &mons[k]);
    }
    let mut panel_ui = ui.new_child(top_down(Rect::from_min_max(pos2(full.left() + 4.0, split + 4.0), pos2(full.right() - 12.0, full.bottom()))));
    let order = st.orders.panel(&mut panel_ui, data, g, lang);
    let used = panel_ui.min_rect().height() + 8.0;
    if (used - st.orders.height).abs() > 0.5 {
        st.orders.height = used;
        ui.ctx().request_repaint();
    }
    ui.advance_cursor_after_rect(full);
    if let Some((m, at)) = ptr.hover {
        // a Pokémon: its whole team card, unfolded (what the engine read of it: stats, moves, ability...); an egg,
        // or a file of an older engine (no stats in it), the small bubble
        if m["egg"].as_bool() != Some(true) && m["stats"].is_object() {
            crate::cards::bubble(ui.ctx(), at, m, lang, icon);
        } else {
            bubble(ui.ctx(), at, m, lang);
        }
    }
    order
}

/// The box picker (`label`: the box shown), each box with its count and the game's one marked; returns the box
/// clicked. `(shown, current)`: the box shown, the game's box.
fn box_pick(ui: &mut egui::Ui, label: String, boxes: &[Value], (shown, current): (usize, usize), lang: &str, count: &dyn Fn(usize) -> usize) -> Option<usize> {
    let small = mono(SIDE - 2.0);
    let mut go = None;
    egui::ComboBox::from_id_salt("box-pick").selected_text(RichText::new(label).font(small.clone()).color(col::GREY)).show_ui(ui, |ui| {
        for k in 0..boxes.len() {
            let here = if k == current { word(lang, "  ← le jeu", "  ← game") } else { "" };
            let text = format!("{:>2}  {}  ({}){here}", k + 1, boxes[k]["name"].as_str().unwrap_or("?"), count(k));
            if ui.selectable_label(k == shown, RichText::new(text).font(small.clone())).clicked() {
                go = Some(k);
            }
        }
    });
    go
}

/// "cases" | "liste": the box in places or in a list (`list`: the list picked). (Right to left: the list's word first.)
fn view_pick(ui: &mut egui::Ui, list: &mut bool, lang: &str) {
    let small = mono(SIDE - 2.0);
    ui.spacing_mut().item_spacing.x = 2.0;
    let tips = (word(lang, "la boîte en liste : noms, surnoms, objets", "the box as a list: names, nicknames, items"),
                word(lang, "la boîte en cases, comme l'écran de stockage", "the box in places, as the storage screen shows it"));
    for (is_list, text, tip) in [(true, word(lang, "liste", "list"), tips.0), (false, word(lang, "cases", "places"), tips.1)] {
        let on = *list == is_list;
        let c = if on { col::GOLD } else { col::GREY };
        if ui.selectable_label(on, RichText::new(text).font(small.clone()).color(c)).on_hover_text(tip).clicked() {
            *list = is_list;
        }
    }
}

/// The way back to the game's box (shown while another box is); true when clicked.
fn back_button(ui: &mut egui::Ui, lang: &str) -> bool {
    let back = word(lang, "← boîte du jeu", "← game's box");
    let tip = word(lang, "revenir à la boîte actuelle du jeu", "back to the game's current box");
    ui.add(egui::Button::new(RichText::new(back).font(mono(SIDE - 2.0)).color(col::GREY)).frame(false)).on_hover_text(tip).clicked()
}

/// The box shown, as the grid's tiles and the list's lines draw it: its places (null: free), how many it has, the
/// panel's language and width; `test_hover` (test): the first Pokémon's bubble, as if the mouse were on it;
/// `picked`: the places picked for an order.
struct Places<'a> {
    mons: &'a [Value],
    capacity: usize,
    lang: &'a str,
    width: f32,
    ppp: f32,
    test_hover: bool,
    picked: Vec<usize>,
}

/// What the mouse does on the box: the Pokémon under it and where its bubble goes; the place right-clicked.
#[derive(Default)]
struct Pointer<'a> {
    hover: Option<(&'a Value, egui::Pos2)>,
    right: Option<usize>,
}

/// The grid's measures: its columns, a tile's width and height, the gap between tiles, a tile's icon height.
struct Tiles {
    grid: usize,
    tile_w: f32,
    tile_h: f32,
    gap: f32,
    icon_h: f32,
}

impl<'a> Places<'a> {
    /// The places: `grid` columns (6; 5 for a Gen 1 / 2 box), tiles as wide as the panel lets them; `ptr`: the
    /// Pokémon under the mouse, the place right-clicked.
    fn grid_view(&self, ui: &mut egui::Ui, grid: usize, ptr: &mut Pointer<'a>, icon: IconOf) {
        let gap = 4.0;
        let tile_w = ((self.width - gap * (grid - 1) as f32) / grid as f32).floor();
        let num_h = fonts::px(SIDE - 3.0) + 2.0;
        let icon_h = (tile_w * 0.62).clamp(30.0, 56.0);
        let tile_h = 4.0 + icon_h + num_h + 3.0;
        let rows = self.capacity.div_ceil(grid);
        let tiles = Tiles { grid, tile_w, tile_h, gap, icon_h };
        egui::ScrollArea::vertical().id_salt("box-grid").auto_shrink([false, false]).show_rows(ui, tile_h + gap, rows, |ui, range| {
            for r in range {
                let (row, _) = ui.allocate_exact_size(vec2(self.width, tile_h + gap), Sense::hover());
                self.grid_row(ui, row, r, &tiles, ptr, icon);
            }
        });
    }

    /// Row `r` of the grid's tiles in `row`: each place's icon, held item, level and shiny mark, and the pick's.
    fn grid_row(&self, ui: &mut egui::Ui, row: Rect, r: usize, t: &Tiles, ptr: &mut Pointer<'a>, icon: IconOf) {
        let tiny = mono(SIDE - 3.0);
        for c in 0..t.grid {
            let i = r * t.grid + c;
            if i >= self.capacity {
                break;
            }
            let m = self.mons.get(i).filter(|m| !m.is_null());
            let rect = Rect::from_min_size(pos2(row.left() + c as f32 * (t.tile_w + t.gap), row.top()), vec2(t.tile_w, t.tile_h));
            let on = m.is_some() && ui.rect_contains_pointer(rect);
            let picked = self.picked.contains(&i);
            let pt = ui.painter();
            let fill = if on {
                HOVER
            } else if m.is_some() {
                TILE
            } else {
                TILE_EMPTY
            };
            let edge = if picked { Stroke::new(2.0, col::GOLD) } else { Stroke::new(1.0, if on { col::GREY } else { LINE }) };
            pt.rect(rect, 6.0, fill, edge, StrokeKind::Inside);
            let Some(m) = m else { continue };
            if ui.interact(rect, egui::Id::new(("box-place", i)), Sense::click()).secondary_clicked() {
                ptr.right = Some(i);
            }
            let slot = Rect::from_min_size(rect.min + vec2(2.0, 4.0), vec2(t.tile_w - 4.0, t.icon_h));
            mon_icon(pt, slot, m, icon, self.ppp);
            // the held item, small in the tile's bottom right corner (as the games' boxes mark it; beside
            // the level, off the Pokémon's picture)
            item_mark(pt, rect.right_bottom() - vec2(11.0, 11.0), 10.0, m, icon, self.ppp);
            pt.text(pos2(rect.center().x, rect.bottom() - 3.0), Align2::CENTER_BOTTOM, level(m, self.lang), tiny.clone(), col::LIGHT);
            if m["shiny"].as_bool() == Some(true) {
                sparkle(pt, pos2(rect.left() + 9.0, rect.top() + 9.0), 5.0);
            }
            if picked {
                tick(pt, pos2(rect.right() - 9.0, rect.top() + 9.0), 6.0);
            }
            if on || (self.test_hover && ptr.hover.is_none()) {
                let at = if on { ui.ctx().pointer_latest_pos().unwrap_or(rect.center()) } else { rect.center() };
                ptr.hover = Some((m, at));
            }
        }
    }

    /// The list (as Gen 1 / 2's PC shows a box; any game's box on "liste"); `ptr` as `grid_view`'s.
    fn list_view(&self, ui: &mut egui::Ui, ptr: &mut Pointer<'a>, icon: IconOf) {
        let row_h = (fonts::px(SIDE) + 12.0).max(28.0);
        let num_w = ui.fonts(|f| f.layout_no_wrap("00".into(), mono(SIDE - 2.0), Color32::WHITE).size().x);
        let used = self.mons.iter().filter(|m| !m.is_null()).count();
        egui::ScrollArea::vertical().id_salt("box-list").auto_shrink([false, false]).show_rows(ui, row_h, self.capacity, |ui, range| {
            for i in range {
                self.list_line(ui, i, used, (row_h, num_w), ptr, icon);
            }
        });
    }

    /// Line `i` of the list (`used`: how many places are taken, the first free one says so): its number, icon, name,
    /// nickname, held item, shiny mark and level. `(row_h, num_w)`: a line's height, the numbers' width.
    fn list_line(&self, ui: &mut egui::Ui, i: usize, used: usize, (row_h, num_w): (f32, f32), ptr: &mut Pointer<'a>, icon: IconOf) {
        let (font, small) = (mono(SIDE), mono(SIDE - 2.0));
        let lang = self.lang;
        let m = self.mons.get(i).filter(|m| !m.is_null());
        let (rect, resp) = ui.allocate_exact_size(vec2(self.width, row_h), Sense::click());
        let pt = ui.painter();
        if resp.hovered() && m.is_some() {
            pt.rect_filled(rect, 5.0, HOVER);
        } else if i % 2 == 1 {
            pt.rect_filled(rect, 5.0, STRIPE);
        }
        if m.is_some() && resp.secondary_clicked() {
            ptr.right = Some(i);
        }
        if self.picked.contains(&i) {
            pt.rect_stroke(rect, 5.0, Stroke::new(2.0, col::GOLD), StrokeKind::Inside);
        }
        let y = rect.center().y;
        pt.text(pos2(rect.left() + 8.0, y), Align2::LEFT_CENTER, format!("{:02}", i + 1), small.clone(), if m.is_some() { col::GREY } else { col::TIME });
        let Some(m) = m else {
            if i == used {
                pt.text(pos2(rect.left() + 20.0 + num_w, y), Align2::LEFT_CENTER, word(lang, "— libre —", "— free —"), small.clone(), col::TIME);
            }
            return;
        };
        let side = row_h - 4.0;
        let slot = Rect::from_min_size(pos2(rect.left() + 16.0 + num_w, rect.top() + 2.0), vec2(side * 1.2, side));
        mon_icon(pt, slot, m, icon, self.ppp);
        let g = pt.text(pos2(slot.right() + 10.0, y), Align2::LEFT_CENTER, name(m, lang), font, col::LIGHT);
        let mut x = g.right() + 10.0;
        let nick = m["nick"].as_str().unwrap_or("");
        if !nick.is_empty() && !nick.eq_ignore_ascii_case(m["species"].as_str().unwrap_or("")) {
            let g = pt.text(pos2(x, y), Align2::LEFT_CENTER, format!("« {nick} »"), small.clone(), col::GREY);
            x = g.right() + 10.0;
        }
        if item_mark(pt, pos2(x + 8.0, y), 8.0, m, icon, self.ppp) {
            x += 22.0;
        }
        if m["shiny"].as_bool() == Some(true) {
            sparkle(pt, pos2(x + 5.0, y), 5.0);
        }
        let g = pt.text(pos2(rect.right() - 8.0, y), Align2::RIGHT_CENTER, level(m, lang), small, col::LIGHT);
        if self.picked.contains(&i) {
            tick(pt, pos2(g.left() - 14.0, y), 6.0);
        }
        if resp.hovered() || (self.test_hover && ptr.hover.is_none()) {
            ptr.hover = Some((m, ui.ctx().pointer_latest_pos().filter(|_| resp.hovered()).unwrap_or(rect.center())));
        }
    }
}

/// A small ◀ / ▶ button drawn with the painter (no font has to have the glyph).
fn arrow(ui: &mut egui::Ui, left: bool, tip: &str) -> bool {
    let h = fonts::px(SIDE) + 6.0;
    let (rect, resp) = ui.allocate_exact_size(vec2(h * 0.9, h), Sense::click());
    let c = if resp.hovered() { col::GOLD } else { col::GREY };
    if resp.hovered() {
        ui.painter().rect_filled(rect, 3.0, hex(0x2a2f38));
    }
    let (cx, cy, s) = (rect.center().x, rect.center().y, h * 0.22);
    let pts = if left {
        vec![pos2(cx - s, cy), pos2(cx + s * 0.8, cy - s * 1.2), pos2(cx + s * 0.8, cy + s * 1.2)]
    } else {
        vec![pos2(cx + s, cy), pos2(cx - s * 0.8, cy - s * 1.2), pos2(cx - s * 0.8, cy + s * 1.2)]
    };
    ui.painter().add(Shape::convex_polygon(pts, c, Stroke::NONE));
    resp.on_hover_text(tip).clicked()
}

/// A Pokémon's party icon in `slot` (a whole number of screen pixels per picture pixel when it fits), or an egg.
fn mon_icon(p: &egui::Painter, slot: Rect, m: &Value, icon: IconOf, ppp: f32) {
    if m["egg"].as_bool() == Some(true) {
        egg(p, slot.center(), (slot.height() * 0.36).min(slot.width() * 0.3));
        return;
    }
    let tex: Option<(TextureId, [usize; 2])> = m["icon"].as_str().and_then(|path| icon(path));
    let Some((tex, [w, h])) = tex else {
        p.text(slot.center(), Align2::CENTER_CENTER, "?", mono(SIDE + 2.0), col::GREY);
        return;
    };
    let fit = (slot.width() * ppp / w as f32).min(slot.height() * ppp / h as f32);
    let scale = if fit >= 1.0 { fit.floor() } else { fit };
    let size = vec2(w as f32, h as f32) * scale / ppp;
    let min = ((slot.center() - size / 2.0).to_vec2() * ppp).round() / ppp;
    p.image(tex, Rect::from_min_size(min.to_pos2(), size), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
}

/// A held item's bag picture centred on `c` in a square of half side `r` (whole multiples of its pixels from twice
/// its size: below that a whole multiple would keep a 24 px picture at 24 px in any square up to 48 px); false when
/// the Pokémon holds nothing (or the picture is not there).
fn item_mark(p: &egui::Painter, c: egui::Pos2, r: f32, m: &Value, icon: IconOf, ppp: f32) -> bool {
    let Some((tex, [w, h])) = m["item_icon"].as_str().and_then(|path| icon(path)) else { return false };
    let fit = (2.0 * r * ppp) / w.max(h) as f32;
    let k = if fit >= 2.0 { fit.floor() } else { (w.max(h) as f32 * fit).round() / w.max(h) as f32 };
    let size = vec2(w as f32 * k / ppp, h as f32 * k / ppp);
    let min = ((c - size / 2.0).to_vec2() * ppp).round() / ppp;
    p.image(tex, Rect::from_min_size(min.to_pos2(), size), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
    true
}

/// An egg: a cream oval (narrower at the top) with green spots.
fn egg(p: &egui::Painter, c: egui::Pos2, r: f32) {
    let pts: Vec<egui::Pos2> = (0..32)
        .map(|i| std::f32::consts::TAU * i as f32 / 32.0)
        .map(|a| {
            let y = -a.cos();
            let w = if y < 0.0 { 0.78 } else { 0.92 };
            c + vec2(a.sin() * r * w, y * r * 1.15)
        })
        .collect();
    p.add(Shape::convex_polygon(pts, hex(0xf3ecd2), Stroke::new(1.0, hex(0x101010))));
    for (dx, dy, s) in [(-0.35, -0.35, 0.22), (0.3, 0.05, 0.26), (-0.2, 0.5, 0.18)] {
        p.circle_filled(c + vec2(dx * r, dy * r), s * r, hex(0x6cbf5a));
    }
}

/// A pick's mark: a gold disc with a dark tick.
fn tick(p: &egui::Painter, c: egui::Pos2, r: f32) {
    p.circle_filled(c, r, col::GOLD);
    let pts = vec![c + vec2(-0.5 * r, 0.0), c + vec2(-0.12 * r, 0.42 * r), c + vec2(0.5 * r, -0.38 * r)];
    p.add(Shape::line(pts, Stroke::new(1.6, hex(0x101010))));
}

/// A shiny's mark: a small gold four-point star (not convex: drawn as triangles from its centre).
fn sparkle(p: &egui::Painter, c: egui::Pos2, r: f32) {
    let k = r * 0.32;
    let pts = [c + vec2(0.0, -r), c + vec2(k, -k), c + vec2(r, 0.0), c + vec2(k, k), c + vec2(0.0, r), c + vec2(-k, k), c + vec2(-r, 0.0), c + vec2(-k, -k)];
    for i in 0..8 {
        p.add(Shape::convex_polygon(vec![c, pts[i], pts[(i + 1) % 8]], col::GOLD, Stroke::NONE));
    }
}

/// The bubble at `at` (under it to the right; on the other side when it would leave the window): the species in the
/// panel's language and its gender, then the level, the nickname, the item, shiny / egg.
fn bubble(ctx: &egui::Context, at: egui::Pos2, m: &Value, lang: &str) {
    let egg = m["egg"].as_bool() == Some(true);
    let mut head = if egg { word(lang, "Œuf", "Egg").to_string() } else { name(m, lang).to_string() };
    match m["gender"].as_u64() {
        Some(0) => head.push_str(" ♂"),
        Some(1) => head.push_str(" ♀"),
        _ => {}
    }
    let mut lines: Vec<(String, Color32)> = Vec::new();
    if !egg {
        lines.push((format!("{} {}", word(lang, "niveau", "level"), m["level"].as_u64().unwrap_or(0)), col::LIGHT));
    }
    let nick = m["nick"].as_str().unwrap_or("");
    if !nick.is_empty() && !nick.eq_ignore_ascii_case(m["species"].as_str().unwrap_or("")) {
        lines.push((format!("{} « {nick} »", word(lang, "surnom", "nickname")), col::GREY));
    }
    let item = m[if lang == "en" { "item_en" } else { "item_fr" }].as_str().or(m["item"].as_str()).unwrap_or("");
    if !item.is_empty() {
        lines.push((format!("{} {item}", word(lang, "objet :", "item:")), col::GREY));
    }
    if m["shiny"].as_bool() == Some(true) {
        lines.push((word(lang, "Shiny", "Shiny").to_string(), col::GOLD));
    }
    if egg {
        lines.push((format!("{} {}", word(lang, "pas encore éclos :", "not hatched yet:"), name(m, lang)), col::GREY));
    }
    let (head_g, gs) = ctx.fonts(|f| {
        (
            f.layout_no_wrap(head, bold(SIDE), col::GOLD),
            lines.into_iter().map(|(t, c)| f.layout_no_wrap(t, mono(SIDE - 2.0), c)).collect::<Vec<_>>(),
        )
    });
    let w = gs.iter().map(|g| g.size().x).fold(head_g.size().x, f32::max);
    let h = head_g.size().y + gs.iter().map(|g| g.size().y + 2.0).sum::<f32>();
    let size = vec2(w, h) + vec2(20.0, 14.0);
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
    let pt = ctx.layer_painter(egui::LayerId::new(egui::Order::Tooltip, egui::Id::new("box-bubble")));
    pt.rect_filled(r.translate(vec2(0.0, 3.0)).expand(2.0), 10.0, Color32::from_black_alpha(110));
    pt.rect_filled(r, 8.0, hex(0x0f1216));
    let edge = if m["shiny"].as_bool() == Some(true) { col::GOLD } else { col::CLAUDE };
    pt.rect_stroke(r, 8.0, Stroke::new(1.5, edge), StrokeKind::Inside);
    let mut y = r.top() + 7.0;
    let hh = head_g.size().y;
    pt.galley(pos2(r.left() + 10.0, y), head_g, Color32::WHITE);
    y += hh + 2.0;
    for g in gs {
        let gh = g.size().y;
        pt.galley(pos2(r.left() + 10.0, y), g, Color32::WHITE);
        y += gh + 2.0;
    }
}
