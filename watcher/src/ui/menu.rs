//! The games menu (at launch and on F8): box art, save pictures, the Modèle / Effort and Relectures tabs.

use super::*;

/// A day and hour from their parts (year, month, day as digits, "21:38"): 16/11/2026 21:38, 16 Nov 2026 21:38.
fn date_text(y: &str, m: &str, d: &str, hm: &str) -> String {
    if !en() {
        return format!("{d}/{m}/{y} {hm}");
    }
    const MONTHS: [&str; 12] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    let month = m.parse::<usize>().ok().and_then(|k| MONTHS.get(k.wrapping_sub(1))).copied().unwrap_or(m);
    format!("{} {month} {y} {hm}", d.trim_start_matches('0'))
}

impl App {
    pub(super) fn open_menu(&mut self) {
        if self.menu.is_none() {
            let items = sys::games_menu();
            let current = sys::current_game();
            let hl = items.iter().position(|g| g["name"] == current.as_str()).unwrap_or(0);
            crate::worker::remember_titles(&items);
            self.menu = Some(Menu::new(items, hl, false));
            sys::fetch_covers(); // a ROM added since the launch
        }
    }

    /// Plays a game's recording again (menu tab "Relectures").
    pub(super) fn start_replay(&mut self, name: String) {
        self.menu = None;
        self.worker.start_replay(name, !self.picked);
    }

    /// Leaves the replay: back to the game being played, or to the first menu when none was chosen yet.
    pub(super) fn leave_replay(&mut self) {
        self.worker.stop_replay(None);
        if !self.picked {
            let items = sys::games_menu();
            let current = sys::current_game();
            let hl = items.iter().position(|g| g["name"] == current.as_str()).unwrap_or(0);
            self.menu = Some(Menu::new(items, hl, true));
        }
    }

    pub(super) fn pick(&mut self, name: String) {
        let first = self.menu.take().map(|m| m.first).unwrap_or(false);
        self.picked = true;
        if self.worker.replaying() {
            // a game chosen while a recording plays: the replay stops, that game starts
            if self.snapshot.is_none() {
                self.worker.st.lock().unwrap().set("auto", json!(true));
            }
            self.worker.stop_replay(Some(name));
            return;
        }
        // a game launched from the menu is played: auto mode on (never in the snapshot test: no agent step there)
        if self.snapshot.is_none() {
            self.worker.st.lock().unwrap().set("auto", json!(true));
        }
        if first {
            self.worker.first_game(name);
        } else if name != sys::current_game() {
            self.worker.switch_game(name);
        }
    }

    /// The box art of the menu's ROMs: (re)loaded when a file appears or changes (the background job adds them).
    pub(super) fn refresh_covers(&mut self, ctx: &egui::Context, roms: &[String]) {
        if self.covers_t.is_some_and(|t| t.elapsed().as_secs_f32() < 2.0) {
            return;
        }
        self.covers_t = Some(Instant::now());
        for rom in roms {
            let found = sys::cover_of(rom);
            let date = found.as_ref().map(|(_, m)| *m);
            if self.covers.get(rom).is_some_and(|(d, _)| *d == date) {
                continue;
            }
            let tex = found.and_then(|(path, _)| {
                let img = image::open(&path).ok()?.to_rgba8();
                // a menu card is small: no need for the whole scan in video memory
                let img = if img.height() > 400 {
                    let w = (img.width() as f32 * 400.0 / img.height() as f32).round().max(1.0) as u32;
                    image::imageops::resize(&img, w, 400, image::imageops::FilterType::Triangle)
                } else {
                    img
                };
                let size = [img.width() as usize, img.height() as usize];
                let ci = egui::ColorImage::from_rgba_unmultiplied(size, img.as_raw());
                Some((ctx.load_texture(format!("cover-{rom}"), ci, TextureOptions::LINEAR), size))
            });
            self.covers.insert(rom.clone(), (date, tex));
        }
    }

