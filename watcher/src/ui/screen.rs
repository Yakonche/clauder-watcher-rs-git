//! The game's screen in the window: one texture per screen (a DS has two), each picture put up when its time comes
//! (`stream`), and where each screen goes in its box.

use super::filters::{How, Pic};
use super::stream::Want;
use super::*;

/// The largest scale of a DS's 3D graphics (the engine's games.HD_MAX).
const HD_MAX: usize = crate::sys::HD_MAX;

/// The game's picture: its screens (top, bottom), each `size` console pixels.
#[derive(Default)]
pub(super) struct Screen {
    parts: Vec<TextureHandle>,
    pub size: (usize, usize),
    /// each screen's picture as received, and how many times the console's size it is
    pub pics: [Option<Arc<Pic>>; 2],
    pub scale: usize,
}

impl Screen {
    pub fn ds(&self) -> bool {
        self.parts.len() == 2
    }

    /// A screen's console pixels (before the first picture: a GBA's).
    fn px(&self) -> egui::Vec2 {
        if self.parts.is_empty() { vec2(240.0, 160.0) } else { vec2(self.size.0 as f32, self.size.1 as f32) }
    }
}

/// Where a game's screens go in a box: each one's place from the top left of the box, and all of them together.
#[derive(Clone, Debug, PartialEq)]
pub(super) struct Fit {
    pub parts: Vec<Rect>,
    pub size: egui::Vec2,
    /// screen pixels per console pixel
    pub k: usize,
}

/// `n` screens of `px` console pixels in a box `room` points big: whole multiples of the console's pixels (sharp),
/// in the middle. Two of them (a DS's, the top one first) are side by side when they are as big that way (in a wide
/// box: no black bars beside them, and the height under them left to the boxes below), else one above the other.
pub(super) fn screen_fit(px: egui::Vec2, n: usize, room: egui::Vec2, ppp: f32) -> Fit {
    // (side by side: 6 console pixels between the screens)
    const APART: f32 = 6.0;
    let k_of = |w: f32, h: f32| ((room.x * ppp / w).min(room.y * ppp / h) + 0.001).floor().max(1.0);
    let whole = |across: bool| match (n, across) {
        (2, true) => vec2(2.0 * px.x + APART, px.y),
        (2, false) => vec2(px.x, 2.0 * px.y),
        _ => px,
    };
    let (row, col) = (k_of(whole(true).x, whole(true).y), k_of(whole(false).x, whole(false).y));
    let across = n == 2 && row >= col;
    let k = if across { row } else { col };
    let size = whole(across) * k / ppp;
    // (on whole screen pixels, or a picture as big as its place would be drawn blurred)
    let snap = |v: f32| (v * ppp).round() / ppp;
    let first = pos2(snap((room.x - size.x) / 2.0), snap(((room.y - size.y) / 2.0).max(0.0)));
    let step = if across { vec2((px.x + APART) * k / ppp, 0.0) } else { vec2(0.0, px.y * k / ppp) };
    let parts = (0..n).map(|i| Rect::from_min_size(first + step * i as f32, px * k / ppp)).collect();
    Fit { parts, size, k: k as usize }
}

/// A look's lines drawn over a picture of `w` x `h` console pixels shown in `r`: the LCD's grid, a television's lines.
pub(super) fn look_lines(p: &egui::Painter, r: Rect, (w, h): (usize, usize), look: &str, ppp: f32) {
    let cell = r.width() / w.max(1) as f32;
    let k = cell * ppp;
    if look.ends_with("grille") && k >= 3.0 {
        let line = Stroke::new((cell * 0.16).max(1.0 / ppp), Color32::from_black_alpha(105));
        for i in 1..w {
            let x = r.left() + i as f32 * cell;
            p.line_segment([pos2(x, r.top()), pos2(x, r.bottom())], line);
        }
        for i in 1..h {
            let y = r.top() + i as f32 * cell;
            p.line_segment([pos2(r.left(), y), pos2(r.right(), y)], line);
        }
    } else if look == "lignes" && k >= 2.0 {
        let dark = (cell / 3.0).max(1.0 / ppp);
        for i in 0..h {
            let y = r.top() + (i + 1) as f32 * cell - dark;
            p.rect_filled(Rect::from_min_size(pos2(r.left(), y), vec2(r.width(), dark)), 0.0, Color32::from_black_alpha(115));
        }
    }
}

