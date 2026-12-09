//! The replay's player, in the order box's place while a recording plays (no order goes to a replay): play /
//! pause, a film's slider over the whole recording (its sessions marked, the parts a jump reaches at once a little
//! lighter), the time, the speed. A click or a drag on the slider jumps (the engine's `replay` op, `seek`); so do
//! the arrows: ← → 10 s, with Maj 1 min, with Ctrl 10 min; Espace pauses.

use super::*;

/// The pictures the indexer leaves beside the keyframes (runtime\replay-keys\<game>\<frame>-….webp): the list,
/// read again every 3 s (the indexer adds some), and the textures of those shown lately.
#[derive(Default)]
pub(super) struct Thumbs {
    game: String,
    list: Vec<(u64, std::path::PathBuf)>,
    read: Option<Instant>,
    tex: HashMap<u64, TextureHandle>,
}

/// Frames per second of the recordings (the Game Boy's; the GBA's and the DS's are within a hair of it).
const FPS: f64 = 59.7275;

/// Where the slider's knob is drawn: what the mouse drags, else the jump just asked (until the engine has taken it),
/// else the jump going on, else where the replay is.
fn shown_frame(rp: &Value, drag: Option<f64>, hold: Option<(f64, u64, Instant)>) -> f64 {
    let cut = rp["cut"].as_u64().unwrap_or(0);
    drag.or(hold.filter(|h| h.1 == cut && h.2.elapsed() < Duration::from_secs(2)).map(|h| h.0))
        .or(rp["seek"].as_f64())
        .unwrap_or_else(|| rp["frame"].as_f64().unwrap_or(0.0))
}

