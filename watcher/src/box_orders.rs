//! The Boîte tab's orders: Pokémon picked with a right click (one or several, from any box), then under the box an
//! order for the agent about them: rename, release, give an item from the bag, or the owner's own words. The order
//! names each Pokémon as the game does (species, level, gender, nickname) with its box and place, and goes as a
//! one-off order (never kept in ordres.md): now (the running step stops) or after the running step.
//!
//! A pick holds the Pokémon's uid: when the box changes under it (released, moved, the agent at the PC), the pick
//! is dropped. Nothing is sent while a field is missing; a release needs its box ticked first.

use crate::boxes::{level, name};
use crate::fonts::{self, mono};
use crate::model::{col, hex};
use eframe::egui::{self, vec2, Align, Color32, FontFamily, FontId, Layout, RichText, Sense, Stroke, StrokeKind};
use serde_json::Value;
use std::time::Instant;

/// The panel's text size (boxes.rs SIDE).
const SIDE: f32 = 14.0;
/// The longest nickname the games take (Gen 1 to 5: 10 letters).
const NICK_MAX: usize = 10;
/// How long "ordre envoyé" stays under the box.
const SENT_SECS: f32 = 4.0;

/// A Pokémon picked: its box, its place, its uid (another Pokémon there: the pick is dropped) and the name typed
/// for it (renaming).
#[derive(Clone)]
struct Pick {
    box_k: usize,
    slot: usize,
    uid: String,
    nick: String,
}

/// What the order does.
#[derive(Default, Clone, Copy, PartialEq, Debug)]
pub enum Action {
    #[default]
    Rename,
    Release,
    Item,
    Free,
}

/// When the order goes: now (the running step stops, Claude keeps its context) or after the running step.
#[derive(Clone, Copy, PartialEq, Debug)]
pub enum When {
    Now,
    After,
}

/// The picks and the order being written, kept between frames.
#[derive(Default)]
pub struct Orders {
    picks: Vec<Pick>,
    action: Action,
    /// the bag item picked (its name as the game writes it)
    item: Option<String>,
    free: String,
    /// a release: ticked by the owner before it can go
    confirmed: bool,
    sent: Option<Instant>,
    /// the panel's height last frame (the box's grid gets the rest)
    pub height: f32,
}

/// A picked Pokémon as the order names it: the Pokémon, its box's number and name, its place, the name typed.
pub struct Named<'a> {
    pub m: &'a Value,
    pub box_k: usize,
    pub box_name: &'a str,
    pub slot: usize,
    pub nick: &'a str,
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

impl Orders {
    /// A right click on box `box_k`'s place `slot` (Pokémon `m`): picked, or no longer.
    pub fn toggle(&mut self, box_k: usize, slot: usize, m: &Value) {
        self.confirmed = false;
        self.sent = None;
        if let Some(i) = self.picks.iter().position(|p| p.box_k == box_k && p.slot == slot) {
            self.picks.remove(i);
            return;
        }
        let uid = m["uid"].as_str().unwrap_or("").to_string();
        self.picks.push(Pick { box_k, slot, uid, nick: String::new() });
    }

    pub fn is_picked(&self, box_k: usize, slot: usize) -> bool {
        self.picks.iter().any(|p| p.box_k == box_k && p.slot == slot)
    }

    /// Test (snapshot): OPEN=boxes-pick picks the box's first two Pokémon and names the first; boxes-pick-release,
    /// -item, -free show that kind.
    pub fn test_picks(&mut self, box_k: usize, b: &Value, open: &str) {
        let mons = b["mons"].as_array().map(Vec::as_slice).unwrap_or(&[]);
        for (k, m) in mons.iter().enumerate().filter(|(_, m)| !m.is_null()).take(2) {
            self.toggle(box_k, k, m);
        }
        if let Some(p) = self.picks.first_mut() {
            p.nick = "ZEPHYR".into();
        }
        self.action = match open {
            "boxes-pick-release" => Action::Release,
            "boxes-pick-item" => Action::Item,
            "boxes-pick-free" => Action::Free,
            _ => Action::Rename,
        };
    }