impl App {
    /// The engine's new picture, if any, and the textures shown; the scale asked of a DS's 3D graphics.
    pub(super) fn update_screen(&mut self, ctx: &egui::Context) {
        // the scale each screen was shown at in the frame before
        let shown = std::mem::take(&mut self.shown_k);
        let (how, smooth) = {
            let st = self.worker.st.lock().unwrap();
            (How { look: st.str("look"), hd: st.flag("hd3d"), ..Default::default() }, st.0["smooth"].as_u64().unwrap_or(0) as usize)
        };
        // (the display menu shows an example of it, wanted or not)
        let hd = (how.hd && !filters::pixel_art(&how.look)) || self.picker == Some(Pick::Look);
        let want = if hd { shown[0].max(shown[1]).clamp(1, HD_MAX) } else { 1 };
        self.worker.want_hd(want);
        *self.stream.want.lock().unwrap() = Want { how, shown, smooth };
        self.paints += 1;
        let now = Instant::now();
        // (the screen's own rate: a paint that waited for something else does not count)
        let since = now.duration_since(self.painted).as_secs_f64();
        self.painted = now;
        if (0.6..1.6).contains(&(since / self.refresh)) {
            self.refresh += (since - self.refresh) * 0.05;
        } else {
            self.refresh = (self.refresh + (since - self.refresh) * 0.01).clamp(1.0 / 250.0, 1.0 / 30.0);
        }
        let mut fresh = [None, None];
        let count = {
            let mut out = self.stream.out.lock().unwrap();
            if out.screens > 0 {
                self.screen.pics = out.pics.clone();
                (self.screen.scale, self.screen.size) = (out.scale, out.size);
                self.screen.parts.truncate(out.screens);
                for (i, f) in fresh.iter_mut().enumerate().take(out.screens) {
                    *f = out.due(i, now, self.refresh);
                }
            }
            self.bars = out.bars(now);
            out.count
        };
        for (i, r) in fresh.into_iter().enumerate() {
            let Some(r) = r else { continue };
            let opt = if r.soft { TextureOptions::LINEAR } else { TextureOptions::NEAREST };
            self.shown[i] += 1;
            self.made += r.made as u32;
            if let Ok(to) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_TRACE") {
                // test: a line for each picture shown: the screen, when it was due and when it is put up (ms), made or not
                use std::io::Write;
                let ms = |t: Instant| t.duration_since(self.started).as_secs_f64() * 1000.0;
                if let Ok(mut f) = std::fs::OpenOptions::new().append(true).create(true).open(to) {
                    let _ = writeln!(f, "{i} {:.2} {:.2} {}", ms(r.at), ms(now), r.made as u8);
                }
            }
            if let Some(tex) = self.screen.parts.get_mut(i) {
                tex.set(r.img, opt);
            } else if self.screen.parts.len() == i {
                self.screen.parts.push(ctx.load_texture(format!("screen{i}"), r.img, opt));
            }
        }
        let dt = self.fps_t0.elapsed().as_secs_f32();
        if dt >= 1.0 {
            // (the window's own rate, the game's, and how many different pictures were shown when some were made)
            let (paints, game) = (self.paints as f32 / dt, count.saturating_sub(self.fps_frames0) as f32 / dt);
            let mut text = trf!("écran {paints:.0} img/s · jeu {game:.0} fps", "screen {paints:.0} fps · game {game:.0} fps");
            if self.made > 0 {
                let n = self.shown[0].max(self.shown[1]) as f32 / dt;
                text += &trf!(" · fluide {n:.0}", " · smooth {n:.0}");
            }
            self.dash.lock().unwrap().fps_text = text;
            (self.shown, self.made, self.paints) = ([0; 2], 0, 0);
            self.fps_t0 = Instant::now();
            self.fps_frames0 = count;
        }
    }

    /// The screens (0 the top or only one, 1 a DS's bottom one) box `pane` shows, `mode` being the setting
    /// `ds_screens`.
    pub(super) fn screens_of(&self, pane: Pane, mode: &str) -> Vec<usize> {
        match (self.screen.ds(), pane, mode) {
            (false, Pane::Screen, _) => vec![0],
            (true, Pane::Screen, "split" | "top") => vec![0],
            (true, Pane::Screen, "bottom") => vec![1],
            (true, Pane::Screen, _) => vec![0, 1],
            (true, Pane::Screen2, "split") => vec![1],
            _ => vec![],
        }
    }

    /// `n` of the game's screens in a box `room` big.
    pub(super) fn fit(&self, n: usize, room: egui::Vec2, ppp: f32) -> Fit {
        screen_fit(self.screen.px(), n, room, ppp)
    }

    /// Screen `i` drawn at `r`, `k` screen pixels per console pixel (its final size: it may be sliding there).
    pub(super) fn draw_screen(&mut self, p: &egui::Painter, i: usize, r: Rect, k: usize) {
        self.shown_k[i] = self.shown_k[i].max(k);
        p.rect_filled(r, 0.0, Color32::BLACK);
        if plain() {
            p.rect_filled(r, 0.0, hex(0x161b22));
            p.text(r.center(), Align2::CENTER_CENTER, tr("écran du jeu", "game screen"), FontId::new(15.0, FontFamily::Proportional), col::DIM);
        } else if let Some(part) = self.screen.parts.get(i) {
            p.image(part.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
        }
    }

    /// The game screen's box (or one of a DS's two), with the display filter; a DS's bottom screen takes the mouse.
    pub(super) fn screen_view(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, fd: &FrameData, at: &Placed) {
        let ppp = ctx.pixels_per_point();
        let (body, _) = ui.allocate_exact_size(ui.available_size(), Sense::hover());
        let which = self.screens_of(at.pane, fd.st_json["ds_screens"].as_str().unwrap_or("both"));
        // (while the boxes slide from one layout to another, each screen goes smoothly from its place in one to its
        // place in the other)
        let chrome = at.rect.size() - body.size();
        let inset = body.min - at.rect.min;
        let of = |r: Rect| {
            let fit = self.fit(which.len(), r.size() - chrome, ppp);
            let parts: Vec<Rect> = fit.parts.iter().map(|p| p.translate(r.min.to_vec2() + inset)).collect();
            (parts, fit.k)
        };
        let (to, k) = of(at.to);
        let parts = if at.t < 1.0 { of(at.from).0.iter().zip(&to).map(|(a, b)| lerp_rect(*a, *b, at.t)).collect() } else { to };
        let look = fd.st_json["look"].as_str().unwrap_or("net").to_string();
        for (&i, &r) in which.iter().zip(&parts) {
            self.draw_screen(ui.painter(), i, r, k);
            self.screen_at.retain(|p| p.0 != i);
            self.screen_at.push((i, r));
            // (with a filter that draws the pixels its own way there are no lines to draw)
            look_lines(ui.painter(), r, (self.screen.px().x as usize, self.screen.px().y as usize), &look, ppp);
            if i == 1 && fd.game["stylus"].as_bool().unwrap_or(false) && !fd.replaying {
                self.stylus_at(ui, ctx, r);
            }
        }
    }

    /// A DS's bottom screen, shown at `r`, takes the mouse as its stylus (button held = stylus down, wherever it goes).
    fn stylus_at(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, r: Rect) {
        let resp = ui.interact(r, egui::Id::new("ds-stylus"), Sense::click_and_drag()).on_hover_cursor(egui::CursorIcon::Crosshair).on_hover_text(tr(
            "écran tactile : clique ou trace avec la souris, c'est le stylet (l'agent se met en pause)",
            "touch screen: click or draw with the mouse, it is the stylus (the agent pauses)",
        ));
        if !resp.is_pointer_button_down_on() {
            return;
        }
        if let Some(p) = ctx.pointer_latest_pos() {
            let x = ((p.x - r.left()) / r.width() * 256.0).clamp(0.0, 255.0) as i64;
            let y = ((p.y - r.top()) / r.height() * 192.0).clamp(0.0, 191.0) as i64;
            self.stylus_now = Some((x, y));
        }
    }

    /// The game screen alone over everything (Maj+F11), growing from its place in the window.
    pub(super) fn solo_screen(&mut self, ctx: &egui::Context, fd: &FrameData) {
        let secs = self.move_secs();
        let alone = ctx.animate_bool_with_time_and_easing(egui::Id::new("screen-alone"), self.solo, secs, egui::emath::easing::cubic_in_out);
        if alone <= 0.0 {
            return;
        }
        let total = ctx.screen_rect();
        let mode = fd.st_json["ds_screens"].as_str().unwrap_or("both").to_string();
        egui::Area::new(egui::Id::new("solo-screen")).order(egui::Order::Foreground).fixed_pos(total.min).show(ctx, |ui| {
            let (r, _) = ui.allocate_exact_size(total.size(), if self.solo { Sense::click() } else { Sense::hover() });
            let p = ui.painter().clone();
            p.rect_filled(r, 0.0, Color32::BLACK.gamma_multiply(alone));
            // (a DS's screens apart in the window are together here)
            let which = self.screens_of(Pane::Screen, if mode == "split" { "both" } else { &mode });
            let fit = self.fit(which.len(), r.size() - vec2(0.0, 22.0), ctx.pixels_per_point());
            for (&i, to) in which.iter().zip(&fit.parts) {
                let to = to.translate(r.min.to_vec2());
                let from = self.screen_at.iter().find(|q| q.0 == i).map_or(to, |q| q.1);
                self.draw_screen(&p, i, lerp_rect(from, to, alone), fit.k);
            }
            let back = tr("Échap ou Maj+F11 : revenir à la fenêtre complète", "Esc or Shift+F11: back to the whole window");
            p.text(pos2(r.center().x, r.bottom() - 4.0), Align2::CENTER_BOTTOM, back, mono(12.0), col::DIM.gamma_multiply(alone));
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn screens_are_whole_multiples_and_side_by_side_only_when_as_big() {
        let ds = vec2(256.0, 192.0);
        let tall = screen_fit(ds, 2, vec2(440.0, 440.0), 2.0);
        assert_eq!((tall.k, tall.parts[0].min.x), (2, tall.parts[1].min.x));
        assert_eq!(tall.parts[1].top(), tall.parts[0].bottom());
        let wide = screen_fit(ds, 2, vec2(780.0, 640.0), 2.0);
        assert_eq!((wide.k, wide.parts[0].min.y), (3, wide.parts[1].min.y));
        assert_eq!(wide.parts[1].left() - wide.parts[0].right(), 9.0);
        let one = screen_fit(vec2(240.0, 160.0), 1, vec2(500.0, 400.0), 2.0);
        assert_eq!((one.k, one.size), (4, vec2(480.0, 320.0)));
        assert_eq!(one.parts[0].center(), pos2(250.0, 200.0));
        // (a box smaller than the console's screen: its own size, never nothing)
        assert_eq!(screen_fit(ds, 1, vec2(50.0, 50.0), 1.0).k, 1);
    }
}