impl App {
    /// The player's row (see `order_panel`), laid out right to left: the session, the speed, the length, then
    /// play / pause, the time and the slider in what is left. Returns its height.
    pub(super) fn player_row(&mut self, ui: &mut egui::Ui, rp: &Value) -> f32 {
        let total = rp["total"].as_f64().unwrap_or(1.0).max(1.0);
        let b = |t: &str, c: Color32| RichText::new(t).font(mono(15.0)).color(c);
        let sessions = rp["sessions"].as_u64().unwrap_or(0);
        let session = rp["session"].as_u64().unwrap_or(0).min(sessions);
        ui.label(b(&format!("session {session} / {sessions}"), col::DIM));
        ui.add_space(6.0);
        let x = match rp["speed"].as_i64().unwrap_or(1) {
            0 => tr("max", "max").to_string(),
            n => format!("x{n}"),
        };
        let speed = key_button(ui, line_job(&x, mono(14.0), col::YELLOW), hex(0x161b22), hex(0x2c323c))
            .on_hover_text(tr("vitesse de la relecture (F9) : x1, x2, x3, x5, x10, max", "replay speed (F9): x1, x2, x3, x5, x10, max"));
        let mut h = speed.rect.height();
        if speed.clicked() {
            self.act(&ui.ctx().clone(), Act::Speed);
        }
        ui.add_space(10.0);
        ui.label(b(&fmt_t(total / FPS), col::LIGHT));
        ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
            let r = self.play_button(ui, rp);
            h = h.max(r.rect.height());
            ui.add_space(10.0);
            let at = shown_frame(rp, self.seek_drag, self.seek_hold);
            // the time where the knob is, and a jump's progress
            let time = match (rp["seek"].as_f64(), self.seek_drag) {
                (Some(to), None) => {
                    let from = rp["seek_from"].as_f64().unwrap_or(0.0);
                    let done = ((rp["frame"].as_f64().unwrap_or(from) - from) / (to - from).max(1.0)).clamp(0.0, 1.0);
                    trf!("{} · recherche {} %", "{} · seeking {}%", fmt_t(to / FPS), (done * 100.0) as u32)
                }
                _ => fmt_t(at / FPS),
            };
            // (a fixed width: the slider does not move while the time's digits change)
            let w = ui.fonts(|f| f.layout_no_wrap("000:00:00 · recherche 100 %".into(), mono(15.0), Color32::WHITE).size().x);
            let w = if rp["seek"].is_null() { ui.fonts(|f| f.layout_no_wrap("000:00:00".into(), mono(15.0), Color32::WHITE).size().x) } else { w };
            ui.allocate_ui_with_layout(vec2(w, h), Layout::left_to_right(Align::Center), |ui| {
                ui.label(b(&time, if rp["seek"].is_null() { col::GOLD } else { col::YELLOW }));
            });
            ui.add_space(12.0);
            self.timeline(ui, rp, total, at);
        });
        h
    }

    /// Play / pause (F2, Espace): a triangle or two bars, drawn (the fonts do not all have the signs).
    fn play_button(&mut self, ui: &mut egui::Ui, rp: &Value) -> egui::Response {
        let still = rp["paused"].as_bool().unwrap_or(false) || rp["ended"].as_bool().unwrap_or(false);
        let (rect, resp) = ui.allocate_exact_size(vec2(40.0, 30.0), Sense::click());
        let resp = resp.on_hover_text(if still { tr("lecture (Espace, F2)", "play (Space, F2)") } else { tr("pause (Espace, F2)", "pause (Space, F2)") });
        let (fill, edge) = if resp.hovered() { (hex(0x212834), hex(0x56617a)) } else { (hex(0x161b22), hex(0x2c323c)) };
        let p = ui.painter();
        p.rect(rect, 3.0, fill, Stroke::new(1.0, edge), StrokeKind::Inside);
        let c = rect.center();
        if still {
            let pts = vec![pos2(c.x - 5.0, c.y - 8.0), pos2(c.x + 8.0, c.y), pos2(c.x - 5.0, c.y + 8.0)];
            p.add(egui::Shape::convex_polygon(pts, col::GOLD, Stroke::NONE));
        } else {
            for dx in [-4.5, 4.5] {
                p.rect_filled(Rect::from_center_size(pos2(c.x + dx, c.y), vec2(4.0, 16.0)), 1.0, col::GOLD);
            }
        }
        if resp.clicked() {
            self.act(&ui.ctx().clone(), Act::Auto);
        }
        resp
    }

    /// The slider: the whole recording, the part played in gold, the sessions' starts marked, the parts a jump
    /// reaches at once (keyframes, sessions' starts) lighter than the rest; the mouse's time in a bubble.
    fn timeline(&mut self, ui: &mut egui::Ui, rp: &Value, total: f64, at: f64) {
        let w = (ui.available_width() - 6.0).max(60.0);
        let (rect, resp) = ui.allocate_exact_size(vec2(w, 30.0), Sense::click_and_drag());
        let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand);
        let track = Rect::from_center_size(rect.center(), vec2(rect.width() - 16.0, 6.0));
        if self.snapshot.is_some() {
            // test: where the slider is (points), for _CLICK / _HOVER
            let _ = std::fs::write(sys::runtime().join("snapshot-timeline.txt"), format!("{} {} {} {} ppp {}", track.left(), track.right(), track.center().y, rect.height(), ui.ctx().pixels_per_point()));
        }
        let x_of = |fr: f64| track.left() + (fr / total).clamp(0.0, 1.0) as f32 * track.width();
        let fr_of = |x: f32| (((x - track.left()) / track.width()).clamp(0.0, 1.0) as f64 * total).round();
        let p = ui.painter();
        p.rect_filled(track, 3.0, hex(0x2c323c));
        for span in rp["ready"].as_array().into_iter().flatten() {
            let (a, z) = (span[0].as_f64().unwrap_or(0.0), span[1].as_f64().unwrap_or(0.0));
            let r = Rect::from_min_max(pos2(x_of(a), track.top()), pos2(x_of(z).max(x_of(a) + 1.0), track.bottom()));
            p.rect_filled(r, 3.0, hex(0x4b5263));
        }
        p.rect_filled(Rect::from_min_max(track.min, pos2(x_of(at), track.bottom())), 3.0, hex(0xc9a227));
        let starts: Vec<f64> = rp["starts"].as_array().into_iter().flatten().filter_map(|v| v.as_f64()).collect();
        if starts.len() <= 300 {
            for s in starts.iter().skip(1) {
                let x = x_of(*s).round() + 0.5;
                p.line_segment([pos2(x, track.top() - 4.0), pos2(x, track.bottom() + 4.0)], Stroke::new(1.0, hex(0x7f8796)));
            }
        }
        let active = resp.hovered() || resp.dragged() || self.seek_drag.is_some();
        p.circle(pos2(x_of(at), track.center().y), if active { 8.0 } else { 6.5 }, col::GOLD, Stroke::new(1.5, hex(0x0d1117)));
        // the mouse's time, and whether a jump there is quick
        if let Some(pos) = resp.hover_pos().or(resp.interact_pointer_pos()) {
            let fr = fr_of(pos.x);
            let s = starts.iter().rposition(|v| *v <= fr).map_or(1, |i| i + 1);
            let quick = rp["ready"].as_array().into_iter().flatten().any(|r| r[0].as_f64().unwrap_or(0.0) <= fr && fr <= r[1].as_f64().unwrap_or(0.0));
            let indexing = rp["indexing"].as_bool().unwrap_or(false);
            // the picture of the keyframe at or just before (none where the recording is not indexed yet)
            let every = rp["every"].as_f64().unwrap_or(3600.0);
            let thumb = self.thumb_at(ui.ctx(), fr as u64).filter(|(_, f)| fr - (*f as f64) <= every + 60.0);
            resp.clone().on_hover_ui_at_pointer(|ui| {
                if let Some((tex, _)) = &thumb {
                    let [w, h] = tex.size();
                    let k = 240.0 / w.max(1) as f32;
                    ui.image(egui::load::SizedTexture::new(tex.id(), vec2(240.0, h as f32 * k)));
                }
                ui.label(RichText::new(format!("{} · session {s}", fmt_t(fr / FPS))).font(mono(14.0)).color(col::GOLD));
                if !quick {
                    ui.label(RichText::new(if indexing {
                        tr("pas encore indexé : le saut prend plus de temps (indexation en cours)", "not indexed yet: the jump takes longer (indexing under way)")
                    } else {
                        tr("le saut rejoue le chemin depuis le point le plus proche", "the jump plays the way from the nearest point")
                    }).font(mono(13.0)).color(col::DIM));
                }
            });
        }
        if resp.dragged() || resp.drag_started() {
            if let Some(pos) = resp.interact_pointer_pos() {
                self.seek_drag = Some(fr_of(pos.x));
            }
        }
        let released = resp.drag_stopped() || resp.clicked();
        if released {
            let fr = resp.interact_pointer_pos().map(|p| fr_of(p.x)).or(self.seek_drag);
            self.seek_drag = None;
            if let Some(fr) = fr {
                self.seek_to(rp, fr);
            }
        }
    }

    /// The picture of the last keyframe at or before frame `fr`, and that keyframe's frame.
    fn thumb_at(&mut self, ctx: &egui::Context, fr: u64) -> Option<(TextureHandle, u64)> {
        let game = self.worker.replay_name()?;
        let t = &mut self.thumbs;
        if t.game != game || t.read.is_none_or(|r| r.elapsed() > Duration::from_secs(3)) {
            if t.game != game {
                t.tex.clear();
            }
            t.game = game.clone();
            t.read = Some(Instant::now());
            let dir = sys::runtime().join("replay-keys").join(&game);
            t.list = std::fs::read_dir(dir)
                .into_iter()
                .flatten()
                .flatten()
                .filter_map(|e| {
                    let name = e.file_name().to_string_lossy().to_string();
                    let f = name.strip_suffix(".webp")?.split('-').next()?.parse::<u64>().ok()?;
                    Some((f, e.path()))
                })
                .collect();
            t.list.sort();
        }
        let i = t.list.partition_point(|(f, _)| *f <= fr);
        let (f, path) = t.list.get(i.checked_sub(1)?)?.clone();
        if !t.tex.contains_key(&f) {
            if t.tex.len() > 48 {
                t.tex.clear();
            }
            let img = image::open(&path).ok()?.to_rgba8();
            let ci = egui::ColorImage::from_rgba_unmultiplied([img.width() as usize, img.height() as usize], img.as_raw());
            t.tex.insert(f, ctx.load_texture(format!("replay-thumb-{f}"), ci, egui::TextureOptions::NEAREST));
        }
        Some((t.tex[&f].clone(), f))
    }

    /// A jump of the replay to frame `fr` (kept on the slider until the engine has taken it).
    pub(super) fn seek_to(&mut self, rp: &Value, fr: f64) {
        let fr = fr.clamp(0.0, rp["total"].as_f64().unwrap_or(0.0)).round();
        self.seek_hold = Some((fr, rp["cut"].as_u64().unwrap_or(0), Instant::now()));
        self.worker.replay_ctl(json!({"seek": fr as u64}));
    }

    /// The player's keys (see `keys`): Espace pauses, ← → jump 10 s (Maj: 1 min, Ctrl: 10 min).
    pub(super) fn player_keys(&mut self, ctx: &egui::Context) {
        // (taken from the events themselves, whatever their modifiers, then removed: nothing else gets them)
        let presses: Vec<(Key, egui::Modifiers)> = ctx.input_mut(|i| {
            let wanted = |k: &Key| matches!(k, Key::Space | Key::ArrowLeft | Key::ArrowRight);
            let out = i.events.iter().filter_map(|e| match e {
                egui::Event::Key { key, pressed: true, modifiers, .. } if wanted(key) => Some((*key, *modifiers)),
                _ => None,
            }).collect();
            i.events.retain(|e| !matches!(e, egui::Event::Key { key, .. } if wanted(key)));
            out
        });
        for (key, m) in presses {
            if key == Key::Space {
                self.act(ctx, Act::Auto);
                continue;
            }
            let rp = self.dash.lock().unwrap().game["replay"].clone();
            if !rp.is_object() {
                return;
            }
            let step = if m.ctrl || m.command { 600.0 } else if m.shift { 60.0 } else { 10.0 } * FPS;
            let at = shown_frame(&rp, None, self.seek_hold);
            self.seek_to(&rp, if key == Key::ArrowRight { at + step } else { at - step });
        }
    }
}
