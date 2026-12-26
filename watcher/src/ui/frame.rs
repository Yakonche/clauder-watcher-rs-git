//! The frame itself (`eframe::App`): the raw input hook and `update`, which lays out the whole window.

use super::*;

/// What `update` reads once a frame (the dashboard and the settings), for the stages that draw the window.
struct FrameData {
    header: String,
    game: Value,
    run: Option<crate::model::Run>,
    last: Option<crate::model::Last>,
    note: String,
    partial: Option<Vec<Span>>,
    model: String,
    effort: String,
    auto: bool,
    lang: String,
    st_json: Value,
    game_name: String,
    speed: i64,
    model_label: String,
    replaying: bool,
    replay: Value,
}

/// The columns' sizes this frame (the game screen's column slides between normal and grand).
struct Columns {
    total: Rect,
    team_w: f32,
    big: bool,
    size_secs: f32,
    grow: f32,
    mid_w: f32,
}

/// A bottom-bar button: (action, key, label, colour, bubble).
type KeyItem = (Act, &'static str, String, Color32, &'static str);

/// The order box's block cursor: one character cell's width, the letters' ink (from their layout), the box's font.
struct Caret<'a> {
    cell_w: f32,
    ink: Rect,
    font: &'a FontId,
}

/// What the Partie panel's bar picked this frame: the language, the tab, still or animated icons.
#[derive(Default)]
struct PartyPicks {
    lang: Option<&'static str>,
    tab: Option<PartyTab>,
    still: Option<bool>,
}

/// The game screen's column, normal or grand, in a window of size `total`.
fn mid_width(total: Rect, big: bool) -> f32 {
    if big { (total.width() * 0.42).clamp(300.0, 1700.0) } else { (total.width() * 0.24).clamp(300.0, 760.0) }
}
/// Where the game's picture (w x h console pixels) goes in a box `avail_w` x `avail_h` points: its parts, each
/// (its place in points, from the top centre of what is drawn; its part of the picture, in uv), and their size.
/// Whole multiples of the console's pixels (sharp). A DS's picture is its two screens, the top one above: two parts,
/// side by side when they are as big that way (in a wide box: no black bars beside them, and the height under them
/// left to the boxes below), one above the other otherwise.
#[derive(Clone)]
pub(crate) struct ScreenFit {
    pub parts: Vec<(Rect, Rect)>,
    pub size: egui::Vec2,
}

pub(crate) fn screen_fit(w: f32, h: f32, avail_w: f32, avail_h: f32, ppp: f32) -> ScreenFit {
    let k_of = |cw: f32, ch: f32| ((avail_w * ppp / cw).min(avail_h * ppp / ch)).floor().max(1.0);
    let uv = |y0: f32, y1: f32| Rect::from_min_max(pos2(0.0, y0), pos2(1.0, y1));
    let k = k_of(w, h);
    if w != 256.0 || h != 384.0 {
        let size = vec2(w * k / ppp, h * k / ppp);
        return ScreenFit { parts: vec![(Rect::from_min_size(pos2(-size.x / 2.0, 0.0), size), uv(0.0, 1.0))], size };
    }
    // (side by side: 6 console pixels between the screens)
    let gap = 6.0;
    let side = k_of(2.0 * w + gap, h / 2.0);
    let one = |k: f32| vec2(w * k / ppp, h / 2.0 * k / ppp);
    if side >= k {
        let (s, g) = (one(side), gap * side / ppp);
        let size = vec2(2.0 * s.x + g, s.y);
        let left = -size.x / 2.0;
        let parts = vec![(Rect::from_min_size(pos2(left, 0.0), s), uv(0.0, 0.5)), (Rect::from_min_size(pos2(left + s.x + g, 0.0), s), uv(0.5, 1.0))];
        return ScreenFit { parts, size };
    }
    let s = one(k);
    let parts = vec![(Rect::from_min_size(pos2(-s.x / 2.0, 0.0), s), uv(0.0, 0.5)), (Rect::from_min_size(pos2(-s.x / 2.0, s.y), s), uv(0.5, 1.0))];
    ScreenFit { parts, size: vec2(s.x, 2.0 * s.y) }
}

/// Between two fits of the same picture (the column sliding from one size to the other): each part from its place in
/// `a` to its place in `b`.
pub(crate) fn lerp_fit(a: &ScreenFit, b: &ScreenFit, t: f32) -> ScreenFit {
    if a.parts.len() != b.parts.len() {
        return if t < 0.5 { a.clone() } else { b.clone() };
    }
    let lerp_rect = |p: Rect, q: Rect| Rect::from_min_max(p.min.lerp(q.min, t), p.max.lerp(q.max, t));
    ScreenFit { parts: a.parts.iter().zip(&b.parts).map(|(p, q)| (lerp_rect(p.0, q.0), p.1)).collect(), size: a.size + (b.size - a.size) * t }
}

// the three columns close together: a few points between their boxes (each box has its own 2-point margin)
fn side_frame(ctx: &egui::Context, left: i8, right: i8) -> egui::Frame {
    egui::Frame::side_top_panel(&ctx.style()).inner_margin(Margin { left, right, top: 2, bottom: 2 })
}

impl eframe::App for App {
    /// A right click on selected feed text: kept away from the labels (they would drop the selection) and turned
    /// into a copy that `Grab` takes back, for the "Copier" menu.
    fn raw_input_hook(&mut self, ctx: &egui::Context, raw: &mut egui::RawInput) {
        self.snapshot_input(ctx, raw);
        // A feed selection dragged out of the window (the taskbar, the screen's edge): the system says the pointer
        // is gone, and egui would stop both the scrolling and the selection (it drops a selection whose moving
        // end it cannot place). The pointer is kept instead, just past the edge it left by, until the next
        // real mouse event: the feed goes on scrolling and the selection takes the lines in.
        if self.feed_drag {
            if let Some(p) = self.feed_pos {
                let s = ctx.screen_rect();
                let kept = if p.y >= s.bottom() - 24.0 {
                    pos2(p.x, p.y.max(s.bottom() + 40.0))
                } else if p.y <= s.top() + 24.0 {
                    pos2(p.x, p.y.min(s.top() - 40.0))
                } else {
                    p
                };
                for e in raw.events.iter_mut().filter(|e| matches!(e, egui::Event::PointerGone)) {
                    *e = egui::Event::PointerMoved(kept);
                }
            }
        }
        self.snapshot_drags(ctx, raw);
        if self.overlay() || self.lightbox.is_some() {
            return;
        }
        // the feed's "select all": Ctrl+A after a click in the feed (the order box keeps the keyboard, so egui would
        // give it the key); the whole feed is then highlighted, and Ctrl+C or the right click copy all of it
        for e in &raw.events {
            if let egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed: true, .. } = e {
                self.feed_focus = self.feed_rect.contains(*pos);
                self.feed_all = false;
            }
        }
        if raw.events.iter().any(|e| matches!(e, egui::Event::Text(_) | egui::Event::Paste(_))) {
            self.feed_focus = false; // typing: the order box's, Ctrl+A included
        }
        let ctrl_a = |e: &egui::Event| matches!(e, egui::Event::Key { key: Key::A, pressed: true, modifiers, .. } if modifiers.command);
        if self.feed_focus && raw.events.iter().any(ctrl_a) {
            raw.events.retain(|e| !ctrl_a(e));
            self.feed_all = true;
        }
        if self.feed_all {
            if raw.events.iter().any(|e| matches!(e, egui::Event::Key { key: Key::Escape, pressed: true, .. })) {
                self.feed_all = false;
            } else if raw.events.iter().any(|e| matches!(e, egui::Event::Copy)) {
                raw.events.retain(|e| !matches!(e, egui::Event::Copy));
                ctx.copy_text(self.feed_text());
            }
        }
        let press = raw.events.iter().find_map(|e| match e {
            egui::Event::PointerButton { pos, button: egui::PointerButton::Secondary, pressed: true, .. } => Some(*pos),
            _ => None,
        });
        let Some(pos) = press else { return };
        if !self.feed_rect.contains(pos) || self.shot_rects.iter().any(|r| r.contains(pos)) {
            return;
        }
        if self.feed_all {
            raw.events.retain(|e| !matches!(e, egui::Event::PointerButton { button: egui::PointerButton::Secondary, .. }));
            self.copy_menu = Some((pos, Some(self.feed_text())));
            return;
        }
        if !egui::text_selection::LabelSelectionState::load(ctx).has_selection() {
            return;
        }
        raw.events.retain(|e| !matches!(e, egui::Event::PointerButton { button: egui::PointerButton::Secondary, .. }));
        raw.events.push(egui::Event::Copy);
        *self.grab.lock().unwrap() = Grab { armed: true, text: None };
        self.copy_menu = Some((pos, None));
    }

    fn update(&mut self, ctx: &egui::Context, frame: &mut eframe::Frame) {
        if self.hwnd == 0 {
            self.hwnd = crate::shots::hwnd(frame);
        }
        self.pad_keys(ctx);
        self.keys(ctx);
        self.poll_pad(ctx);
        self.update_screen(ctx);
        self.pull_feed(ctx);
        ctx.request_repaint(); // the game screen: every frame of the monitor
        self.snapshot_step(ctx);

        let mut fd = self.frame_data();
        self.update_title(ctx);
        self.header_panel(ctx, &fd);
        self.key_bar(ctx, &fd);
        self.order_panel(ctx, &fd);
        let cols = self.columns(ctx, &fd);
        self.team_panel(ctx, &fd, &cols);
        self.mid_column(ctx, &fd, &cols);
        self.solo_screen(ctx, &cols);
        let partial = fd.partial.take();
        self.feed_panel(ctx, &fd, partial);
        self.overlays(ctx);
    }
}