    /// The picks whose Pokémon is still there (the boxes read again): the others are dropped.
    pub fn keep_valid(&mut self, boxes: &[Value]) {
        self.picks.retain(|p| mon_at(boxes, p.box_k, p.slot).is_some_and(|m| m["uid"].as_str().unwrap_or("") == p.uid));
    }

    /// The panel under the box (`data`: the boxes' file, `g`: the state, for the bag): the picks, the order's
    /// kind and its fields, the two buttons. Returns the order to send.
    pub fn panel(&mut self, ui: &mut egui::Ui, data: &Value, g: &Value, lang: &str) -> Option<(String, When)> {
        if self.picks.is_empty() {
            hint(ui, lang, self.sent);
            return None;
        }
        let boxes = data["boxes"].as_array().map(Vec::as_slice).unwrap_or(&[]);
        let gen = data["gen"].as_u64().unwrap_or(3);
        let rule = ui.available_rect_before_wrap();
        ui.painter().line_segment([rule.left_top(), rule.right_top()], Stroke::new(1.0, hex(0x2a3340)));
        ui.add_space(6.0);
        self.head(ui, boxes, lang);
        self.kinds(ui, gen, lang);
        ui.add_space(4.0);
        self.fields(ui, boxes, g, lang);
        ui.add_space(6.0);
        let when = self.buttons(ui, lang)?;
        let named: Vec<Named> = self.named(boxes);
        let text = order_text(self.action, &named, self.item.as_deref(), &self.free, gen, lang)?;
        self.clear();
        Some((text, when))
    }

    /// After a send: nothing picked, the fields empty; "ordre envoyé" for a moment.
    fn clear(&mut self) {
        *self = Orders { action: self.action, sent: Some(Instant::now()), height: self.height, ..Default::default() };
    }

    fn named<'a>(&'a self, boxes: &'a [Value]) -> Vec<Named<'a>> {
        self.picks
            .iter()
            .filter_map(|p| {
                let m = mon_at(boxes, p.box_k, p.slot)?;
                let box_name = boxes[p.box_k]["name"].as_str().unwrap_or("?");
                Some(Named { m, box_k: p.box_k, box_name, slot: p.slot, nick: &p.nick })
            })
            .collect()
    }

    /// "2 Pokémon choisis : TOGETIC N.32, RACAILLOU N.6" and the way to drop them all.
    fn head(&mut self, ui: &mut egui::Ui, boxes: &[Value], lang: &str) {
        let list: Vec<String> = self
            .picks
            .iter()
            .filter_map(|p| mon_at(boxes, p.box_k, p.slot))
            .map(|m| format!("{} {}", name(m, lang), level(m, lang)).trim().to_string())
            .collect();
        let n = list.len();
        let head = match lang {
            "en" => format!("{n} picked: {}", list.join(", ")),
            _ => format!("{n} choisi{} : {}", if n > 1 { "s" } else { "" }, list.join(", ")),
        };
        let mut drop_all = false;
        ui.horizontal(|ui| {
            let tip = word(lang, "ne plus choisir aucun Pokémon", "pick no Pokémon any more");
            drop_all = small_button(ui, word(lang, "vider", "clear"), tip, true).clicked();
            ui.add(egui::Label::new(RichText::new(head).font(mono(SIDE - 1.0)).color(col::GOLD)).wrap());
        });
        if drop_all {
            self.picks.clear();
        }
    }