    pub(super) fn menu_view(&mut self, ctx: &egui::Context) {
        let screen = ctx.screen_rect();
        let roms: Vec<String> = self.menu.as_ref().unwrap().items.iter().map(|g| g["rom"].as_str().unwrap_or("").to_string()).collect();
        self.refresh_covers(ctx, &roms);
        // the "Modèle / Effort" tab: each list with its rows, current value and texts
        let sets = self.menu.as_ref().is_some_and(|m| m.tab).then(|| SET_PICKS.map(|p| (p, self.picker_rows(p), self.picker_current(p), self.picker_text(p))));
        let now = {
            let st = self.worker.st.lock().unwrap();
            (st.str("model"), st.str("effort"))
        };
        let now = format!("{} · effort {}", self.worker.model_label(&now.0), now.1);
        let mut out = MenuOut::default();
        let bubble_test = self.snapshot.is_some() && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("bubble");
        egui::Area::new(egui::Id::new("menu-shade")).order(egui::Order::Foreground).fixed_pos(screen.min).show(ctx, |ui| {
            let (r, _) = ui.allocate_exact_size(screen.size(), Sense::click());
            ui.painter().rect_filled(r, 0.0, Color32::from_black_alpha(215));
        });
        let covers = &self.covers;
        let menu = self.menu.as_mut().unwrap();
        let n = menu.items.len().max(1);
        let (card_w, card_h, gap) = (236.0_f32, 392.0_f32, 14.0_f32);
        let cols = (((screen.width() * 0.94 - 40.0 + gap) / (card_w + gap)).floor() as usize).clamp(1, n);
        menu.cols = cols;
        let width = cols as f32 * (card_w + gap) - gap;
        let f = MenuFrame { covers, sets: &sets, now: &now, screen, width, cols, card_w, card_h, gap, bubble_test };
        egui::Area::new(egui::Id::new("menu")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x0f1216)).stroke(Stroke::new(2.0, hex(0xc9a227))).corner_radius(12).inner_margin(Margin::same(20)).show(ui, |ui| {
                menu_panel(ui, menu, &f, &mut out);
            });
        });
        let MenuOut { choice, flip, flip_rep, rep_pick, hovered, picked, orders_of, close } = out;
        if let Some((p, k)) = choice {
            self.choose(p, k);
        }
        if flip {
            if let Some(m) = &mut self.menu {
                m.tab = !m.tab;
                m.replays = false;
                m.set_hl = None;
            }
        }
        if flip_rep {
            if let Some(m) = &mut self.menu {
                m.replays = !m.replays;
                m.tab = false;
            }
        }
        // the bubble: the screen at the hovered game's last save point; it follows the mouse, fades in and out
        let want = hovered.and_then(|(k, p)| {
            let g = &self.menu.as_ref()?.items[k];
            let shot = g["shot"].as_str()?.to_string();
            let r = &g["resume"];
            let caption = match r.as_object() {
                Some(_) => format!("{} · {}", r["player"].as_str().unwrap_or(""), r["map"].as_str().unwrap_or("")),
                None => String::new(),
            };
            Some((shot, caption, p))
        });
        let t = ctx.animate_bool_with_time(egui::Id::new("menu-bubble"), want.is_some(), 0.16);
        let at = match want {
            Some((shot, caption, p)) => {
                self.bubble = Some((shot, caption));
                Some(p)
            }
            None => ctx.pointer_latest_pos(),
        };
        if let (true, Some((shot, caption)), Some(p)) = (t > 0.0, self.bubble.clone(), at) {
            if let Some((tex, [w, h])) = self.shot_tex(ctx, &shot) {
                // whole pixels: x2 for a GBA screen, x3 for a Game Boy one; grows a little as it appears
                let k = if w >= 240 { 2.0 } else { 3.0 } * (0.88 + 0.12 * t);
                let pic = vec2(w as f32 * k, h as f32 * k);
                let cap_h = if caption.is_empty() { 0.0 } else { 24.0 };
                let size = pic + vec2(16.0, 16.0 + cap_h);
                // under the pointer to the right; flipped when it would leave the window
                let mut min = p + vec2(22.0, 22.0);
                if min.x + size.x > screen.right() - 8.0 {
                    min.x = p.x - 22.0 - size.x;
                }
                if min.y + size.y > screen.bottom() - 8.0 {
                    min.y = p.y - 22.0 - size.y;
                }
                let r = Rect::from_min_size(pos2(min.x.max(8.0), min.y.max(8.0)), size);
                let a = |c: Color32| Color32::from_rgba_unmultiplied(c.r(), c.g(), c.b(), (255.0 * t) as u8);
                let p = ctx.layer_painter(egui::LayerId::new(egui::Order::Debug, egui::Id::new("menu-bubble")));
                p.rect_filled(r.translate(vec2(0.0, 4.0)).expand(2.0), 12.0, Color32::from_black_alpha((110.0 * t) as u8));
                p.rect_filled(r, 10.0, a(hex(0x0f1216)));
                p.rect_stroke(r, 10.0, Stroke::new(2.0, a(col::GOLD)), StrokeKind::Inside);
                let img = Rect::from_min_size(r.min + vec2(8.0, 8.0), pic);
                p.image(tex, img, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::from_white_alpha((255.0 * t) as u8));
                if !caption.is_empty() {
                    p.text(pos2(r.center().x, img.bottom() + 4.0 + cap_h / 2.0), Align2::CENTER_CENTER, caption, FontId::new(14.0, FontFamily::Proportional), a(col::LIGHT));
                }
            }
        }
        if let Some(name) = rep_pick {
            self.start_replay(name);
            return;
        }
        if let Some((game, title)) = orders_of {
            self.open_orders_editor(&game, &title);
            return;
        }
        if let Some(name) = picked {
            self.pick(name);
        } else if close {
            self.menu = None;
        }
    }

    /// The picture of a game's last save point (states\<game>\resume.webp), loaded again when the file changes.
    pub(super) fn shot_tex(&mut self, ctx: &egui::Context, path: &str) -> Option<(TextureId, [usize; 2])> {
        let date = std::fs::metadata(path).ok().and_then(|m| m.modified().ok());
        if self.shots.get(path).is_none_or(|(d, _)| *d != date) {
            let tex = image::open(path).ok().map(|i| i.to_rgba8()).map(|img| {
                let size = [img.width() as usize, img.height() as usize];
                let ci = egui::ColorImage::from_rgba_unmultiplied(size, img.as_raw());
                (ctx.load_texture(format!("save-{path}"), ci, TextureOptions::NEAREST), size)
            });
            self.shots.insert(path.to_string(), (date, tex));
        }
        self.shots.get(path).and_then(|(_, t)| t.as_ref()).map(|(t, s)| (t.id(), *s))
    }
}