impl App {
    /// What the frame's stages read: the dashboard and the settings, copied once.
    fn frame_data(&self) -> FrameData {
        let (header, game, run, last, note, partial) = {
            let d = self.dash.lock().unwrap();
            (d.fps_text.clone(), d.game.clone(), d.run.clone(), d.last.clone(), d.note.clone(), d.partial.as_ref().map(|(v, _)| v.clone()))
        };
        let (model, effort, auto, lang, st_json) = {
            let st = self.worker.st.lock().unwrap();
            (st.str("model"), st.str("effort"), st.flag("auto"), st.str("lang"), st.0.clone())
        };
        // Japanese only for the Japanese Green (another game shows the French panel)
        let game_name = game["game"].as_str().unwrap_or("").to_string();
        let lang = if lang == "jp" && game_name != "green" { "fr".to_string() } else { lang };
        let speed = self.worker.speed();
        let model_label = self.worker.model_label(&model);
        let replaying = self.worker.replaying();
        let replay = game["replay"].clone();
        FrameData { header, game, run, last, note, partial, model, effort, auto, lang, st_json, game_name, speed, model_label, replaying, replay }
    }

    /// The window's title, sent again when it changes.
    fn update_title(&mut self, ctx: &egui::Context) {
        let title = self.window_title();
        if title != self.win_title {
            ctx.send_viewport_cmd(egui::ViewportCommand::Title(title.clone()));
            self.win_title = title;
        }
    }

    /// The header: fps, volume, speed, the agent's or the replay's state, the clock.
    fn header_panel(&mut self, ctx: &egui::Context, fd: &FrameData) {
        // --- header ------------------------------------------------------------------------------
        egui::TopBottomPanel::top("head").show_separator_line(false).show(ctx, |ui| {
            // not selectable: a feed selection dragged up past the feed would take the header in
            ui.style_mut().interaction.selectable_labels = false;
            ui.horizontal(|ui| self.header_row(ui, fd));
        });
    }

    /// The header's line (see `header_panel`).
    fn header_row(&self, ui: &mut egui::Ui, fd: &FrameData) {
        let FrameData { header, game, run, replay, .. } = fd;
        let (speed, auto, replaying) = (fd.speed, fd.auto, fd.replaying);
        let b = |t: &str, c| RichText::new(t).font(mono(15.0)).color(c);
        ui.label(b(&header, hex(0x88c070)));
        ui.add_space(12.0);
        let mut vol = self.worker.volume();
        let vol_tip = tr("volume du jeu (F7 : couper / remettre)", "game volume (F7: mute / unmute)");
        ui.label(b("♪", if vol > 0 { col::BLUE } else { col::DIM })).on_hover_text(vol_tip);
        ui.spacing_mut().slider_width = 110.0;
        let r = ui.add(egui::Slider::new(&mut vol, 0..=100).show_value(false)).on_hover_text(vol_tip);
        if r.changed() {
            self.worker.set_volume(vol);
        }
        ui.label(b(&if vol > 0 { trf!("{vol} %", "{vol}%") } else { tr("muet", "muted").to_string() }, if vol > 0 { col::BLUE } else { col::DIM }));
        if let Some(err) = game["sound_error"].as_str().filter(|e| !e.is_empty() && vol > 0) {
            ui.label(b(tr("(indisponible)", "(unavailable)"), col::RED)).on_hover_text(err);
        }
        ui.label(b(&if speed > 1 { trf!("» x{speed} en commande", "» x{speed} on commands") } else { "▶ x1".to_string() }, if speed > 1 { col::YELLOW } else { col::DIM }));
        ui.add_space(12.0);
        if replaying {
            // a recording plays: where it is, out of how long
            let f = |k: &str| replay[k].as_f64().unwrap_or(0.0);
            let state = if replay["ended"].as_bool().unwrap_or(false) {
                tr("terminée", "ended").to_string()
            } else if replay["paused"].as_bool().unwrap_or(false) {
                tr("en pause", "paused").to_string()
            } else {
                match replay["speed"].as_i64().unwrap_or(1) {
                    0 => tr("vitesse max", "max speed").to_string(),
                    n => format!("x{n}"),
                }
            };
            ui.label(b(tr(" RELECTURE ", " REPLAY "), Color32::BLACK).background_color(col::GOLD).strong());
            ui.label(b(
                &format!("{} / {} · session {} / {} · {state}", fmt_t(f("frame") / 59.7275), fmt_t(f("total") / 59.7275), f("session").min(f("sessions")), f("sessions")),
                col::GOLD,
            ));
        } else if run.is_some() {
            ui.label(b(tr("● agent en cours", "● agent at work"), col::GREEN));
        } else {
            ui.label(b(tr("● en attente", "● waiting"), col::DIM));
        }
        if auto && !replaying {
            ui.label(b(" AUTO ", Color32::BLACK).background_color(col::GREEN).strong());
        }
        if self.worker.pad_mode() {
            let t = match self.worker.pad_countdown() {
                Some(s) => trf!(" manette · reprise dans {s} s ", " controller · agent back in {s} s "),
                None => tr(" manette ", " controller ").to_string(),
            };
            ui.label(b(&t, Color32::BLACK).background_color(col::YELLOW).strong());
        }
        ui.label(b(&chrono::Local::now().format("%H:%M:%S").to_string(), col::DIM));
    }

    /// The bottom bar: a button per key, for the mouse.
    fn key_bar(&mut self, ctx: &egui::Context, fd: &FrameData) {
        // --- bottom: key help, then the order box ------------------------------------------------
        let mut clicked: Option<Act> = None;
        egui::TopBottomPanel::bottom("help").show_separator_line(false).show(ctx, |ui| {
            ui.add_space(2.0);
            clicked = ui.horizontal_wrapped(|ui| self.key_bar_row(ui, fd)).inner;
        });
        if let Some(a) = clicked {
            self.act(ctx, a);
        }
    }

    /// The bottom bar's buttons (see `key_bar`): the one clicked, if any (the last one).
    fn key_bar_row(&self, ui: &mut egui::Ui, fd: &FrameData) -> Option<Act> {
        ui.spacing_mut().item_spacing = vec2(4.0, 4.0);
        let items = self.key_items(fd);
        let mut clicked: Option<Act> = None;
        for (a, key, label, c, tip) in items {
            let mut j = LayoutJob::default();
            let f = TextFormat { font_id: mono(13.0), color: hex(0x7a7a7a), ..Default::default() };
            if !key.is_empty() {
                j.append(key, 0.0, f.clone());
                j.append(" ", 0.0, f.clone());
            }
            j.append(&label, 0.0, TextFormat { color: c, ..f });
            if key_button(ui, j, hex(0x161b22), hex(0x2c323c)).on_hover_text(tip).clicked() {
                clicked = Some(a);
            }
        }
        clicked
    }