    /// The order's kinds: Renommer, Relâcher, Objet (from Gen 2: no held items in Gen 1), Ordre libre.
    fn kinds(&mut self, ui: &mut egui::Ui, gen: u64, lang: &str) {
        let kinds = [
            (Action::Rename, word(lang, "Renommer", "Rename"), word(lang, "un surnom pour chacun", "a nickname for each")),
            (Action::Release, word(lang, "Relâcher", "Release"), word(lang, "les relâcher : perdus pour de bon", "release them: gone for good")),
            (Action::Item, word(lang, "Objet", "Item"), word(lang, "leur donner un objet du sac", "give them an item from the bag")),
            (Action::Free, word(lang, "Ordre libre", "Free order"), word(lang, "un ordre écrit à la main à leur sujet", "an order of your own about them")),
        ];
        if gen < 2 && self.action == Action::Item {
            self.action = Action::Rename;
        }
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 4.0;
            for (kind, text, tip) in kinds.into_iter().filter(|k| gen >= 2 || k.0 != Action::Item) {
                let on = self.action == kind;
                let c = if on { col::GOLD } else { col::GREY };
                if ui.selectable_label(on, RichText::new(text).font(mono(SIDE - 2.0)).color(c)).on_hover_text(tip).clicked() {
                    self.action = kind;
                    self.confirmed = false;
                }
            }
        });
    }

    /// The fields of the kind picked.
    fn fields(&mut self, ui: &mut egui::Ui, boxes: &[Value], g: &Value, lang: &str) {
        match self.action {
            Action::Rename => self.rename_fields(ui, boxes, lang),
            Action::Release => self.release_field(ui, lang),
            Action::Item => self.item_field(ui, g, lang),
            Action::Free => {
                let hint = word(lang, "ex. : mets-le dans l'équipe à la place du plus faible", "e.g. put it in the team instead of the weakest one");
                let edit = egui::TextEdit::multiline(&mut self.free).hint_text(hint).font(mono(SIDE - 1.0)).desired_rows(2).desired_width(f32::INFINITY);
                ui.add(edit);
            }
        }
    }

    /// One line per Pokémon: its name, then the new one (an egg: none).
    fn rename_fields(&mut self, ui: &mut egui::Ui, boxes: &[Value], lang: &str) {
        let label_w = ui.fonts(|f| f.layout_no_wrap("MMMMMMMMMM N.100 →".into(), mono(SIDE - 2.0), Color32::WHITE).size().x);
        for p in &mut self.picks {
            let Some(m) = mon_at(boxes, p.box_k, p.slot) else { continue };
            ui.horizontal(|ui| {
                let label = format!("{} {} →", name(m, lang), level(m, lang));
                let (r, _) = ui.allocate_exact_size(vec2(label_w, fonts::px(SIDE) + 6.0), Sense::hover());
                ui.painter().text(r.left_center(), egui::Align2::LEFT_CENTER, label, mono(SIDE - 2.0), col::LIGHT);
                if m["egg"].as_bool() == Some(true) {
                    ui.label(RichText::new(word(lang, "un œuf n'a pas de surnom", "an egg has no nickname")).font(mono(SIDE - 2.0)).color(col::DIM));
                    return;
                }
                let hint = word(lang, "nouveau nom", "new name");
                ui.add(egui::TextEdit::singleline(&mut p.nick).char_limit(NICK_MAX).hint_text(hint).font(mono(SIDE - 1.0)).desired_width(130.0));
            });
        }
    }

    fn release_field(&mut self, ui: &mut egui::Ui, lang: &str) {
        let n = self.picks.len();
        let text = match lang {
            "en" => format!("I confirm: release {n} Pokémon (for good)"),
            _ => format!("je confirme : relâcher {n} Pokémon (pour de bon)"),
        };
        ui.checkbox(&mut self.confirmed, RichText::new(text).font(mono(SIDE - 2.0)).color(col::RED));
    }

    /// The bag's items a Pokémon can hold (key items and machines left out), as the game names them.
    fn item_field(&mut self, ui: &mut egui::Ui, g: &Value, lang: &str) {
        let items = holdable(g, lang);
        if items.is_empty() {
            ui.label(RichText::new(word(lang, "sac vide ou illisible pour l'instant", "bag empty or not readable yet")).font(mono(SIDE - 2.0)).color(col::DIM));
            return;
        }
        let shown = self.item.as_ref().and_then(|it| items.iter().find(|(game, _)| game == it)).map(|(_, label)| label.clone());
        let shown = shown.unwrap_or_else(|| word(lang, "choisir un objet du sac", "pick an item from the bag").to_string());
        egui::ComboBox::from_id_salt("box-order-item").width(ui.available_width().min(320.0)).selected_text(RichText::new(shown).font(mono(SIDE - 2.0))).show_ui(ui, |ui| {
            for (game, label) in &items {
                let on = self.item.as_deref() == Some(game.as_str());
                if ui.selectable_label(on, RichText::new(label).font(mono(SIDE - 2.0))).clicked() {
                    self.item = Some(game.clone());
                }
            }
        });
    }

    /// "Maintenant" and "Après l'étape", usable once the order is complete; the one clicked.
    fn buttons(&mut self, ui: &mut egui::Ui, lang: &str) -> Option<When> {
        let ready = self.ready();
        let mut when = None;
        // (a row of the buttons' height: a right-to-left layout would take the whole height left)
        let row = vec2(ui.available_width(), fonts::px(SIDE) + 16.0);
        ui.allocate_ui_with_layout(row, Layout::right_to_left(Align::Center), |ui| {
            ui.spacing_mut().item_spacing.x = 8.0;
            let tip = word(lang, "attend la fin de l'étape en cours", "waits for the running step to end");
            if small_button(ui, word(lang, "Après l'étape", "After the step"), tip, ready).clicked() && ready {
                when = Some(When::After);
            }
            let tip = word(lang, "l'étape en cours s'arrête et Claude le fait tout de suite", "the running step stops and Claude does it at once");
            if gold_button(ui, word(lang, "Maintenant", "Now"), tip, ready).clicked() && ready {
                when = Some(When::Now);
            }
            if !ready {
                ui.label(RichText::new(self.missing(lang)).font(mono(SIDE - 3.0)).color(col::DIM));
            }
        });
        when
    }

    /// The order has what it needs.
    fn ready(&self) -> bool {
        match self.action {
            Action::Rename => self.picks.iter().any(|p| !p.nick.trim().is_empty()),
            Action::Release => self.confirmed,
            Action::Item => self.item.is_some(),
            Action::Free => !self.free.trim().is_empty(),
        }
    }

    /// What is still missing, beside the buttons.
    fn missing(&self, lang: &str) -> &'static str {
        match self.action {
            Action::Rename => word(lang, "écris un nom", "type a name"),
            Action::Release => word(lang, "coche la confirmation", "tick the confirmation"),
            Action::Item => word(lang, "choisis l'objet", "pick the item"),
            Action::Free => word(lang, "écris l'ordre", "write the order"),
        }
    }
}