/// One list of the "Modèle / Effort" tab: what it sets, its rows (value, label, note), the current value, its title
/// and help line.
type SetList = (Pick, Vec<(String, String, String)>, String, (&'static str, &'static str));

/// The games menu's box this frame: what its tabs show, and the cards' grid.
#[derive(Clone, Copy)]
struct MenuFrame<'a> {
    covers: &'a HashMap<String, (Option<std::time::SystemTime>, Option<(TextureHandle, [usize; 2])>)>,
    /// the "Modèle / Effort" tab's two lists (None: another tab)
    sets: &'a Option<[SetList; 2]>,
    /// the model and effort in use, written next to that tab
    now: &'a str,
    screen: Rect,
    width: f32,
    cols: usize,
    card_w: f32,
    card_h: f32,
    gap: f32,
    /// test: the bubble of the highlighted card, without the mouse
    bubble_test: bool,
}

/// What the games menu's box asks for this frame (acted on once it is drawn).
#[derive(Default)]
struct MenuOut {
    choice: Option<(Pick, usize)>,
    flip: bool,
    flip_rep: bool,
    rep_pick: Option<String>,
    /// the card under the mouse (its save picture is shown in a bubble)
    hovered: Option<(usize, egui::Pos2)>,
    picked: Option<String>,
    orders_of: Option<(String, String)>,
    close: bool,
}

/// The "Modèle / Effort" lists being drawn: the highlighted row of each, the row under the mouse, the row clicked.
struct SetsDraw<'a> {
    hl: [usize; 2],
    hover: Option<(usize, usize)>,
    choice: &'a mut Option<(Pick, usize)>,
}

