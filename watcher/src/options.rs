//! The Partie panel's "Réglages" tab: the game's own options (text speed, battle scene, frame...), as the game
//! has them now (the engine's `options` block: each option with the game's own words, the panel's French and
//! English, its choices and the game's value; window frames with a picture per choice). Changed here, they make an
//! "Envoyer l'ordre" button appear at the bottom right: the changes, as an order the agent carries out in the
//! game's options menu (the order quotes the game's own words, so the agent finds them on the screen).
//! Sent changes stay shown as pending until the game has them (or the game being played changes): they are not
//! sent twice.

use crate::fonts::mono;
use crate::model::{col, hex, tr};
use crate::ui::IconOf;
use eframe::egui::{self, pos2, vec2, Align, Align2, Color32, FontFamily, FontId, Layout, Rect, Sense, Stroke, StrokeKind};
use serde_json::Value;
use std::collections::BTreeMap;

/// The tab's own state, kept between frames: the options changed in the panel and not sent yet, the ones sent and
/// not yet in the game.
#[derive(Default)]
pub struct OptState {
    /// the game these changes belong to (another game: they are forgotten)
    game: String,
    /// option id -> the choice wanted (only those that differ from the game's value)
    wanted: BTreeMap<String, usize>,
    /// option id -> the choice ordered, while the game does not have it yet
    sent: BTreeMap<String, usize>,
    /// the snapshot test's change was made (once)
    tested: bool,
}

/// How a choice is drawn.
#[derive(Clone, Copy, PartialEq)]
enum Mark {
    Plain,
    /// the game's value, nothing asked
    Game,
    /// the game's value while another choice is wanted or ordered
    GameOld,
    /// the choice wanted (not sent yet)
    Wanted,
    /// the choice ordered, not yet in the game
    Pending,
}

const SIZE: f32 = 14.0;

fn bold(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name("bold".into()))
}

/// An option's or a choice's name in the panel's language ("jp": the Japanese Green's own words).
fn word<'a>(v: &'a Value, lang: &str) -> &'a str {
    let key = match lang {
        "en" => "en",
        "jp" => "game",
        _ => "fr",
    };
    v[key].as_str().or(v["fr"].as_str()).or(v["game"].as_str()).unwrap_or("?")
}

/// A small box with a word, sized from its text (like the window's toggles), drawn by its mark.
fn chip(ui: &mut egui::Ui, text: &str, mark: Mark, tip: &str) -> egui::Response {
    let font = mono(12.5);
    let caps = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), font.clone(), Color32::WHITE)).mesh_bounds;
    let h = (caps.height() + 12.0).round();
    let colour = match mark {
        Mark::Game | Mark::Wanted => Color32::BLACK,
        Mark::GameOld => col::CYAN,
        Mark::Pending => col::GOLD,
        Mark::Plain => col::GREY,
    };
    let galley = ui.painter().layout_no_wrap(text.to_string(), font, colour);
    let (rect, resp) = ui.allocate_exact_size(vec2(galley.size().x + 14.0, h), Sense::click());
    let p = ui.painter();
    match mark {
        Mark::Game => {
            p.rect_filled(rect, 4.0, col::CYAN);
        }
        Mark::Wanted => {
            p.rect_filled(rect, 4.0, col::GOLD);
        }
        Mark::GameOld => {
            p.rect(rect, 4.0, hex(0x10181c), Stroke::new(1.5, col::CYAN), StrokeKind::Inside);
        }
        Mark::Pending => {
            p.rect(rect, 4.0, hex(0x1c1a10), Stroke::new(1.5, col::GOLD), StrokeKind::Inside);
        }
        Mark::Plain => {
            let fill = if resp.hovered() { hex(0x2a2f38) } else { hex(0x161b22) };
            p.rect(rect, 4.0, fill, Stroke::new(1.0, hex(0x2a3340)), StrokeKind::Inside);
        }
    }
    // centred on the word's own ink (the line box puts words high)
    let ink = if galley.mesh_bounds.is_positive() { galley.mesh_bounds } else { caps };
    let at = pos2(rect.center().x - galley.size().x / 2.0, (rect.center().y - ink.center().y).round());
    p.galley(at, galley, colour);
    resp.on_hover_text(tip)
}