/// Without a pick: how to pick (or, a moment after a send, that it went).
fn hint(ui: &mut egui::Ui, lang: &str, sent: Option<Instant>) {
    let recent = sent.is_some_and(|t| t.elapsed().as_secs_f32() < SENT_SECS);
    let (text, c) = if recent {
        ui.ctx().request_repaint_after(std::time::Duration::from_millis(500));
        (word(lang, "ordre envoyé à l'agent", "order sent to the agent"), col::GOLD)
    } else {
        (word(lang, "clic droit sur des Pokémon : un ordre à leur sujet (renommer, relâcher, objet…)", "right click Pokémon: an order about them (rename, release, item…)"), col::DIM)
    };
    ui.add(egui::Label::new(RichText::new(text).font(mono(SIDE - 3.0)).color(c)).wrap());
}

/// Box `k`'s Pokémon at place `slot` (None: no such box, a free place).
fn mon_at(boxes: &[Value], k: usize, slot: usize) -> Option<&Value> {
    boxes.get(k)?["mons"].as_array()?.get(slot).filter(|m| !m.is_null())
}

/// (the name the game writes, the menu's line) of each bag item a Pokémon can hold.
fn holdable(g: &Value, lang: &str) -> Vec<(String, String)> {
    let pockets = g["pockets"].as_array().map(Vec::as_slice).unwrap_or(&[]);
    let usable = pockets.iter().filter(|p| !matches!(p["pocket"].as_str(), Some("key" | "tm")));
    usable
        .flat_map(|p| p["items"].as_array().into_iter().flatten())
        .filter_map(|it| {
            let game = it["name"].as_str().or(it["fr"].as_str())?.to_string();
            let shown = it[lang].as_str().or(it["fr"].as_str()).unwrap_or(&game);
            let label = match it["count"].as_u64().or(it["qty"].as_u64()) {
                Some(n) if n > 1 => format!("{shown} ×{n}"),
                _ => shown.to_string(),
            };
            Some((game, label))
        })
        .collect()
}