    /// The bottom bar's buttons: (action, key, label, colour, bubble), with the palette's for a Game Boy game and
    /// the replay's own during a replay.
    fn key_items(&self, fd: &FrameData) -> Vec<KeyItem> {
        let FrameData { game, run, effort, lang, st_json, game_name, model_label, replay, .. } = fd;
        let (speed, auto, replaying) = (fd.speed, fd.auto, fd.replaying);
        let vol = self.worker.volume();
        let pad_secs = self.worker.pad_resume_secs();
        let explain = match st_json["explain"].as_str().unwrap_or("off") {
            "jp" if game_name != "green" => "fr".to_string(),
            e => e.to_string(),
        };
        let on_off = |on: bool| if on { col::GREEN } else { col::LIGHT };
        let explained = match explain.as_str() {
            "fr" => "FR",
            "en" => "EN",
            "jp" => "JP",
            _ => "off",
        };
        let state = if auto { "ON" } else { "off" };
        let mut items: Vec<KeyItem> = vec![
            (Act::Editor, "F1", "instructions".into(), col::BLUE, tr("modifier les instructions données aux agents", "edit the instructions given to the agents")),
            (Act::Auto, "F2", format!("auto {state}"), on_off(auto), tr("mode auto : Claude enchaîne les étapes tout seul", "auto mode: Claude runs step after step on its own")),
            (Act::Stop, "F3", "stop".into(), if run.is_some() { col::RED } else { col::DIM }, tr("arrêter l'étape en cours (coupe aussi le mode auto)", "stop the running step (turns auto mode off too)")),
            (Act::Model, "F4", model_label.clone(), col::MAG, tr("choisir le modèle (ceux de ton compte), pour la prochaine étape", "pick the model (your account's), for the next step")),
            (Act::Effort, "F5", format!("effort {effort}"), col::MAG, tr("choisir l'effort de réflexion, pour la prochaine étape", "pick the thinking effort, for the next step")),
            (Act::Palette, "F6", tr("affichage", "display").into(), col::LIGHT, tr("filtre de l'écran : net, lissé, grille LCD, lignes, couleurs d'époque", "screen filter: sharp, smooth, LCD grid, scanlines, period colours")),
            (Act::Sound, "F7", if vol > 0 { trf!("son {vol} %", "sound {vol}%") } else { tr("son muet", "sound muted").into() }, on_off(vol > 0),
             tr("couper / remettre le son (le curseur en haut règle le volume)", "mute / unmute (the slider at the top sets the volume)")),
            (Act::Games, "F8", tr("jeux", "games").into(), col::GOLD, tr("changer de jeu (la partie en cours est sauvegardée)", "switch game (the current game is saved)")),
            (Act::Speed, "F9", trf!("vitesse x{speed}", "speed x{speed}"), if speed > 1 { col::YELLOW } else { col::LIGHT },
             tr("choisir la vitesse des commandes de Claude (x1 à x5) ; quand il réfléchit, le jeu reste à x1", "pick the speed of Claude's commands (x1 to x5); while it thinks, the game stays at x1")),
            (Act::Lang, "F10", trf!("langue {}", "language {}", lang.to_uppercase()), col::LIGHT,
             tr("langue de la fenêtre et du panneau Partie (lieu, Pokémon, attaques, talents…)", "language of the window and of the Game panel (place, Pokémon, moves, abilities…)")),
            (Act::Fullscreen, "F11", tr("plein écran", "full screen").into(), col::LIGHT, tr("plein écran (F11 encore pour en sortir)", "full screen (F11 again to leave it)")),
            (Act::Fonts, "F12", tr("police", "font").into(), col::LIGHT, tr("police et taille du texte", "text font and size")),
            (Act::Explain, "", trf!("explications {explained}", "explanations {explained}"), if explain == "off" { col::LIGHT } else { col::CYAN },
             tr("au survol d'une ligne du flux, une bulle dit ce qu'elle veut dire (off → français → anglais)", "over a feed line, a bubble says what it means (off → French → English)")),
            (Act::Pad, "", if pad_secs > 0 { trf!("manette : {pad_secs} s", "controller: {pad_secs} s") } else { tr("manette : off", "controller: off").into() }, col::LIGHT,
             tr("un bouton de la manette met l'agent en pause ; réglage du temps sans manette avant qu'il reprenne", "a controller button pauses the agent; how long the controller stays untouched before it takes over again")),
            (Act::Follow, tr("Fin", "End"), tr("suivre", "follow").into(), col::LIGHT, tr("revenir en bas du flux", "back to the bottom of the feed")),
            (Act::Quit, "Ctrl+Q", tr("quitter", "quit").into(), col::LIGHT, tr("fermer (la partie est sauvegardée)", "close (the game is saved)")),
        ];
        if game["palettes"].is_array() {
            // a monochrome Game Boy game: its colours
            let at = items.iter().position(|i| i.0 == Act::Palette).map_or(items.len(), |i| i + 1);
            let tip = tr(
                "couleurs du jeu Game Boy : celles de la Game Boy Color, ses 12 palettes, vert d'origine, gris…",
                "the Game Boy game's colours: the Game Boy Color's, its 12 palettes, the original green, grey…",
            );
            items.insert(at, (Act::Colours, "", "palette".into(), col::LIGHT, tip));
        }
        if replaying {
            // the same keys drive the recording
            Self::replay_keys(&mut items, replay);
        }
        items
    }

    /// During a replay, F2, F3 and F9's buttons drive the recording (see `key_items`).
    fn replay_keys(items: &mut [KeyItem], replay: &Value) {
        let paused = replay["paused"].as_bool().unwrap_or(false);
        let x = match replay["speed"].as_i64().unwrap_or(1) {
            0 => "max".to_string(),
            n => format!("x{n}"),
        };
        for it in items.iter_mut() {
            match it.0 {
                Act::Auto => {
                    let label = if paused { tr("lecture", "play") } else { "pause" };
                    *it = (Act::Auto, "F2", label.into(), col::GOLD, tr("mettre la relecture en pause / la reprendre", "pause / resume the replay"))
                }
                Act::Stop => *it = (Act::Stop, "F3", tr("quitter la relecture", "leave the replay").into(), col::RED, tr("arrêter la relecture et revenir au jeu", "stop the replay and go back to the game")),
                Act::Speed => {
                    *it = (Act::Speed, "F9", trf!("vitesse {x}", "speed {x}"), col::YELLOW, tr("vitesse de la relecture : x1, x2, x3, x5, x10, max", "replay speed: x1, x2, x3, x5, x10, max"))
                }
                _ => {}
            }
        }
    }