/// The games menu's box: its title, tabs and close cross, then the tab shown (the lists, the replays or the cards).
fn menu_panel(ui: &mut egui::Ui, menu: &mut Menu, f: &MenuFrame<'_>, out: &mut MenuOut) {
    let MenuFrame { sets, now, screen, width, cols, card_h, gap, .. } = *f;
    ui.set_width(width);
    let title = ui.vertical_centered(|ui| {
        ui.label(RichText::new("Claude-Watcheur").font(FontId::new(24.0, FontFamily::Name("bold".into()))).color(col::CLAUDE));
    }).response.rect;
    // a red cross at the top right: back to the game being played (none at start: no cross)
    if !menu.first {
        out.close = close_cross(ui, title, "menu-close");
    }
    // a tab at the top left: the model and effort lists, then back to the games
    let (label, tip) = if menu.tab {
        (tr("Choisir un jeu", "Pick a game"), tr("revenir aux jeux (Tab)", "back to the games (Tab)"))
    } else {
        (tr("Modèle / Effort", "Model / Effort"), tr("choisir le modèle et l'effort de Claude (Tab)", "pick Claude's model and effort (Tab)"))
    };
    let (hit, tab) = tab_button(ui, title, label, tip, None);
    out.flip = hit;
    if !menu.tab && width >= 900.0 {
        ui.painter().text(pos2(tab.right() + 12.0, tab.center().y), Align2::LEFT_CENTER, now, mono(13.0), col::DIM);
    }
    // a tab at the top right (left of the close cross): the recorded games, then back to the games
    let recs: Vec<Value> = menu.items.iter().filter(|g| g["replay"].is_object()).cloned().collect();
    let (label, tip) = if menu.replays {
        (tr("Choisir un jeu", "Pick a game"), tr("revenir aux jeux", "back to the games"))
    } else {
        (tr("Relectures", "Replays"), tr("revoir une partie enregistrée, du premier écran au dernier", "watch a recorded game again, from its first screen to its last"))
    };
    let right = ui.max_rect().right() - if menu.first { 0.0 } else { 40.0 };
    let (hit, tab) = tab_button(ui, title, label, tip, Some(right));
    out.flip_rep = hit;
    if !menu.replays && width >= 900.0 {
        let t = match recs.len() {
            0 => tr("aucune partie enregistrée", "no recorded game").to_string(),
            1 => tr("1 partie enregistrée", "1 recorded game").to_string(),
            n => trf!("{n} parties enregistrées", "{n} recorded games"),
        };
        ui.painter().text(pos2(tab.left() - 12.0, tab.center().y), Align2::RIGHT_CENTER, t, mono(13.0), col::DIM);
    }
    ui.add_space(12.0);
    let rows = menu.items.len().div_ceil(cols);
    // many games: the cards scroll (mouse wheel, or the arrows past the edge)
    let max_h = (screen.height() - 140.0).max(card_h + 20.0);
    let need = rows as f32 * (card_h + gap);
    if let Some(sets) = sets {
        menu_sets(ui, menu, sets, max_h, need, width, &mut out.choice);
    } else if menu.replays {
        let body_h = max_h.min(need.max(640.0));
        ui.allocate_ui_with_layout(vec2(width, body_h), egui::Layout::top_down(egui::Align::Min), |ui| {
            menu_replays(ui, menu, &recs, width, body_h, &mut out.rep_pick);
        });
    } else {
        egui::ScrollArea::vertical()
            .id_salt("menu-cards")
            .max_height(max_h)
            .min_scrolled_height(max_h.min(need))
            .auto_shrink([false, true])
            .show(ui, |ui| menu_cards(ui, menu, f, rows, out));
    }
}

/// The "Modèle / Effort" tab: the model and effort lists side by side (a click, or the arrows then Enter), and the
/// help line under them.
fn menu_sets(ui: &mut egui::Ui, menu: &mut Menu, sets: &[SetList; 2], max_h: f32, need: f32, width: f32, choice: &mut Option<(Pick, usize)>) {
    // the same height as the cards (the box does not jump), at least enough for the model list
    // (less the help line under the lists)
    let body_h = max_h.min(need.max(640.0)) - 30.0;
    let gutter = 28.0;
    let cw = (width - gutter) / 2.0;
    let hl = *menu.set_hl.get_or_insert([0, 1].map(|c| sets[c].1.iter().position(|r| r.0 == sets[c].2).unwrap_or(0)));
    let mut d = SetsDraw { hl, hover: None, choice };
    ui.horizontal_top(|ui| {
        ui.spacing_mut().item_spacing.x = gutter;
        for (c, set) in sets.iter().enumerate() {
            ui.allocate_ui_with_layout(vec2(cw, body_h), egui::Layout::top_down(egui::Align::Min), |ui| {
                set_column(ui, menu, c, set, vec2(cw, body_h), &mut d);
            });
        }
    });
    // (the mouse only takes the highlight when it moves: a resting pointer leaves the arrows alone)
    if let Some((c, k)) = d.hover.filter(|_| ui.input(|i| i.pointer.delta() != egui::Vec2::ZERO)) {
        menu.col = c;
        if let Some(hl) = &mut menu.set_hl {
            hl[c] = k;
        }
    }
    ui.add_space(8.0);
    ui.vertical_centered(|ui| {
        ui.label(
            RichText::new(tr(
                "Un clic, ou ↑ ↓ puis Entrée · ← → passe d'une liste à l'autre · Tab ou Échap : retour aux jeux · le choix vaut dès la prochaine étape",
                "A click, or ↑ ↓ then Enter · ← → goes from one list to the other · Tab or Esc: back to the games · the choice counts from the next step",
            ))
                .font(FontId::new(13.0, FontFamily::Proportional))
                .color(col::DIM),
        );
    });
}