/// A plain button with a word: filled (the main action) or outlined.
fn button(ui: &mut egui::Ui, text: &str, fill: Option<Color32>, tip: &str) -> egui::Response {
    let font = if fill.is_some() { bold(SIZE) } else { mono(12.0) };
    let colour = if fill.is_some() { Color32::BLACK } else { col::GREY };
    let galley = ui.painter().layout_no_wrap(text.to_string(), font, colour);
    let pad = if fill.is_some() { vec2(18.0, 9.0) } else { vec2(12.0, 6.0) };
    let (rect, resp) = ui.allocate_exact_size(galley.size() + pad * 2.0, Sense::click());
    let p = ui.painter();
    match fill {
        Some(c) => {
            let c = if resp.hovered() { c.gamma_multiply(0.85) } else { c };
            p.rect_filled(rect.translate(vec2(0.0, 2.0)), 6.0, Color32::from_black_alpha(90));
            p.rect_filled(rect, 6.0, c);
        }
        None => {
            let fill = if resp.hovered() { hex(0x2a2f38) } else { hex(0x161b22) };
            p.rect(rect, 5.0, fill, Stroke::new(1.0, hex(0x3a4350)), StrokeKind::Inside);
        }
    }
    p.galley(rect.center() - galley.size() / 2.0, galley, colour);
    resp.on_hover_text(tip)
}

/// The order: which menu to open, each option from what to what (the game's own words), then back to what the
/// agent was doing. In the panel's language (French for "jp").
fn order_text(opts: &Value, changes: &[(&Value, usize)], lang: &str) -> String {
    let en = lang == "en";
    let menu = opts["menu"][if en { "en" } else { "fr" }].as_str().unwrap_or("START");
    let q = |s: &str| if en { format!("\"{s}\"") } else { format!("« {s} »") };
    let parts: Vec<String> = changes
        .iter()
        .map(|(it, to)| {
            // the game's word, with the panel's when they differ (VIT. TEXTE « 1 » (lente))
            let choice = |k: usize| {
                let c = &it["choices"][k];
                let own = c["game"].as_str().unwrap_or("?");
                let ours = c[if en { "en" } else { "fr" }].as_str().unwrap_or(own);
                let fold = |s: &str| s.to_lowercase().replace(['é', 'è', 'ê'], "e").replace(' ', "");
                if fold(own) == fold(ours) { q(own) } else { format!("{} ({})", q(own), ours.to_lowercase()) }
            };
            let from = it["value"].as_u64().unwrap_or(0) as usize;
            let label = it["game"].as_str().unwrap_or("?");
            if en {
                format!("{label} from {} to {}", choice(from), choice(*to))
            } else {
                format!("{label} de {} à {}", choice(from), choice(*to))
            }
        })
        .collect();
    // how the game keeps the changes: the menu's text says it when it is not B (a DS game's CONFIRMER, Sky's A, where
    // B leaves without keeping them)
    let own_keep = menu.contains("garder :") || menu.contains("keep:");
    let keep = match (en, own_keep) {
        (true, true) => "as given in the brackets",
        (true, false) => "B; it may ask to confirm",
        (false, true) => "comme indiqué entre parenthèses",
        (false, false) => "B ; il peut demander de confirmer",
    };
    if en {
        format!(
            "Change the game's options: open its options menu ({menu}) and set {}. Then leave that menu so the game keeps them \
             ({keep}), and go back to what you were doing.",
            parts.join(", ")
        )
    } else {
        format!(
            "Change les options du jeu : ouvre son menu des options ({menu}) et règle {}. Quitte ensuite ce menu de façon que le \
             jeu les garde ({keep}), puis reprends ce que tu faisais.",
            parts.join(", ")
        )
    }
}