/// A Pokémon as the order names it: "TOGETIC N32 ♂ « ZEPHYR » (boîte 2 « BOITE 2 », place 18 : rangée 3, colonne 6)".
fn describe(p: &Named, gen: u64, lang: &str) -> String {
    let m = p.m;
    let en = lang == "en";
    let mut s = if m["egg"].as_bool() == Some(true) {
        word(lang, "ŒUF", "EGG").to_string()
    } else {
        format!("{} {}{}", m["species"].as_str().unwrap_or("?"), if en { "Lv" } else { "N" }, m["level"].as_u64().unwrap_or(0))
    };
    match m["gender"].as_u64() {
        Some(0) => s.push_str(" ♂"),
        Some(1) => s.push_str(" ♀"),
        _ => {}
    }
    let nick = m["nick"].as_str().unwrap_or("");
    if !nick.is_empty() && !nick.eq_ignore_ascii_case(m["species"].as_str().unwrap_or("")) {
        s.push_str(&format!(" « {nick} »"));
    }
    let (k, place) = (p.box_k + 1, p.slot + 1);
    let spot = match (gen >= 3, en) {
        (true, true) => format!("box {k} « {} », place {place}: row {}, column {}", p.box_name, p.slot / 6 + 1, p.slot % 6 + 1),
        (true, false) => format!("boîte {k} « {} », place {place} : rangée {}, colonne {}", p.box_name, p.slot / 6 + 1, p.slot % 6 + 1),
        (false, true) => format!("box {k} « {} », line {place} of the list", p.box_name),
        (false, false) => format!("boîte {k} « {} », ligne {place} de la liste", p.box_name),
    };
    format!("{s} ({spot})")
}

/// The order for the agent (None while a field is missing).
pub fn order_text(action: Action, picks: &[Named], item: Option<&str>, free: &str, gen: u64, lang: &str) -> Option<String> {
    if picks.is_empty() {
        return None;
    }
    let en = lang == "en";
    let all = picks.iter().map(|p| describe(p, gen, lang)).collect::<Vec<_>>().join(" ; ");
    let back = word(lang, " Puis reprends ce que tu faisais.", " Then go back to what you were doing.");
    let body = match action {
        Action::Rename => rename_text(picks, gen, lang)?,
        Action::Release if en => format!(
            "Release these Pokémon for good from the PC (RELEASE): {all}. Check the species, level and place before each confirmation, and release no other."
        ),
        Action::Release => format!(
            "Relâche définitivement ces Pokémon depuis le PC (RELÂCHER) : {all}. Vérifie l'espèce, le niveau et la place avant chaque confirmation, et n'en relâche aucun autre."
        ),
        Action::Item => {
            let item = item?;
            if en {
                format!(
                    "Give the item {item} to: {all}. If the game cannot give an item in the box, withdraw the Pokémon into the team, give it (Pokémon menu → ITEM → GIVE; an item it held goes back to the bag), then deposit it again in its place."
                )
            } else {
                format!(
                    "Donne l'objet {item} à : {all}. Si le jeu ne permet pas de donner un objet dans la boîte, reprends le Pokémon dans l'équipe, donne-le (menu Pokémon → OBJET → DONNER ; l'objet qu'il tenait revient au sac), puis redépose-le à sa place."
                )
            }
        }
        Action::Free => {
            let free = free.trim();
            if free.is_empty() {
                return None;
            }
            if en {
                format!("About these Pokémon of the PC: {all}. {free}")
            } else {
                format!("À propos de ces Pokémon du PC : {all}. {free}")
            }
        }
    };
    Some(format!("{body}{back}"))
}

/// The renaming order: each Pokémon with a name typed (eggs and empty names left out).
fn rename_text(picks: &[Named], gen: u64, lang: &str) -> Option<String> {
    let named: Vec<String> = picks
        .iter()
        .filter(|p| !p.nick.trim().is_empty() && p.m["egg"].as_bool() != Some(true))
        .map(|p| format!("{} → « {} »", describe(p, gen, lang), p.nick.trim()))
        .collect();
    if named.is_empty() {
        return None;
    }
    let list = named.join(" ; ");
    Some(if lang == "en" {
        format!(
            "Rename: {list}. A nickname is changed by the game's Name Rater: withdraw the Pokémon into the team, have it renamed, then deposit it again in its place."
        )
    } else {
        format!(
            "Renomme : {list}. Un surnom se change chez le juge des surnoms du jeu (Name Rater) : reprends le Pokémon dans l'équipe, fais-le renommer, puis redépose-le à sa place."
        )
    })
}