/// One list of the "Modèle / Effort" tab (column `c`, `size` its box): its title, help line and rows.
fn set_column(ui: &mut egui::Ui, menu: &mut Menu, c: usize, set: &SetList, size: egui::Vec2, d: &mut SetsDraw<'_>) {
    let (_, _, _, (head, help)) = set;
    ui.set_width(size.x);
    ui.set_min_height(size.y);
    let on = menu.col.min(1) == c;
    let head = head.split(" (F").next().unwrap_or(head);
    ui.label(RichText::new(head).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(if on { col::MAG } else { col::LIGHT }));
    ui.label(RichText::new(*help).font(FontId::new(14.0, FontFamily::Proportional)).color(col::GREY));
    ui.add_space(8.0);
    egui::ScrollArea::vertical()
        .id_salt(("menu-set", c))
        .max_height(ui.available_height())
        .auto_shrink([false, false])
        .show(ui, |ui| set_rows(ui, menu, c, on, set, d));
}

/// The rows of a "Modèle / Effort" list: the highlighted one brought into view once it moves there, the one under
/// the mouse and the one clicked kept in `d`.
fn set_rows(ui: &mut egui::Ui, menu: &mut Menu, c: usize, on: bool, set: &SetList, d: &mut SetsDraw<'_>) {
    let (p, rows, cur, _) = set;
    for (k, (value, label, note)) in rows.iter().enumerate() {
        let lit = on && k == d.hl[c];
        let resp = choice_row(ui, label, note, value == cur, lit);
        if lit && menu.set_seen != Some((c, k)) {
            menu.set_seen = Some((c, k));
            if !resp.hovered() {
                ui.scroll_to_rect(resp.rect, None);
            }
        }
        if resp.hovered() {
            d.hover = Some((c, k));
        }
        if resp.clicked() {
            *d.choice = Some((*p, k));
        }
    }
}

/// The "Relectures" tab (a box `width` × `body_h`): the recorded games, one row each (a click plays one again).
fn menu_replays(ui: &mut egui::Ui, menu: &mut Menu, recs: &[Value], width: f32, body_h: f32, rep_pick: &mut Option<String>) {
    ui.set_width(width);
    ui.set_min_height(body_h);
    ui.label(RichText::new(tr("Parties enregistrées", "Recorded games")).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(col::GOLD));
    ui.label(
        RichText::new(tr(
            "Chaque nouvelle partie est enregistrée dès son premier écran : les touches à l'image près, les sauvegardes rechargées, \
             les pensées et messages de Claude, tes ordres. Elle se rejoue ici à l'identique dans l'émulateur. \
             Entrée ou un clic pour la lancer ; pendant la relecture : F2 pause / lecture, F9 vitesse, F3 quitter.",
            "Every new game is recorded from its first screen: the buttons to the frame, the saves loaded, \
             Claude's thoughts and messages, your orders. It plays again here exactly as it went, in the emulator. \
             Enter or a click to start it; during the replay: F2 pause / play, F9 speed, F3 leave.",
        ))
        .font(FontId::new(14.0, FontFamily::Proportional))
        .color(col::GREY),
    );
    ui.add_space(8.0);
    if recs.is_empty() {
        ui.label(
            RichText::new(tr(
                "Rien pour l'instant : l'enregistrement démarre avec chaque nouvelle partie (une partie commencée avant ne peut pas être reprise au début).",
                "Nothing yet: recording starts with every new game (a game begun before cannot be taken back to its start).",
            ))
            .font(FontId::new(14.0, FontFamily::Proportional))
            .color(col::DIM),
        );
    }
    let moved = ui.input(|i| i.pointer.delta() != egui::Vec2::ZERO);
    egui::ScrollArea::vertical().id_salt("menu-replays").max_height(ui.available_height()).auto_shrink([false, false]).show(ui, |ui| {
        for (k, g) in recs.iter().enumerate() {
            let r = &g["replay"];
            let secs = r["frames"].as_f64().unwrap_or(0.0) / 59.7275;
            let n = r["sessions"].as_u64().unwrap_or(0);
            let (played, plural, from, to) = (fmt_t(secs), if n > 1 { "s" } else { "" }, replay_date(r, "created"), replay_date(r, "updated"));
            let note = trf!(
                "{played} de jeu · {n} session{plural} · commencée le {from} · dernière image le {to}",
                "{played} played · {n} session{plural} · begun {from} · last frame {to}"
            );
            let resp = choice_row(ui, g["title"].as_str().unwrap_or("?"), &note, false, k == menu.rep_hl);
            if resp.hovered() && moved {
                menu.rep_hl = k;
            }
            if resp.clicked() {
                *rep_pick = g["name"].as_str().map(String::from);
            }
        }
    });
}

