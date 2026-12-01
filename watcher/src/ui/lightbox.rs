//! The feed's screenshots and text on a right click: their menus, the big picture over the feed, the toast.

use super::*;

/// A screenshot's right-click menu.
pub(super) fn shot_menu(ui: &mut egui::Ui, seq: u64, big: bool, act: &mut Option<ShotAct>) {
    ui.set_min_width(190.0);
    let item = |ui: &mut egui::Ui, t: &str| menu_item(ui, t).clicked();
    if !big && item(ui, tr("Agrandir", "Enlarge")) {
        *act = Some(ShotAct::Open(seq));
        ui.close_menu();
    }
    if item(ui, tr("Enregistrer sous…", "Save as…")) {
        *act = Some(ShotAct::Save(seq));
        ui.close_menu();
    }
    if item(ui, tr("Copier l'image", "Copy the picture")) {
        *act = Some(ShotAct::Copy(seq));
        ui.close_menu();
    }
}

impl App {
    pub(super) fn shot_act(&mut self, ctx: &egui::Context, a: ShotAct) {
        let seq = match a {
            ShotAct::Open(s) | ShotAct::Save(s) | ShotAct::Copy(s) => s,
        };
        let Some((_, [w, h], rgba)) = self.feed.iter().find(|i| i.seq == seq).and_then(|i| i.image.clone()) else { return };
        match a {
            ShotAct::Open(_) => self.lightbox = Some(seq),
            ShotAct::Save(_) => crate::shots::save(rgba, w, h, &sys::current_game(), self.worker.clone(), self.toast.clone(), self.hwnd),
            ShotAct::Copy(_) => {
                ctx.copy_image(egui::ColorImage::from_rgba_unmultiplied([w, h], &rgba));
                *self.toast.lock().unwrap() = Some((tr("capture copiée", "screenshot copied").into(), Instant::now()));
            }
        }
    }

    /// The "Copier" menu of a right click on selected feed text (the text was grabbed in the frame of the click).
    pub(super) fn copy_menu_view(&mut self, ctx: &egui::Context) {
        let Some((pos, text)) = &mut self.copy_menu else { return };
        if text.is_none() {
            let mut g = self.grab.lock().unwrap();
            if g.armed {
                return; // the copy is made at the end of this frame
            }
            match g.text.take().filter(|t| !t.trim().is_empty()) {
                Some(t) => *text = Some(t),
                None => {
                    drop(g);
                    self.copy_menu = None;
                    return;
                }
            }
        }
        let (pos, text) = (*pos, text.clone().unwrap_or_default());
        let lines = text.lines().count();
        let mut close = false;
        let area = egui::Area::new(egui::Id::new("copy-menu")).order(egui::Order::Foreground).fixed_pos(pos).show(ctx, |ui| {
            egui::Frame::menu(ui.style()).show(ui, |ui| {
                ui.set_min_width(170.0);
                let label = if lines > 1 { trf!("Copier ({lines} lignes)", "Copy ({lines} lines)") } else { tr("Copier", "Copy").to_string() };
                if menu_item(ui, &label).clicked() {
                    ctx.copy_text(text.clone());
                    close = true;
                }
            });
        });
        let outside = ctx.input(|i| i.pointer.any_pressed() && i.pointer.interact_pos().is_some_and(|p| !area.response.rect.contains(p)));
        if close || outside || ctx.input(|i| i.key_pressed(Key::Escape)) {
            self.copy_menu = None;
        }
    }

    /// A screenshot shown big over the feed (only the feed: the game and the team stay in view), in whole pixels.
    pub(super) fn lightbox_view(&mut self, ctx: &egui::Context) {
        let Some(seq) = self.lightbox else { return };
        let Some((tex, [w, h])) = self.feed.iter().find(|i| i.seq == seq).and_then(|i| i.image.as_ref()).map(|(t, s, _)| (t.id(), *s)) else {
            self.lightbox = None;
            return;
        };
        let area = self.feed_rect;
        let ppp = ctx.pixels_per_point();
        let fit = ((area.width() - 40.0) * ppp / w as f32).min((area.height() - 70.0) * ppp / h as f32) * 0.85; // a margin of feed around it
        let k = if fit >= 1.0 { fit.floor() } else { fit.max(0.1) };
        let size = vec2(w as f32 * k / ppp, h as f32 * k / ppp);
        let mut act: Option<ShotAct> = None;
        let mut close = false;
        egui::Area::new(egui::Id::new("lightbox")).order(egui::Order::Middle).fixed_pos(area.min).constrain(false).show(ctx, |ui| {
            let (r, resp) = ui.allocate_exact_size(area.size(), Sense::click());
            let p = ui.painter();
            p.rect_filled(r, 6.0, Color32::from_black_alpha(220));
            let img = Rect::from_center_size(r.center() - vec2(0.0, 12.0), size);
            p.image(tex, img, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
            p.rect_stroke(img.expand(3.0), 2.0, Stroke::new(1.5, hex(0x3e5f8a)), StrokeKind::Outside);
            p.text(
                pos2(r.center().x, img.bottom() + 22.0),
                Align2::CENTER_CENTER,
                {
                    let x = if k >= 1.0 { format!("{k:.0}") } else { format!("{k:.1}") };
                    trf!("x{x} · clic : fermer · clic droit : enregistrer / copier · Échap", "x{x} · click: close · right click: save / copy · Esc")
                },
                mono(12.0),
                col::DIM,
            );
            if resp.clicked() {
                close = true;
            }
            let row = Rect::from_min_size(pos2(r.right() - 60.0, r.top() + 10.0), vec2(40.0, 30.0));
            if close_cross(ui, row, "lightbox-close") {
                close = true;
            }
            resp.context_menu(|ui| shot_menu(ui, seq, true, &mut act));
        });
        if close || ctx.input(|i| i.key_pressed(Key::Escape)) {
            self.lightbox = None;
        }
        if let Some(a) = act {
            self.shot_act(ctx, a);
        }
    }

    /// "capture enregistrée : …" over the bottom of the feed, for 5 s.
    pub(super) fn toast_view(&mut self, ctx: &egui::Context) {
        let Some((msg, t)) = self.toast.lock().unwrap().clone() else { return };
        if t.elapsed().as_secs_f32() > 5.0 {
            *self.toast.lock().unwrap() = None;
            return;
        }
        let p = ctx.layer_painter(egui::LayerId::new(egui::Order::Tooltip, egui::Id::new("toast")));
        let g = p.layout_no_wrap(msg, mono(13.0), col::LIGHT);
        let r = Rect::from_center_size(pos2(self.feed_rect.center().x, self.feed_rect.bottom() - 24.0), g.size() + vec2(24.0, 12.0));
        p.rect(r, 6.0, hex(0x1d2733), Stroke::new(1.0, col::GREEN), StrokeKind::Inside);
        p.galley(r.center() - g.size() / 2.0, g, col::LIGHT);
    }
}