/// A small outlined button (`on` false: greyed, not clickable).
fn small_button(ui: &mut egui::Ui, text: &str, tip: &str, on: bool) -> egui::Response {
    let colour = if on { col::LIGHT } else { col::DIM };
    let galley = ui.painter().layout_no_wrap(text.to_string(), mono(SIDE - 2.0), colour);
    let sense = if on { Sense::click() } else { Sense::hover() };
    let (rect, resp) = ui.allocate_exact_size(galley.size() + vec2(20.0, 10.0), sense);
    let fill = if on && resp.hovered() { hex(0x2a2f38) } else { hex(0x161b22) };
    ui.painter().rect(rect, 5.0, fill, Stroke::new(1.0, hex(0x3a4350)), StrokeKind::Inside);
    ui.painter().galley(rect.center() - galley.size() / 2.0, galley, colour);
    resp.on_hover_text(tip)
}

/// The main button, gold (`on` false: outlined and greyed, not clickable).
fn gold_button(ui: &mut egui::Ui, text: &str, tip: &str, on: bool) -> egui::Response {
    if !on {
        return small_button(ui, text, tip, false);
    }
    let galley = ui.painter().layout_no_wrap(text.to_string(), bold(SIDE - 1.0), Color32::BLACK);
    let (rect, resp) = ui.allocate_exact_size(galley.size() + vec2(28.0, 12.0), Sense::click());
    let fill = if resp.hovered() { col::GOLD.gamma_multiply(0.85) } else { col::GOLD };
    ui.painter().rect_filled(rect, 6.0, fill);
    ui.painter().galley(rect.center() - galley.size() / 2.0, galley, Color32::BLACK);
    resp.on_hover_text(tip)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn togetic() -> Value {
        json!({"species": "TOGETIC", "level": 32, "gender": 0, "nick": "TOGETIC", "uid": "1", "egg": false})
    }

    #[test]
    fn an_order_names_the_pokemon_its_box_and_place() {
        let m = togetic();
        let p = Named { m: &m, box_k: 1, box_name: "BOITE 2", slot: 17, nick: "ZEPHYR" };
        let t = order_text(Action::Rename, &[p], None, "", 2, "fr").unwrap();
        assert!(t.starts_with("Renomme : TOGETIC N32 ♂ (boîte 2 « BOITE 2 », ligne 18 de la liste) → « ZEPHYR »"), "{t}");
        let p = Named { m: &m, box_k: 1, box_name: "BOX 2", slot: 17, nick: "" };
        let t = order_text(Action::Release, &[p], None, "", 3, "fr").unwrap();
        assert!(t.contains("TOGETIC N32 ♂ (boîte 2 « BOX 2 », place 18 : rangée 3, colonne 6)"), "{t}");
    }

    #[test]
    fn an_order_with_a_field_missing_is_not_sent() {
        let m = togetic();
        let p = || Named { m: &m, box_k: 0, box_name: "B", slot: 0, nick: " " };
        assert!(order_text(Action::Rename, &[p()], None, "", 2, "fr").is_none());
        assert!(order_text(Action::Item, &[p()], None, "", 2, "fr").is_none());
        assert!(order_text(Action::Free, &[p()], None, "  ", 2, "fr").is_none());
        assert!(order_text(Action::Item, &[p()], Some("PIECE RUNE"), "", 2, "fr").unwrap().contains("Donne l'objet PIECE RUNE à : TOGETIC"));
    }

    #[test]
    fn a_pick_is_dropped_when_its_pokemon_left_the_place() {
        let mut o = Orders::default();
        let m = togetic();
        o.toggle(0, 2, &m);
        assert!(o.is_picked(0, 2));
        let boxes = vec![json!({"name": "B", "mons": [null, null, {"uid": "2", "species": "X"}]})];
        o.keep_valid(&boxes);
        assert!(o.picks.is_empty());
        o.toggle(0, 2, &m);
        o.toggle(0, 2, &m);
        assert!(o.picks.is_empty());
    }
}