/// A recording's date, `key` of its "replay" object: 2026-11-16 21:38:09 -> 16/11/2026 21:38 (else the text as it is).
fn replay_date(r: &Value, key: &str) -> String {
    let t = r[key].as_str().unwrap_or("");
    match (t.get(0..4), t.get(5..7), t.get(8..10), t.get(11..16)) {
        (Some(y), Some(m), Some(d), Some(hm)) => date_text(y, m, d, hm),
        _ => t.to_string(),
    }
}

/// The games' cards (the scroll area's content), `cols` to a row.
fn menu_cards(ui: &mut egui::Ui, menu: &mut Menu, f: &MenuFrame<'_>, rows: usize, out: &mut MenuOut) {
    let MenuFrame { width, cols, gap, .. } = *f;
    ui.set_width(width);
    for row in 0..rows {
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing = vec2(gap, gap);
            for k in row * cols..((row + 1) * cols).min(menu.items.len()) {
                game_card(ui, menu, k, f, out);
            }
        });
        ui.add_space(gap - 4.0);
    }
}

/// Card `k` of the games menu: its box art, "last played" badge and texts; the mouse over it, its click and its right
/// click noted in `out`.
fn game_card(ui: &mut egui::Ui, menu: &mut Menu, k: usize, f: &MenuFrame<'_>, out: &mut MenuOut) {
    let MenuFrame { covers, card_w, card_h, bubble_test, .. } = *f;
    let g = &menu.items[k];
    let ok = g["rom_ok"].as_bool().unwrap_or(false);
    let (rect, resp) = ui.allocate_exact_size(vec2(card_w, card_h), if ok { Sense::click() } else { Sense::hover() });
    if resp.hovered() && ok {
        menu.hl = k;
    }
    if let Some(p) = resp.hover_pos() {
        out.hovered = Some((k, p));
    } else if bubble_test && k == menu.hl {
        out.hovered = Some((k, rect.center())); // test: the bubble of the highlighted card
    }
    if resp.clicked() && ok {
        out.picked = g["name"].as_str().map(String::from);
    }
    if resp.secondary_clicked() || (resp.hovered() && ui.input(|i| i.pointer.secondary_clicked())) {
        // the orders kept for this game, to edit
        out.orders_of = g["name"].as_str().map(|n| (n.to_string(), g["title"].as_str().unwrap_or(n).to_string()));
    }
    let current = g["current"].as_bool().unwrap_or(false);
    let lit = k == menu.hl;
    if lit && menu.shown != Some(k) {
        menu.shown = Some(k);
        if !resp.hovered() {
            ui.scroll_to_rect(rect, None);
        }
    }
    let p = ui.painter();
    p.rect_filled(rect, 10.0, if lit { hex(0x1f2e45) } else { hex(0x161b22) });
    let edge = if lit { Stroke::new(2.0, col::GOLD) } else if current { Stroke::new(1.5, col::GREEN) } else { Stroke::new(1.0, hex(0x2c323c)) };
    p.rect_stroke(rect, 10.0, edge, StrokeKind::Inside);
    // the box art, whole, in a square slot
    let slot = Rect::from_min_size(rect.min + vec2(12.0, 12.0), vec2(card_w - 24.0, card_w - 24.0));
    p.rect_filled(slot, 6.0, hex(0x0b0d10));
    match covers.get(g["rom"].as_str().unwrap_or("")).and_then(|(_, t)| t.as_ref()).filter(|_| !plain()) {
        Some((tex, [w, h])) => {
            let k2 = (slot.width() / *w as f32).min(slot.height() / *h as f32);
            let r = Rect::from_center_size(slot.center(), vec2(*w as f32 * k2, *h as f32 * k2));
            let tint = if ok { Color32::WHITE } else { Color32::from_gray(90) };
            p.image(tex.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), tint);
        }
        None => {
            let t = if plain() {
                tr("jaquette du jeu", "box art")
            } else if ok {
                tr("jaquette en cours de recherche…", "looking for the box art…")
            } else {
                tr("pas de jaquette", "no box art")
            };
            p.text(slot.center(), Align2::CENTER_CENTER, t, FontId::new(13.0, FontFamily::Proportional), col::DIM);
        }
    }
    if current {
        let t = p.layout_no_wrap(tr("dernier joué", "last played").into(), FontId::new(12.0, FontFamily::Proportional), Color32::BLACK);
        let r = Rect::from_min_size(pos2(slot.right() - t.size().x - 16.0, slot.top() + 8.0), t.size() + vec2(10.0, 4.0));
        p.rect_filled(r, 4.0, col::GREEN);
        p.galley(r.min + vec2(5.0, 2.0), t, Color32::BLACK);
    }
    card_text(ui, g, ok, rect, slot, card_w);
}