/// Draws the tab; returns the order to send when "Envoyer l'ordre" is clicked.
pub fn view(ui: &mut egui::Ui, g: &Value, lang: &str, st: &mut OptState, icon: IconOf) -> Option<String> {
    let game = g["game"].as_str().unwrap_or("");
    if st.game != game {
        // another game: its options are other ones
        *st = OptState { game: game.to_string(), ..Default::default() };
    }
    let opts = &g["options"];
    let Some(items) = opts["items"].as_array().filter(|a| !a.is_empty()) else {
        let t = tr("options du jeu illisibles pour l'instant (écran titre, ou l'émulateur démarre)", "game options not readable yet (title screen, or the emulator is starting)");
        ui.label(egui::RichText::new(t).font(mono(SIZE)).color(col::DIM));
        return None;
    };
    let value_of = |id: &str| items.iter().find(|it| it["id"].as_str() == Some(id)).and_then(|it| it["value"].as_u64()).map(|v| v as usize);
    // what the game has now is neither wanted nor pending any more
    st.wanted.retain(|id, w| value_of(id).is_some_and(|v| v != *w));
    st.sent.retain(|id, w| value_of(id).is_some_and(|v| v != *w));
    let mut send = false;
    if !st.tested && std::env::var("CLAUDE_POKEMON_SNAPSHOT").is_ok() {
        // test (snapshot mode only): OPEN=options-change changes the first option and the frame (or the last
        // option), OPEN=options-send also clicks "Envoyer l'ordre"
        st.tested = true;
        let v = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
        if v == "options-change" || v == "options-send" {
            let n = items.len();
            for (k, step) in [(0, 1), (items.iter().position(|it| it["id"] == "frame").unwrap_or(n - 1), 3)] {
                let it = &items[k];
                let count = it["choices"].as_array().map_or(1, |c| c.len()).max(1);
                let now = it["value"].as_u64().unwrap_or(0) as usize;
                st.wanted.insert(it["id"].as_str().unwrap_or("").to_string(), (now + step) % count);
            }
            st.wanted.retain(|id, w| value_of(id).is_some_and(|v| v != *w));
            send = v == "options-send";
        }
    }

    let full = ui.available_rect_before_wrap();
    let bar_h = 44.0;
    let busy = !st.wanted.is_empty() || !st.sent.is_empty();
    let content = if busy { Rect::from_min_max(full.min, pos2(full.right(), full.bottom() - bar_h)) } else { full };
    let mut child = ui.new_child(egui::UiBuilder::new().max_rect(content).layout(Layout::top_down(Align::Min)));
    let mut cancel = false;
    let mut forget = false;
    {
        let ui = &mut child;
        // where the options are in the game, and how the choices read
        let menu = opts["menu"][if lang == "en" { "en" } else { "fr" }].as_str().unwrap_or("");
        // (the way to the menu on a line of its own: some are long, a DS game's or Mystery Dungeon's)
        ui.label(egui::RichText::new(tr("Options du jeu, telles qu'il les a", "The game's options, as it has them")).font(mono(12.0)).color(col::GREY));
        ui.add(egui::Label::new(egui::RichText::new(format!("{} {menu}", tr("menu :", "menu:"))).font(mono(12.0)).color(col::DIM)).wrap())
            .on_hover_text(tr("comment le jeu ouvre ce menu (ses propres mots)", "how the game opens this menu (its own words)"));
        ui.add_space(2.0);
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 4.0;
            let tip = tr("la légende des couleurs", "what the colours mean");
            chip(ui, tr("dans le jeu", "in the game"), Mark::Game, tip);
            chip(ui, tr("voulu", "wanted"), Mark::Wanted, tip);
            chip(ui, tr("envoyé, en attente", "sent, pending"), Mark::Pending, tip);
        });
        ui.add_space(6.0);
        egui::ScrollArea::vertical().id_salt("options").auto_shrink([false, false]).show(ui, |ui| {
            let width = ui.available_width() - 10.0;
            for (row, it) in items.iter().enumerate() {
                let id = it["id"].as_str().unwrap_or("").to_string();
                let choices = it["choices"].as_array().cloned().unwrap_or_default();
                if choices.is_empty() {
                    continue;
                }
                let now = (it["value"].as_u64().unwrap_or(0) as usize).min(choices.len() - 1);
                let wanted = st.wanted.get(&id).copied();
                let pending = st.sent.get(&id).copied();
                let mark_of = |k: usize| {
                    if Some(k) == wanted {
                        Mark::Wanted
                    } else if Some(k) == pending && wanted.is_none() {
                        Mark::Pending
                    } else if k == now {
                        if wanted.is_some() || pending.is_some() { Mark::GameOld } else { Mark::Game }
                    } else {
                        Mark::Plain
                    }
                };
                // the option's name (its game words on hover), and its state at the right
                let (hr, resp) = ui.allocate_exact_size(vec2(width, crate::fonts::px(SIZE) + 10.0), Sense::hover());
                let p = ui.painter();
                if row > 0 {
                    // a thin rule between two options
                    p.line_segment([pos2(hr.left(), hr.top() - 4.0), pos2(hr.right(), hr.top() - 4.0)], Stroke::new(1.0, hex(0x1f262f)));
                }
                let name = p.text(pos2(hr.left() + 2.0, hr.center().y), Align2::LEFT_CENTER, word(it, lang), bold(SIZE), col::LIGHT);
                if lang != "jp" {
                    p.text(pos2(name.right() + 10.0, hr.center().y), Align2::LEFT_CENTER, it["game"].as_str().unwrap_or(""), mono(11.0), col::DIM);
                }
                let state = if wanted.is_some() {
                    Some((tr("modifié", "changed"), col::GOLD))
                } else if pending.is_some() {
                    Some((tr("envoyé, en attente", "sent, pending"), col::GOLD.gamma_multiply(0.7)))
                } else {
                    None
                };
                if let Some((t, c)) = state {
                    p.text(pos2(hr.right(), hr.center().y), Align2::RIGHT_CENTER, t, mono(11.0), c);
                }
                resp.on_hover_text(format!("{}{}", tr("dans le jeu : ", "in the game: "), it["game"].as_str().unwrap_or("?")));
                let mut pick: Option<usize> = None;
                let images: Vec<&str> = it["images"].as_array().map(|a| a.iter().filter_map(|v| v.as_str()).collect()).unwrap_or_default();
                if images.len() == choices.len() {
                    // the frame: ◀ its picture ▶, the one wanted (or ordered, or the game's) shown
                    let shown = wanted.or(pending).unwrap_or(now);
                    let n = choices.len();
                    let slot = vec2(112.0, 72.0);
                    ui.allocate_ui_with_layout(vec2(width, slot.y), Layout::left_to_right(Align::Center), |ui| {
                        ui.add_space(12.0);
                        ui.spacing_mut().item_spacing.x = 8.0;
                        let tip = tr("le cadre précédent / suivant", "the previous / next frame");
                        let prev = chip(ui, "◀", Mark::Plain, tip).clicked();
                        let (r, resp) = ui.allocate_exact_size(slot, Sense::click());
                        let p = ui.painter();
                        p.rect_filled(r, 6.0, hex(0x1b2129));
                        if let Some((tex, [w, h])) = icon(images[shown]) {
                            // a whole number of screen pixels per picture pixel
                            let ppp = ui.ctx().pixels_per_point();
                            let fit = ((slot.x - 12.0) * ppp / w as f32).min((slot.y - 12.0) * ppp / h as f32);
                            let k = if fit >= 1.0 { fit.floor() } else { fit };
                            let size = vec2(w as f32, h as f32) * k / ppp;
                            let min = ((r.center() - size / 2.0).to_vec2() * ppp).round() / ppp;
                            p.image(tex, Rect::from_min_size(min.to_pos2(), size), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
                        }
                        let (edge, wide) = match mark_of(shown) {
                            Mark::Wanted => (col::GOLD, 2.0),
                            Mark::Pending => (col::GOLD.gamma_multiply(0.7), 1.5),
                            _ => (col::CYAN, 1.5),
                        };
                        p.rect_stroke(r, 6.0, Stroke::new(wide, edge), StrokeKind::Inside);
                        let next = chip(ui, "▶", Mark::Plain, tip).clicked();
                        resp.on_hover_text(choices[shown]["game"].as_str().unwrap_or(""));
                        ui.vertical(|ui| {
                            let colour = if shown == now { col::CYAN } else { col::GOLD };
                            ui.label(egui::RichText::new(format!("{}  ({}/{n})", word(&choices[shown], lang), shown + 1)).font(mono(13.0)).color(colour));
                            if shown != now {
                                let t = format!("{}{}", tr("dans le jeu : ", "in the game: "), word(&choices[now], lang));
                                ui.label(egui::RichText::new(t).font(mono(11.5)).color(col::CYAN));
                            }
                        });
                        if prev {
                            pick = Some((shown + n - 1) % n);
                        }
                        if next {
                            pick = Some((shown + 1) % n);
                        }
                    });
                } else {
                    ui.horizontal_wrapped(|ui| {
                        ui.add_space(12.0);
                        ui.spacing_mut().item_spacing = vec2(4.0, 4.0);
                        for (k, c) in choices.iter().enumerate() {
                            let tip = format!("{}{}", tr("dans le jeu : ", "in the game: "), c["game"].as_str().unwrap_or("?"));
                            if chip(ui, word(c, lang), mark_of(k), &tip).clicked() {
                                pick = Some(k);
                            }
                        }
                    });
                }
                if let Some(k) = pick {
                    // the game's own value: nothing to change (nor to wait for); else this one is wanted, ordered or not
                    st.sent.remove(&id);
                    if k == now {
                        st.wanted.remove(&id);
                    } else {
                        st.wanted.insert(id.clone(), k);
                    }
                }
                ui.add_space(9.0);
            }
        });
    }

    if busy {
        // the bottom right: "Envoyer l'ordre" and a small "Annuler" while something differs; the pending ones
        let bar = Rect::from_min_max(pos2(full.left(), full.bottom() - bar_h), full.max);
        let mut b = ui.new_child(egui::UiBuilder::new().max_rect(bar).layout(Layout::right_to_left(Align::Center)));
        b.painter().line_segment([bar.left_top() + vec2(0.0, 2.0), bar.right_top() + vec2(0.0, 2.0)], Stroke::new(1.0, hex(0x2a3340)));
        b.add_space(6.0);
        b.spacing_mut().item_spacing.x = 8.0;
        if !st.wanted.is_empty() {
            let tip = tr(
                "l'agent s'interrompt et règle ces options dans le menu du jeu, puis reprend",
                "the agent stops, sets these options in the game's menu, then goes on",
            );
            if button(&mut b, tr("Envoyer l'ordre", "Send the order"), Some(col::GOLD), tip).clicked() {
                send = true;
            }
            if button(&mut b, tr("Annuler", "Cancel"), None, tr("oublier ces changements", "forget these changes")).clicked() {
                cancel = true;
            }
        } else if button(&mut b, tr("Oublier", "Forget"), None, tr("ne plus attendre ces options", "stop waiting for these options")).clicked() {
            forget = true;
        }
        if !st.sent.is_empty() {
            let t = tr("ordre envoyé : en attente du jeu", "order sent: waiting for the game");
            b.label(egui::RichText::new(t).font(mono(11.5)).color(col::GOLD.gamma_multiply(0.7)));
        }
    }
    if cancel {
        st.wanted.clear();
    }
    if forget {
        st.sent.clear();
    }
    if send && !st.wanted.is_empty() {
        let changes: Vec<(&Value, usize)> = items
            .iter()
            .filter_map(|it| st.wanted.get(it["id"].as_str().unwrap_or("")).map(|&w| (it, w)))
            .collect();
        let order = order_text(opts, &changes, lang);
        // sent once: kept as pending until the game has them
        let wanted = std::mem::take(&mut st.wanted);
        st.sent.extend(wanted);
        return Some(order);
    }
    None
}