    /// The order box over the bottom bar, with its two buttons and its block cursor.
    fn order_panel(&mut self, ctx: &egui::Context, fd: &FrameData) {
        let mut order_panel = egui::TopBottomPanel::bottom("order").show_separator_line(false);
        if let Some(h) = self.order_h {
            // egui 0.31 keeps a bottom panel at least as tall as last frame: given its content's height, it shrinks
            // back when lines are deleted
            order_panel = order_panel.exact_height(h);
        }
        let mut order_h = None;
        order_panel.show(ctx, |ui| {
            let order_frame = egui::Frame::new().stroke(Stroke::new(1.5, hex(0xc9a227))).corner_radius(8).inner_margin(Margin::symmetric(10, 6));
            // what the box needs: the taller of the buttons and the text's view
            let mut body_h = 0.0f32;
            order_frame.show(ui, |ui| {
                ui.set_min_width(ui.available_width()); // the box spans the whole window, like the bar below
                // right to left: the two buttons at the right end, the text box takes what is left
                // (a replay takes no order: its player instead, see player.rs)
                body_h = if fd.replaying && fd.replay.is_object() {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| self.player_row(ui, &fd.replay)).inner
                } else {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| self.order_row(ui, ctx, fd)).inner
                };
            });
            order_h = Some(body_h + order_frame.total_margin().sum().y + egui::Frame::side_top_panel(&ctx.style()).inner_margin.sum().y);
        });
        if order_h.zip(self.order_h).is_none_or(|(a, b)| (a - b).abs() > 0.5) {
            self.order_h = order_h;
            ctx.request_repaint();
        }
    }

    /// The order box's row (see `order_panel`), laid out right to left: the two buttons, then the box with its
    /// block cursor; sends the order. Returns the height the box needs (the taller of the buttons and the text's view).
    fn order_row(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, fd: &FrameData) -> f32 {
        let FrameData { run, .. } = fd;
        let busy = run.is_some();
        let b = |t: &str, c: Color32| line_job(t, mono(14.0), c);
        let later = key_button(ui, b(tr("Après l'étape", "After the step"), col::LIGHT), hex(0x161b22), hex(0x2c323c))
            .on_hover_text(tr("attend la fin de l'étape en cours", "waits for the running step to end"));
        let mut body_h = later.rect.height();
        let later = later.clicked();
        let now = key_button(ui, b(tr("Maintenant (Entrée)", "Now (Enter)"), col::GOLD), hex(0x161b22), hex(0x2c323c))
            .on_hover_text(if busy {
                tr(
                    "interrompt l'étape en cours (et sa commande dans le jeu) : Claude garde le fil et fait ça tout de suite",
                    "interrupts the running step (and its command in the game): Claude keeps its train of thought and does it at once",
                )
            } else {
                tr("Claude le fait tout de suite", "Claude does it at once")
            })
            .clicked();
        ui.add_space(8.0);
        // a terminal's block cursor instead of egui's thin bar: one character cell, centred on the
        // letters; typed text starts at the box's edge, the empty box's hint two cells further
        let font = mono(15.0);
        let (cell_w, ink) = ui.fonts(|f| {
            let g = f.layout_no_wrap("HXE0".into(), font.clone(), Color32::WHITE);
            (g.size().x / 4.0, g.mesh_bounds)
        });
        let margin = ink_margin(ui, font.clone());
        let thin = ui.visuals().text_cursor.stroke;
        ui.visuals_mut().text_cursor.stroke = Stroke::NONE;
        // several lines (Shift+Enter): the box grows up to 3 rows (the panels above shrink), then scrolls
        let row_h = ui.fonts(|f| f.row_height(&font));
        let max_h = 3.0 * row_h + margin.sum().y;
        let width = ui.available_width();
        // a right press moves egui's cursor to the pointer (the selection would be lost before its menu):
        // the selection is put back after the box (below)
        let box_id = egui::Id::new("order-box");
        let right_press = ctx.input(|i| i.pointer.secondary_pressed() && i.pointer.interact_pos().is_some_and(|p| self.order_rect.contains(p)));
        let kept = right_press
            .then(|| egui::text_edit::TextEditState::load(ctx, box_id).and_then(|s| s.cursor.char_range()))
            .flatten()
            .filter(|c| c.primary != c.secondary);
        // in a top-down scope: in this centred row the area would take the whole height (and never shrink)
        let top_down = egui::UiBuilder::new().layout(Layout::top_down(Align::Min));
        let scrolled = ui.scope_builder(top_down, |ui| {
            egui::ScrollArea::vertical()
                .id_salt("order-scroll")
                .max_height(max_h)
                .min_scrolled_height(0.0) // (64 by default: the box would never be one line tall)
                .auto_shrink([false, true])
                .show(ui, |ui| self.order_box(ui, ctx, box_id, &font, margin, width))
        })
        .inner;
        let (out, view) = (scrolled.inner, scrolled.inner_rect);
        body_h = body_h.max(out.response.rect.height().min(max_h));
        ui.visuals_mut().text_cursor.stroke = thin;
        let r = out.response.clone();
        self.order_rect = r.rect;
        if let Some(k) = kept {
            let mut st = out.state.clone();
            st.cursor.set_char_range(Some(k));
            st.store(ctx, box_id);
        }
        // right click: the usual edit menu (Ctrl+X / C / V / A work as keys already); the commands reach the
        // box as clipboard events at the next frame, with the focus given back to it
        self.order_menu(ctx, &r, box_id);
        // test: CLAUDE_POKEMON_SNAPSHOT_ORDER=text (or empty) puts that text in the box and draws its cursor
        // (egui drops the focus of a window in the background, as the snapshot window is)
        let mut test_cursor = false;
        if let (true, Ok(v)) = (self.snapshot.is_some(), std::env::var("CLAUDE_POKEMON_SNAPSHOT_ORDER")) {
            self.order = v.replace("\\n", "\n"); // "\n" written in the variable: a new line
            test_cursor = true;
        }
        // window in the background: egui drops every focus, the box gets it back (below) on return;
        // its cursor stays as it is (the owner wants it solid and blinking), where it was
        let away = !test_cursor && !r.has_focus() && !ctx.input(|i| i.focused) && !self.overlay();
        if r.has_focus() || test_cursor || away {
            self.order_caret(ui, ctx, &out, view, away, Caret { cell_w, ink, font: &font });
        }
        // Enter alone (Shift+Enter is the box's new line)
        let enter = r.has_focus()
            && ui.input(|i| {
                i.events.iter().any(|e| matches!(e, egui::Event::Key { key: Key::Enter, pressed: true, modifiers, .. } if !modifiers.shift))
            });
        if enter || now {
            let text = std::mem::take(&mut self.order);
            self.worker.order_now(&text);
            r.request_focus();
        } else if later {
            let text = std::mem::take(&mut self.order);
            self.worker.command(&text);
            r.request_focus();
        }
        if !self.overlay() && !r.has_focus() && ctx.memory(|m| m.focused().is_none()) {
            r.request_focus();
        }
        body_h
    }

    /// The order box itself, in its scroll area (see `order_row`).
    fn order_box(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, box_id: egui::Id, font: &FontId, margin: Margin, width: f32) -> egui::text_edit::TextEditOutput {
        let out = egui::TextEdit::multiline(&mut self.order)
            .id(box_id)
            .font(font.clone())
            .frame(false)
            .margin(margin)
            .horizontal_align(Align::LEFT)
            .desired_width(width)
            .desired_rows(1)
            // Enter alone sends (below); Shift+Enter starts a new line
            .return_key(egui::KeyboardShortcut::new(egui::Modifiers::SHIFT, Key::Enter))
            // two spaces: the cursor's cell and a gap before the hint (the typed text starts at the edge)
            .hint_text(tr(
                "  Ordre pour Claude (ex : « va soigner l'équipe ») · Entrée = tout de suite · Maj+Entrée = à la ligne · ou /auto /stop /model /effort /game",
                "  Order for Claude (e.g. \"go heal the team\") · Enter = at once · Shift+Enter = new line · or /auto /stop /model /effort /game",
            ))
            .show(ui);
        // a selection dragged past the box's top or bottom scrolls it (only past: 3 rows leave no
        // room for an edge band)
        if out.response.is_pointer_button_down_on() {
            if let Some(p) = ctx.pointer_interact_pos() {
                edge_scroll(ui, ui.clip_rect(), p, 0.0);
            }
        }
        out
    }

    /// The order box's block cursor (see `order_row`): solid while typing, then blinking; `away` (the window in the
    /// background): where it was last.
    fn order_caret(&self, ui: &mut egui::Ui, ctx: &egui::Context, out: &egui::text_edit::TextEditOutput, view: Rect, away: bool, caret: Caret) {
        let Caret { cell_w, ink, font } = caret;
        let r = &out.response;
        let caret_id = egui::Id::new("order-caret");
        let t = ui.input(|i| i.time);
        if r.changed() {
            ui.data_mut(|d| d.insert_temp(egui::Id::new("order-typed"), t));
        }
        let typed = ui.data(|d| d.get_temp::<f64>(egui::Id::new("order-typed"))).unwrap_or(0.0);
        let phase = (t - typed).rem_euclid(1.1);
        let len = self.order.chars().count();
        let idx = match out.cursor_range {
            Some(c) if !away => {
                ui.data_mut(|d| d.insert_temp(caret_id, c.primary.ccursor.index));
                c.primary.ccursor.index
            }
            _ => ui.data(|d| d.get_temp::<usize>(caret_id)).unwrap_or(len).min(len),
        };
        // solid while typing, then 0.6 s on / 0.5 s off
        if t - typed < 0.6 || phase < 0.6 {
            let at = out.galley.pos_from_ccursor(egui::text::CCursor::new(idx));
            let x = if self.order.is_empty() { out.galley_pos.x } else { out.galley_pos.x + at.left() };
            let row_y = out.galley_pos.y + if self.order.is_empty() { 0.0 } else { at.top() };
            let mid = row_y + ink.center().y;
            let h = (ink.height() * 1.45).round();
            let block = Rect::from_center_size(pos2(x + cell_w / 2.0, mid), vec2(cell_w, h));
            // (wider than the text for a cursor at the end of a line; no taller than the box's view)
            let clip = out.text_clip_rect.expand2(vec2(cell_w + 4.0, 4.0));
            let painter = ui.painter_at(Rect::from_x_y_ranges(clip.x_range(), view.expand(2.0).y_range().intersection(clip.y_range())));
            painter.rect_filled(block, 1.0, col::LIGHT);
            // the letter under the block, in negative (cursor inside the text)
            if let Some(ch) = self.order.chars().nth(idx).filter(|c| *c != '\n') {
                painter.text(pos2(x, row_y), egui::Align2::LEFT_TOP, ch, font.clone(), col::BG);
            }
        }
        let next = if t - typed < 0.6 { 0.6 - (t - typed) } else if phase < 0.6 { 0.6 - phase } else { 1.1 - phase };
        ctx.request_repaint_after(std::time::Duration::from_secs_f64(next.max(0.02)));
    }

    /// The order box's right-click menu (see `order_panel`).
    fn order_menu(&self, ctx: &egui::Context, r: &egui::Response, box_id: egui::Id) {
        let has_sel = egui::text_edit::TextEditState::load(ctx, box_id).and_then(|s| s.cursor.char_range()).is_some_and(|c| c.primary != c.secondary);
        r.context_menu(|ui| {
            // as wide as its widest line: every key at the same right edge
            let names = [tr("Couper", "Cut"), tr("Copier", "Copy"), tr("Coller", "Paste"), tr("Tout sélectionner", "Select all")];
            let w = ui.fonts(|f| {
                names
                    .iter()
                    .map(|t| f.layout_no_wrap(t.to_string(), mono(14.0), Color32::WHITE).size().x + f.layout_no_wrap("Ctrl+A".into(), mono(12.0), Color32::WHITE).size().x + 48.0)
                    .fold(0.0, f32::max)
            });
            ui.set_min_width(w);
            let mut done = false;
            if menu_item_key(ui, names[0], "Ctrl+X", has_sel) {
                ctx.send_viewport_cmd(egui::ViewportCommand::RequestCut);
                done = true;
            }
            if menu_item_key(ui, names[1], "Ctrl+C", has_sel) {
                ctx.send_viewport_cmd(egui::ViewportCommand::RequestCopy);
                done = true;
            }
            if menu_item_key(ui, names[2], "Ctrl+V", true) {
                ctx.send_viewport_cmd(egui::ViewportCommand::RequestPaste);
                done = true;
            }
            if menu_item_key(ui, names[3], "Ctrl+A", !self.order.is_empty()) {
                let mut st = egui::text_edit::TextEditState::load(ctx, box_id).unwrap_or_default();
                let all = egui::text::CCursorRange::two(egui::text::CCursor::new(0), egui::text::CCursor::new(self.order.chars().count()));
                st.cursor.set_char_range(Some(all));
                st.store(ctx, box_id);
                done = true;
            }
            if done {
                ctx.memory_mut(|m| m.request_focus(box_id));
                ui.close_menu();
            }
        });
    }

    /// The columns' widths, the game screen's size (normal / grand) and its slide.
    fn columns(&mut self, ctx: &egui::Context, fd: &FrameData) -> Columns {
        let st_json = &fd.st_json;
        let total = ctx.screen_rect();
        let team_w = (total.width() * 0.28).clamp(360.0, 900.0);
        // test: a size picked a few seconds in (the move then slowed down for the snapshot to catch it halfway)
        let slow = self.size_test.is_some();
        if let Some((at, size)) = self.size_test.clone() {
            if at.elapsed().as_secs_f32() >= 3.0 {
                self.size_test = Some((at + std::time::Duration::from_secs(3600), String::new()));
                match size.as_str() {
                    "seul" => self.solo = true,
                    "" => {}
                    v => self.worker.st.lock().unwrap().set("screen_size", json!(v)),
                }
            }
            ctx.request_repaint();
        }
        let big = st_json["screen_size"].as_str() == Some("grand");
        // normal <-> grand slides (the column's width, the screen's height, the boxes under it) instead of jumping:
        // `grow` goes from 0 (normal) to 1 (grand)
        let size_secs = if slow { 6.0 } else { SIZE_MOVE };
        let grow = ctx.animate_bool_with_time_and_easing(egui::Id::new("screen-grow"), big, size_secs, egui::emath::easing::cubic_in_out);
        let mid_w_of = |big: bool| mid_width(total, big);
        let mid_w = egui::lerp(mid_w_of(false)..=mid_w_of(true), grow);
        Columns { total, team_w, big, size_secs, grow, mid_w }
    }

    /// The right column: the Partie panel (team, bag, Pokédex, boxes, options).
    fn team_panel(&mut self, ctx: &egui::Context, fd: &FrameData, cols: &Columns) {
        let FrameData { game, lang, st_json, .. } = fd;
        let team_w = cols.team_w;
        // --- right: the team ---------------------------------------------------------------------
        egui::SidePanel::right("team")
            .exact_width(team_w)
            .resizable(false)
            .show_separator_line(false)
            .frame(side_frame(ctx, 2, 6))
            .show(ctx, |ui| {
            let jp_game = game["game"].as_str() == Some("green");
            let tab = self.party_tab;
            let still = st_json["icons_still"].as_bool().unwrap_or(false);
            let mut picks = PartyPicks::default();
            let bar = |ui: &mut egui::Ui| picks = Self::party_bar(ui, lang, jp_game, tab, still);
            titled_bar(ui, vec![(tr("Partie", "Game").into(), col::CLAUDE)], hex(0xa33a3a), bar, |ui| self.party_body(ui, ctx, game, lang, tab, still));
            if let Some(on) = picks.still {
                self.worker.st.lock().unwrap().set("icons_still", json!(on));
            }
            if let Some(code) = picks.lang {
                self.worker.set_lang(code);
            }
            if let Some(t) = picks.tab {
                self.party_tab = t;
            }
        });
    }

    /// The Partie panel's bar (see `team_panel`): the language, the tabs, and on the team's tab still or animated icons.
    fn party_bar(ui: &mut egui::Ui, lang: &str, jp_game: bool, tab: PartyTab, still: bool) -> PartyPicks {
        let mut picks = PartyPicks::default();
        let mut items = vec![
            (
                "EN",
                lang == "en",
                tr(
                    "la fenêtre et le panneau Partie en anglais : lieu, Pokémon, attaques, talents, natures, objets (F10)",
                    "the window and the Game panel in English: place, Pokémon, moves, abilities, natures, items (F10)",
                ),
                "en",
            ),
            ("FR", lang == "fr", tr("la fenêtre et le panneau Partie en français (F10)", "the window and the Game panel in French (F10)"), "fr"),
        ];
        if jp_game {
            items.insert(0, ("JP", lang == "jp", tr("le panneau Partie en japonais, comme la ROM (F10)", "the Game panel in Japanese, as in the ROM (F10)"), "jp"));
        }
        let view: Vec<(&str, bool, &str)> = items.iter().map(|&(l, on, tip, _)| (l, on, tip)).collect();
        if let Some(i) = toggles(ui, &view, col::GOLD) {
            picks.lang = Some(items[i].3);
        }
        ui.add_space(6.0);
        ui.label(RichText::new(tr("langue", "language")).font(mono(12.0)).color(col::DIM));
        ui.add_space(14.0);
        // (laid out from the right: the last one first)
        let order = [PartyTab::Options, PartyTab::Boxes, PartyTab::Dex, PartyTab::Bag, PartyTab::Team];
        let tabs = [
            (
                tr("Réglages", "Options"),
                tab == PartyTab::Options,
                tr("les options du jeu : changées ici, elles sont envoyées à l'agent comme un ordre", "the game's options: changed here, they are sent to the agent as an order"),
            ),
            (tr("Boîte", "Boxes"), tab == PartyTab::Boxes, tr("les boîtes du PC : les Pokémon gardés", "the PC's boxes: the Pokémon stored")),
            (tr("Pokédex", "Pokédex"), tab == PartyTab::Dex, tr("le Pokédex : les Pokémon vus et attrapés", "the Pokédex: the Pokémon seen and caught")),
            (tr("Sac", "Bag"), tab == PartyTab::Bag, tr("le sac : les objets, poche par poche", "the bag: the items, pocket by pocket")),
            (tr("Équipe", "Team"), tab == PartyTab::Team, tr("l'équipe (et le combat en cours)", "the team (and the battle going on)")),
        ];
        if let Some(i) = toggles(ui, &tabs, col::CLAUDE) {
            picks.tab = Some(order[i]);
        }
        if tab == PartyTab::Team && ui.available_width() > 150.0 {
            ui.add_space(14.0);
            let tip = tr(
                "les icônes de l'équipe bougent comme dans le menu Pokémon du jeu (plus lentement quand les PV baissent), ou restent fixes",
                "the team's icons move as in the game's Pokémon menu (slower as HP drops), or stay still",
            );
            if let Some(i) = toggles(ui, &[(tr("fixes", "still"), still, tip), (tr("animées", "animated"), !still, tip)], col::CLAUDE) {
                picks.still = Some(i == 0);
            }
        }
        picks
    }

    /// The Partie panel's box (see `team_panel`): the tab shown (Pokédex, boxes, options, bag, or the team's cards).
    fn party_body(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, game: &Value, lang: &str, tab: PartyTab, still: bool) {
        // the whole column, even with one line in it ("en attente de l'émulateur…" at start)
        ui.set_min_size(ui.available_size());
        let ctx2 = ctx.clone();
        if tab == PartyTab::Dex {
            let mut dex = std::mem::take(&mut self.dex);
            let mut icon = |path: &str| self.icon(&ctx2, path);
            crate::dex::view(ui, &game, &lang, &mut dex, &mut icon);
            self.dex = dex;
            return;
        }
        if tab == PartyTab::Boxes {
            let mut boxes = std::mem::take(&mut self.boxes);
            let mut icon = |path: &str| self.icon(&ctx2, path);
            // an order about the Pokémon picked (right click): one-off, now or after the step
            let order = crate::boxes::view(ui, &game, &lang, &mut boxes, &mut icon);
            self.boxes = boxes;
            let Some((order, when)) = order else { return };
            if self.snapshot.is_some() {
                // test: never a real step (it costs); the order is left for the test to read
                let _ = std::fs::write("runtime/snapshot-order.txt", format!("{when:?}: {order}"));
                return;
            }
            match when {
                crate::box_orders::When::Now => self.worker.order_once(&order),
                crate::box_orders::When::After => self.worker.order_once_later(&order),
            }
            return;
        }
        if tab == PartyTab::Options {
            let mut opts = std::mem::take(&mut self.opts);
            let mut icon = |path: &str| self.icon(&ctx2, path);
            // "Envoyer l'ordre": the options changed in the panel, as an order the agent does right now
            let order = crate::options::view(ui, &game, &lang, &mut opts, &mut icon);
            self.opts = opts;
            let Some(order) = order else { return };
            if self.snapshot.is_some() {
                // test: never a real step (it costs); the order is left for the test to read
                let _ = std::fs::write("runtime/snapshot-order.txt", &order);
            } else {
                self.worker.order_once(&order);
            }
            return;
        }
        if tab == PartyTab::Bag {
            let grid = self.worker.st.lock().unwrap().flag("bag_grid") || std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("bag-grid");
            let mut icon = |path: &str| self.icon(&ctx2, path);
            if let Some(on) = bag_view(ui, &game, &lang, grid, &mut icon) {
                self.worker.st.lock().unwrap().set("bag_grid", json!(on));
            }
            return;
        }
        let mut fold = std::mem::take(&mut self.fold);
        if self.snapshot.is_some() && std::env::var("CLAUDE_POKEMON_SNAPSHOT_FOLD").is_ok() {
            // test: every card unfolded
            fold.open.extend(game["enemies"].as_array().into_iter().flatten().filter_map(|m| m["uid"].as_str().map(|u| format!("enemy:{u}"))));
            fold.open.extend(game["party"].as_array().into_iter().flatten().filter_map(|m| m["uid"].as_str().map(str::to_string)));
        }
        let mut icon = |path: &str| self.icon(&ctx2, path);
        cards::draw(ui, &game, &lang, &mut fold, !still, &mut icon);
        self.fold = fold;
    }

    /// The middle column: the game screen, the agent / usage box, the map; then the stylus and the screen's place.
    fn mid_column(&mut self, ctx: &egui::Context, fd: &FrameData, cols: &Columns) {
        let FrameData { run, st_json, .. } = fd;
        let Columns { big, grow, mid_w, .. } = *cols;
        // --- middle: screen, agent / usage, minimap ----------------------------------------------
        let mut stylus: Option<(i64, i64)> = None;
        let mut screen_at: Option<Vec<Rect>> = None;
        egui::SidePanel::right("mid")
            .exact_width(mid_w)
            .resizable(false)
            .show_separator_line(false)
            .frame(side_frame(ctx, 2, 2))
            .show(ctx, |ui| {
            let mut set_size: Option<&str> = None;
            let bar = |ui: &mut egui::Ui| set_size = Self::size_bar(ui, big);
            titled_bar(ui, vec![(tr("Écran", "Screen").into(), hex(0x9bbc0f))], hex(0x5a7a0a), bar, |ui| self.screen_view(ui, ctx, fd, cols, &mut screen_at, &mut stylus));
            // the box's own language (its FR / EN switch; the window's until one is picked)
            let usage_lang = st_json["usage_lang"].as_str().map(str::to_string).unwrap_or_else(|| (if crate::model::en() { "en" } else { "fr" }).to_string());
            let (title, edge) = crate::model::with_lang(&usage_lang, || {
                if run.is_some() {
                    (vec![(tr("Agent en cours", "Agent at work").to_string(), col::GREEN)], col::GREEN)
                } else {
                    (vec![(tr("Consommation", "Usage").to_string(), col::BLUE)], hex(0x3e5f8a))
                }
            });
            let map_h = (ui.available_height() * 0.42).max(120.0);
            let usage_h = ui.available_height() - map_h - 24.0;
            // the wide column ("grand"): the agent / usage box and the map side by side, each the whole height left
            // under the screen (one under the other they were both short); the usual column keeps them stacked
            let rest = ui.available_rect_before_wrap();
            let half = ((rest.width() - 4.0) / 2.0).max(0.0);
            // (the frame's margins and border: outer 10 + 2, inner 12 + 6, the stroke)
            let stacked = Rect::from_min_size(rest.min, vec2(rest.width(), usage_h + 32.0));
            let slide = |a: Rect, b: Rect| Rect::from_min_max(a.min.lerp(b.min, grow), a.max.lerp(b.max, grow));
            let (usage_rect, map_rect) = (
                slide(stacked, Rect::from_min_size(rest.min, vec2(half, rest.height()))),
                slide(
                    Rect::from_min_max(pos2(rest.left(), stacked.bottom() + ui.spacing().item_spacing.y), rest.max),
                    Rect::from_min_max(pos2(rest.right() - half, rest.top()), rest.max),
                ),
            );
            let usage_h = usage_rect.height() - 32.0;
            let set_usage_lang = ui.scope_builder(egui::UiBuilder::new().max_rect(usage_rect), |ui| self.usage_box(ui, fd, &usage_lang, (title, edge), usage_h)).inner;
            if let Some(l) = set_usage_lang {
                self.worker.st.lock().unwrap().set("usage_lang", json!(l));
            }
            self.map_panel(ui, ctx, fd, map_rect);
            match set_size {
                Some("seul") => self.solo = true,
                Some(v) => self.worker.st.lock().unwrap().set("screen_size", json!(v)),
                None => {}
            }
        });

        if stylus != self.stylus {
            self.stylus = stylus;
            self.worker.stylus(stylus);
        }
        // the game screen alone, over everything: whole multiples of the console's pixels, as many as fit; it
        // grows from its place in the column over a window going dark, and shrinks back there
        if screen_at.is_some() {
            self.screen_at = screen_at;
        }
    }

    /// The screen box's bar (see `mid_column`): seul / grand / normal; the size picked, in the setting's own words.
    fn size_bar(ui: &mut egui::Ui, big: bool) -> Option<&'static str> {
        let mut set_size = None;
        let sizes = [
            (tr("seul", "alone"), false, tr("l'écran du jeu seul, aussi grand que la fenêtre le permet (Maj+F11 ; Échap pour revenir)", "the game screen alone, as big as the window allows (Shift+F11; Esc to come back)")),
            (tr("grand", "large"), big, tr("une colonne plus large pour l'écran du jeu", "a wider column for the game screen")),
            ("normal", !big, tr("la taille habituelle", "the usual size")),
        ];
        if let Some(i) = toggles(ui, &sizes, hex(0x9bbc0f)) {
            // (the setting's own words, whatever the language)
            set_size = Some(["seul", "grand", "normal"][i]);
        }
        ui.add_space(6.0);
        ui.label(RichText::new(tr("taille", "size")).font(mono(12.0)).color(col::DIM));
        set_size
    }

    /// The agent / usage box (see `mid_column`), in its own language `usage_lang`, `usage_h` tall; the language
    /// picked with its FR / EN switch.
    fn usage_box(&self, ui: &mut egui::Ui, fd: &FrameData, usage_lang: &str, (title, edge): (Vec<(String, Color32)>, Color32), usage_h: f32) -> Option<&'static str> {
        let FrameData { run, last, note, model, effort, st_json, .. } = fd;
        let auto = fd.auto;
        let mut set_usage_lang: Option<&'static str> = None;
        let bar = |ui: &mut egui::Ui| set_usage_lang = Self::usage_lang_bar(ui, usage_lang);
        titled_bar(ui, title, edge, bar, |ui| {
            ui.set_height(usage_h.max(60.0));
            // (both ways: in the wide column's half box a long line scrolls instead of widening the box
            // over the map's)
            egui::ScrollArea::both().id_salt("usage").auto_shrink([false, false]).show(ui, |ui| {
                crate::model::with_lang(usage_lang, || self.usage_panel(ui, &run, &last, &note, &st_json, &model, &effort, auto));
            });
        });
        set_usage_lang
    }

    /// The agent / usage box's FR / EN switch (see `usage_box`): the language picked.
    fn usage_lang_bar(ui: &mut egui::Ui, usage_lang: &str) -> Option<&'static str> {
        let mut set_usage_lang = None;
        let tip = crate::model::with_lang(usage_lang, || {
            tr(
                "la langue de ce cadre : ses libellés, et l'étape et le résumé traduits quand le traducteur est installé",
                "this box's language: its labels, and the step and the summary translated when the translator is installed",
            )
        });
        if let Some(i) = toggles(ui, &[("EN", usage_lang == "en", tip), ("FR", usage_lang == "fr", tip)], col::CYAN) {
            set_usage_lang = Some(["en", "fr"][i]);
        }
        set_usage_lang
    }

    /// The game screen in its column, with the display filter drawn over it; a DS's bottom screen takes the mouse.
    fn screen_view(&self, ui: &mut egui::Ui, ctx: &egui::Context, fd: &FrameData, cols: &Columns, screen_at: &mut Option<Vec<Rect>>, stylus: &mut Option<(i64, i64)>) {
        let FrameData { game, st_json, .. } = fd;
        let replaying = fd.replaying;
        let Columns { total, big, grow, mid_w, .. } = *cols;
        let mid_w_of = |big: bool| mid_width(total, big);
        let avail = ui.available_width();
        let ppp = ctx.pixels_per_point();
        let (w, h) = self.screen.as_ref().map(|t| (t.size()[0] as f32, t.size()[1] as f32)).unwrap_or((240.0, 160.0));
        // whole multiples of the console's pixels: sharp (while the column slides from one size to the
        // other, each part goes smoothly from its place at one size to its place at the other)
        let margin = mid_w - avail;
        let fit_of = |big: bool| screen_fit(w, h, mid_w_of(big) - margin, total.height() * if big { 0.62 } else { 0.42 }, ppp);
        let fit = if grow <= 0.0 || grow >= 1.0 { fit_of(big) } else { lerp_fit(&fit_of(false), &fit_of(true), grow) };
        let (rect, _) = ui.allocate_exact_size(vec2(avail, fit.size.y), Sense::hover());
        let at = vec2(rect.center().x, rect.top());
        let parts: Vec<(Rect, Rect)> = fit.parts.iter().map(|(p, uv)| (p.translate(at), *uv)).collect();
        *screen_at = Some(parts.iter().map(|p| p.0).collect());
        for (r, uv) in &parts {
            ui.painter().rect_filled(*r, 0.0, Color32::BLACK);
            if plain() {
                ui.painter().rect_filled(*r, 0.0, hex(0x161b22));
                ui.painter().text(r.center(), Align2::CENTER_CENTER, tr("écran du jeu", "game screen"), FontId::new(15.0, FontFamily::Proportional), col::DIM);
            } else if let Some(t) = &self.screen {
                ui.painter().image(t.id(), *r, *uv, Color32::WHITE);
            }
        }
        // a DS: the bottom screen takes the mouse as its stylus (button held = stylus down, wherever it goes)
        if game["stylus"].as_bool().unwrap_or(false) && parts.len() == 2 && !replaying {
            let bottom = parts[1].0;
            let resp = ui
                .interact(bottom, egui::Id::new("ds-stylus"), Sense::click_and_drag())
                .on_hover_cursor(egui::CursorIcon::Crosshair)
                .on_hover_text(tr(
                    "écran tactile : clique ou trace avec la souris, c'est le stylet (l'agent se met en pause)",
                    "touch screen: click or draw with the mouse, it is the stylus (the agent pauses)",
                ));
            if resp.is_pointer_button_down_on() {
                if let Some(p) = ctx.pointer_latest_pos() {
                    let x = ((p.x - bottom.left()) / bottom.width() * 256.0).clamp(0.0, 255.0) as i64;
                    let y = ((p.y - bottom.top()) / bottom.height() * 192.0).clamp(0.0, 191.0) as i64;
                    *stylus = Some((x, y));
                }
            }
        }
        // display filters drawn over the picture: the LCD's grid, a television's lines
        let look = st_json["look"].as_str().unwrap_or("net");
        for (r, uv) in &parts {
            // (the part's console pixels; one of them, in points)
            let (pw, ph) = ((uv.width() * w).round() as usize, (uv.height() * h).round() as usize);
            let cell = r.width() / pw.max(1) as f32;
            let k = cell * ppp;
            if look.ends_with("grille") && k >= 3.0 {
                let line = Stroke::new((cell * 0.16).max(1.0 / ppp), Color32::from_black_alpha(105));
                for i in 1..pw {
                    let x = r.left() + i as f32 * cell;
                    ui.painter().line_segment([pos2(x, r.top()), pos2(x, r.bottom())], line);
                }
                for i in 1..ph {
                    let y = r.top() + i as f32 * cell;
                    ui.painter().line_segment([pos2(r.left(), y), pos2(r.right(), y)], line);
                }
            } else if look == "lignes" && k >= 2.0 {
                let dark = (cell / 3.0).max(1.0 / ppp);
                for i in 0..ph {
                    let y = r.top() + (i + 1) as f32 * cell - dark;
                    ui.painter().rect_filled(Rect::from_min_size(pos2(r.left(), y), vec2(r.width(), dark)), 0.0, Color32::from_black_alpha(115));
                }
            }
        }
    }

    /// The map box (drawn, or as text), its view moved and zoomed with the mouse.
    fn map_panel(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, fd: &FrameData, map_rect: Rect) {
        let FrameData { game, st_json, .. } = fd;
        let map_name = game["map"].as_str().unwrap_or("").to_string();
        let raw = st_json["map_raw"].as_bool().unwrap_or(false);
        let mut flip_raw = false;
        // the drawn map moved away from the player (wheel, drag): until the map changes or a double click
        if self.map_pan_for != map_name {
            self.map_pan = egui::Vec2::ZERO;
            self.map_pan_for = map_name.clone();
        }
        let mut pan = self.map_pan;
        let mut zoom = self.map_zoom;
        // the player's head on the drawn map (the engine's picture of the sprite: a texture like the party icons)
        let head = game["full_map"]["player_icon"].as_str().and_then(|path| self.icon(&ctx, path));
        // the objects' pictures (a berry tree's fruit)
        let mut obj_icons = std::collections::HashMap::new();
        for path in game["full_map"]["objects"].as_array().into_iter().flatten().filter_map(|o| o["icon"].as_str()) {
            if let Some(tex) = self.icon(&ctx, path) {
                obj_icons.insert(path.to_string(), tex);
            }
        }
        if let (true, Ok(v)) = (self.snapshot.is_some(), std::env::var("CLAUDE_POKEMON_SNAPSHOT_PAN")) {
            // test: "dx,dy" = the view moved that many cells
            let d: Vec<f32> = v.split(',').filter_map(|n| n.trim().parse().ok()).collect();
            if d.len() == 2 {
                pan = vec2(d[0], d[1]);
            }
        }
        let map_box = |ui: &mut egui::Ui| titled(ui, vec![(tr("Carte ", "Map ").into(), col::GOLD), (map_name, col::LIGHT)], hex(0xc9a227), |ui| {
            let line_h = fonts::px(13.0) + 8.0;
            let avail = ui.available_size();
            let body = vec2(avail.x, (avail.y - line_h).max(40.0));
            let fm = &game["full_map"];
            let (text, c) = if raw {
                Self::map_text(ui, game, fm, body)
            } else if fm["rows"].is_array() {
                Self::map_drawn(ui, game, fm, body, (&mut pan, &mut zoom), head, &obj_icons)
            } else {
                ui.allocate_exact_size(body, Sense::hover());
                (tr("pas de carte pour ce jeu (Gen 2) ou pendant un changement de carte", "no map for this game (Gen 2) or while the map changes").to_string(), col::DIM)
            };
            let views = ui.horizontal(|ui| ui.with_layout(Layout::right_to_left(Align::Center), |ui| Self::map_views(ui, raw, text, c)).inner);
            if views.inner {
                flip_raw = true;
            }
        });
        ui.scope_builder(egui::UiBuilder::new().max_rect(map_rect), map_box);
        self.map_pan = pan;
        self.map_zoom = zoom;
        if flip_raw {
            self.worker.st.lock().unwrap().set("map_raw", json!(!raw));
        }
    }

    /// The map as text (see `map_panel`), exactly what Claude reads with ./g map: the character under the mouse
    /// boxed; the line under the map (what it is, else how to use the view).
    fn map_text(ui: &mut egui::Ui, game: &Value, fm: &Value, body: egui::Vec2) -> (String, Color32) {
        // exactly what Claude reads with ./g map
        let (rect, _) = ui.allocate_exact_size(body, Sense::hover());
        let (px, py) = (game["x"].as_i64().unwrap_or(0), game["y"].as_i64().unwrap_or(0));
        let mut hover: Option<String> = None;
        ui.scope_builder(egui::UiBuilder::new().max_rect(rect), |ui| {
            egui::ScrollArea::both().id_salt("map-raw").auto_shrink([false, false]).max_height(body.y).show(ui, |ui| {
                let t = fm["text"].as_str().unwrap_or(tr("pas de carte en texte pour le moment", "no text map for now"));
                // laid out here (the label draws this very layout): the character under the mouse is
                // found in it, boxed and described like a cell of the drawn map
                let galley = ui.fonts(|f| f.layout_no_wrap(t.to_string(), mono(12.0), col::LIGHT));
                let resp = ui.add(egui::Label::new(galley.clone()).extend().selectable(true));
                let mouse = ui.input(|i| i.pointer.hover_pos()).filter(|m| ui.clip_rect().contains(*m) && resp.rect.contains(*m));
                if let Some((boxed, what)) = mouse.and_then(|m| minimap::text_hit(&galley, m - resp.rect.min, fm, px, py)) {
                    ui.painter().rect_stroke(boxed.translate(resp.rect.min.to_vec2()), 0.0, Stroke::new(1.5, Color32::WHITE), egui::StrokeKind::Outside);
                    hover = Some(what);
                }
            });
        });
        hover.map(|h| (h, col::LIGHT)).unwrap_or((tr("./g map · survole un caractère pour le décrire", "./g map · hover a character to describe it").to_string(), col::GREY))
    }

    /// The drawn map (see `map_panel`), its view (`pan`, `zoom`) moved and zoomed with the mouse; the line under the
    /// map (the cell under the mouse, else the exits and how to use the view).
    fn map_drawn(
        ui: &mut egui::Ui,
        game: &Value,
        fm: &Value,
        body: egui::Vec2,
        (pan, zoom): (&mut egui::Vec2, &mut f32),
        head: Option<(TextureId, [usize; 2])>,
        obj_icons: &HashMap<String, (TextureId, [usize; 2])>,
    ) -> (String, Color32) {
        let (rect, resp) = ui.allocate_exact_size(body, Sense::click_and_drag());
        let (px, py) = (game["x"].as_i64().unwrap_or(0), game["y"].as_i64().unwrap_or(0));
        // the wheel zooms in / out around the mouse; a drag (left button held) moves the view over the
        // rest of the map; a double click puts both back (the player in the middle, the usual size)
        let ppp = ui.ctx().pixels_per_point();
        if let (true, Some(m)) = (resp.hovered(), resp.hover_pos()) {
            let wheel = ui.input(|i| i.smooth_scroll_delta.y);
            if wheel != 0.0 {
                minimap::zoom_at(rect, ppp, fm, px, py, m, 1.0015f32.powf(wheel), zoom, pan);
            }
        }
        let cell = minimap::tile(rect, ppp, *zoom);
        if resp.dragged_by(egui::PointerButton::Primary) {
            *pan -= resp.drag_delta() / cell;
            ui.ctx().set_cursor_icon(egui::CursorIcon::Grabbing);
        } else if resp.hovered() {
            ui.ctx().set_cursor_icon(egui::CursorIcon::Grab);
        }
        if resp.double_clicked() {
            *pan = egui::Vec2::ZERO;
            *zoom = 1.0;
        }
        let hover = minimap::draw(&ui.painter_at(rect), rect, fm, px, py, resp.hover_pos(), pan, *zoom, head, obj_icons);
        let moved = pan.round() != egui::Vec2::ZERO || *zoom != 1.0;
        // under the map: the cell under the mouse, else the exits by the edges
        hover.map(|h| (h, col::LIGHT)).unwrap_or_else(|| {
            let sides = [("nord", "↑"), ("sud", "↓"), ("ouest", "←"), ("est", "→")];
            let exits: Vec<String> = fm["exits"]
                .as_object()
                .map(|o| o.iter().map(|(k, v)| format!("{} {}", sides.iter().find(|s| s.0 == k).map(|s| s.1).unwrap_or(k), v.as_str().unwrap_or(""))).collect())
                .unwrap_or_default();
            let t = if exits.is_empty() { tr("pas de sortie par les bords", "no exit by the edges").to_string() } else { exits.join(" · ") };
            // (a short line: the box is narrow; the wheel is only said where there is more map to see)
            let more = fm["rows"].as_array().is_some_and(|r| {
                r.len() as f32 * cell > rect.height() || r.first().and_then(Value::as_str).is_some_and(|l| l.chars().count() as f32 * cell > rect.width())
            });
            if moved {
                (tr("vue déplacée / zoomée · double clic : recentrer", "view moved / zoomed · double click: re-centre").to_string(), col::GOLD)
            } else if more {
                (trf!("{t} · molette : zoom · glisser : déplacer", "{t} · wheel: zoom · drag: move"), col::GREY)
            } else {
                (trf!("{t} · survole une case pour la décrire", "{t} · hover a cell to describe it"), col::GREY)
            }
        })
    }

    /// The map box's last line (see `map_panel`), laid out right to left: the texte / carte switch, then `text`.
    /// Whether the switch was clicked.
    fn map_views(ui: &mut egui::Ui, raw: bool, text: String, c: Color32) -> bool {
        let views = [
            (tr("texte", "text"), raw, tr("la carte telle que Claude la reçoit (./g map)", "the map as Claude gets it (./g map)")),
            (tr("carte", "map"), !raw, tr("la carte dessinée", "the drawn map")),
        ];
        let flip = toggles(ui, &views, col::GOLD).is_some();
        ui.add_space(6.0);
        ui.add(egui::Label::new(RichText::new(text).font(mono(13.0)).color(c)).truncate());
        flip
    }

    /// The game screen alone over everything (Maj+F11), growing from its place in the column.
    fn solo_screen(&mut self, ctx: &egui::Context, cols: &Columns) {
        let (total, size_secs) = (cols.total, cols.size_secs);
        let alone = ctx.animate_bool_with_time_and_easing(egui::Id::new("screen-alone"), self.solo, size_secs, egui::emath::easing::cubic_in_out);
        if alone > 0.0 {
            egui::Area::new(egui::Id::new("solo-screen")).order(egui::Order::Foreground).fixed_pos(total.min).show(ctx, |ui| {
                let (r, _) = ui.allocate_exact_size(total.size(), if self.solo { Sense::click() } else { Sense::hover() });
                let p = ui.painter();
                p.rect_filled(r, 0.0, Color32::BLACK.gamma_multiply(alone));
                let ppp = ctx.pixels_per_point();
                let (w, h) = self.screen.as_ref().map(|t| (t.size()[0] as f32, t.size()[1] as f32)).unwrap_or((240.0, 160.0));
                // (a DS's two screens side by side when they are as big that way: see screen_fit)
                let fit = screen_fit(w, h, r.width(), r.height() - 22.0, ppp);
                let at = vec2(r.center().x, r.center().y - 9.0 - fit.size.y / 2.0);
                let full: Vec<(Rect, Rect)> = fit.parts.iter().map(|(q, uv)| (q.translate(at), *uv)).collect();
                let from = self.screen_at.clone().filter(|f| f.len() == full.len()).unwrap_or_else(|| full.iter().map(|q| q.0).collect());
                for ((to, uv), from) in full.iter().zip(from) {
                    let img = if alone >= 1.0 { *to } else { Rect::from_min_max(from.min.lerp(to.min, alone), from.max.lerp(to.max, alone)) };
                    if plain() {
                        p.rect_filled(img, 0.0, hex(0x161b22));
                        p.text(img.center(), Align2::CENTER_CENTER, tr("écran du jeu", "game screen"), FontId::new(15.0, FontFamily::Proportional), col::DIM);
                    } else if let Some(t) = &self.screen {
                        p.image(t.id(), img, *uv, Color32::WHITE);
                    }
                }
                let back = tr("Échap ou Maj+F11 : revenir à la fenêtre complète", "Esc or Shift+F11: back to the whole window");
                p.text(pos2(r.center().x, r.bottom() - 4.0), Align2::CENTER_BOTTOM, back, mono(12.0), col::DIM.gamma_multiply(alone));
            });
        }
    }

    /// The left column: the live feed, with its explanations and translation switches.
    fn feed_panel(&mut self, ctx: &egui::Context, fd: &FrameData, partial: Option<Vec<Span>>) {
        let FrameData { st_json, game_name, .. } = fd;
        // --- left: the live feed -----------------------------------------------------------------
        // the side panels' margins (8 across, 2 down; a central panel has 8 all round): the three columns' boxes
        // start and end on the same lines
        let feed_frame = egui::Frame::central_panel(&ctx.style()).inner_margin(Margin { left: 6, right: 2, top: 2, bottom: 2 });
        egui::CentralPanel::default().frame(feed_frame).show(ctx, |ui| {
            let mut explain = st_json["explain"].as_str().unwrap_or("off").to_string();
            if explain == "jp" && game_name != "green" {
                explain = "fr".into();
            }
            let mut pick: Option<&str> = None;
            let translate_on = st_json["translate"].as_bool().unwrap_or(true);
            let mut set_translate: Option<bool> = None;
            let jp_game = game_name == "green";
            let mut opts = vec![
                ("EN", "en", tr("au survol d'une ligne : une bulle en anglais dit ce qu'elle veut dire", "over a line: a bubble in English says what it means")),
                ("FR", "fr", tr("au survol d'une ligne : une bulle en français dit ce qu'elle veut dire", "over a line: a bubble in French says what it means")),
                ("off", "off", tr("pas de bulle au survol des lignes", "no bubble over the lines")),
            ];
            if jp_game {
                opts.insert(0, ("JP", "jp", tr("au survol d'une ligne : une bulle en japonais dit ce qu'elle veut dire", "over a line: a bubble in Japanese says what it means")));
            }
            let bar = |ui: &mut egui::Ui| (pick, set_translate) = Self::feed_bar(ui, &opts, &explain, translate_on);
            titled_bar(ui, vec![(tr("Flux en direct", "Live feed").into(), col::BLUE)], hex(0x3e5f8a), bar, |ui| {
                self.feed_view(ui, partial, &explain);
            });
            if let Some(code) = pick {
                self.set_explain(code);
            }
            if let Some(on) = set_translate {
                self.worker.st.lock().unwrap().set("translate", json!(on));
            }
        });
    }

    /// The feed box's bar (see `feed_panel`): the explanations' language among `opts`, and the translation's
    /// on / off when the translator is installed; (the explanations' code picked, the translation picked).
    fn feed_bar(ui: &mut egui::Ui, opts: &[(&str, &'static str, &str)], explain: &str, translate_on: bool) -> (Option<&'static str>, Option<bool>) {
        let mut pick = None;
        let mut set_translate = None;
        let items: Vec<(&str, bool, &str)> = opts.iter().map(|&(l, code, tip)| (l, explain == code, tip)).collect();
        if let Some(i) = toggles(ui, &items, col::CYAN) {
            pick = Some(opts[i].1);
        }
        ui.add_space(6.0);
        ui.label(RichText::new(tr("explications", "explanations")).font(mono(12.0)).color(col::DIM));
        if crate::translate::available() {
            ui.add_space(14.0);
            let tip = tr(
                "au survol d'une pensée ou d'un message de Claude écrit dans une autre langue : sa traduction dans la langue du panneau Partie (modèles Opus-MT, sur ce PC)",
                "over a thought or a message of Claude written in another language: its translation into the window's language (Opus-MT models, on this PC)",
            );
            if let Some(i) = toggles(ui, &[("on", translate_on, tip), ("off", !translate_on, tip)], col::CYAN) {
                set_translate = Some(i == 0);
            }
            ui.add_space(6.0);
            ui.label(RichText::new(tr("traduction", "translation")).font(mono(12.0)).color(col::DIM));
        }
        (pick, set_translate)
    }

    /// What is drawn over the window: the menus, the editor, the lists, the copy menu, the lightbox, the toast.
    fn overlays(&mut self, ctx: &egui::Context) {
        if self.menu.is_some() {
            self.menu_view(ctx);
        }
        if self.editor.is_some() {
            self.editor_view(ctx);
        }
        if self.font_menu.is_some() {
            self.font_view(ctx);
        }
        if self.pad_menu {
            self.pad_view(ctx);
        }
        if self.picker.is_some() {
            self.picker_view(ctx);
        }
        self.copy_menu_view(ctx);
        self.lightbox_view(ctx);
        self.toast_view(ctx);
    }
}