/// A card's text under its box art (`slot`): title, ROM file, console, then where the save is (or why it cannot start).
fn card_text(ui: &egui::Ui, g: &Value, ok: bool, rect: Rect, slot: Rect, card_w: f32) {
    let x = rect.left() + 14.0;
    let tw = card_w - 28.0;
    let mut y = slot.bottom() + 10.0;
    let mut line = |text: String, font: FontId, c: Color32, rows: usize| {
        let mut j = LayoutJob::single_section(text, TextFormat { font_id: font, color: c, ..Default::default() });
        j.wrap.max_width = tw;
        j.wrap.max_rows = rows;
        let gal = ui.fonts(|f| f.layout_job(j));
        let h = gal.size().y;
        ui.painter().galley(pos2(x, y), gal, c);
        y += h + 2.0;
    };
    let small = FontId::new(13.0, FontFamily::Proportional);
    line(g["title"].as_str().unwrap_or("?").to_string(), FontId::new(18.0, FontFamily::Name("bold".into())), col::GOLD, 1);
    // the ROM's file name in rom\ (the owner's own naming)
    line(g["rom"].as_str().unwrap_or("").to_string(), mono(12.0), if ok { col::CYAN } else { col::RED }, 1);
    line(g["console"].as_str().unwrap_or("").to_string(), small.clone(), col::GREY, 1);
    if !ok {
        line(tr("ROM introuvable dans le dossier rom", "ROM not found in the rom folder").to_string(), small.clone(), col::RED, 2);
    } else if let Some(r) = g["resume"].as_object() {
        let s = |k: &str| r.get(k).and_then(Value::as_str).unwrap_or("").to_string();
        line(format!("{} · {}", s("player"), s("map")), small.clone(), col::LIGHT, 1);
        let (badges, dex) = (r.get("badges").and_then(Value::as_u64).unwrap_or(0), r.get("dex").and_then(Value::as_u64).unwrap_or(0));
        line(format!("{badges} badge(s) · Pokédex {dex}"), small.clone(), col::LIGHT, 1);
        if let Some(pt) = r.get("playtime").and_then(Value::as_array) {
            let h = pt.first().and_then(Value::as_i64).unwrap_or(0);
            let m = pt.get(1).and_then(Value::as_i64).unwrap_or(0);
            line(trf!("Temps de jeu : {h} h {m:02}", "Play time: {h}:{m:02}"), small.clone(), col::GREEN, 1);
        }
        if !s("time").is_empty() {
            // (written "16/11/2026 21:38" by the window: states\<game>\resume.json)
            let t = s("time");
            let when = match (t.get(0..2), t.get(3..5), t.get(6..10), t.get(11..16)) {
                (Some(d), Some(m), Some(y), Some(hm)) => date_text(y, m, d, hm),
                _ => t.clone(),
            };
            line(trf!("vu le {when}", "last seen {when}"), FontId::new(12.0, FontFamily::Proportional), col::DIM, 1);
        }
    } else {
        let t = if g["started"].as_bool().unwrap_or(false) { tr("partie en cours", "game in progress") } else { tr("nouvelle partie", "new game") };
        line(t.to_string(), small.clone(), col::LIGHT, 1);
    }
}
