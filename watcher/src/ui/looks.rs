//! The display menu (F6): the filters of the game screen, its smoothness and a DS's 3D graphics, each with an example picture. The
//! examples are all the same place of the same moment of the game, taken when the menu opens.

use super::filters::{How, Pic};
use super::*;

/// Display filters of the game screen (setting `look`): (name, label, note, English label, English note). Only
/// what the owner sees: the agent's screenshots stay sharp, in the game's own colours.
pub(super) const LOOKS: [(&str, &str, &str, &str, &str); 9] = [
    ("net", "Net", "Pixels exacts, tels que le jeu les envoie", "Sharp", "Exact pixels, as the game sends them"),
    ("lisse", "Lissé", "Pixels fondus entre eux : moins d'escaliers, plus flou", "Smooth", "Pixels blended together: fewer jaggies, blurrier"),
    ("scale", "Pixel art : Scale2x", "Escaliers adoucis, contours restés nets, aucune couleur ajoutée", "Pixel art: Scale2x", "Softer jaggies, crisp outlines, no colour added"),
    ("hqx", "Pixel art : HQx", "Contours redessinés et légèrement fondus", "Pixel art: HQx", "Outlines redrawn and slightly blended"),
    ("xbrz", "Pixel art : xBRZ", "Contours redessinés en courbes, comme un dessin", "Pixel art: xBRZ", "Outlines redrawn as curves, like a drawing"),
    ("grille", "Grille LCD", "La grille noire entre les pixels d'un écran de console", "LCD grid", "The black grid between a console screen's pixels"),
    ("lignes", "Lignes", "Lignes sombres horizontales, comme sur une télé", "Scanlines", "Dark horizontal lines, as on a TV"),
    ("lcd", "Couleurs d'époque", "Plus douces et plus sombres, comme l'écran d'une GBA / GBC", "Period colours", "Softer and darker, like a GBA / GBC screen"),
    ("lcd-grille", "Couleurs d'époque + grille", "Les deux : le plus proche d'une vraie console", "Period colours + grid", "Both: the closest to a real console"),
];

/// A DS's 3D graphics (setting `hd3d`): (on, label, note, English label, English note).
const HD3D: [(bool, &str, &str, &str, &str); 2] = [
    (true, "3D en haute définition", "Dessinée par la carte graphique, à la taille de l'écran (sauf avec un filtre pixel art)", "High-definition 3D", "Drawn by the graphics card, at the screen's size (not with a pixel art filter)"),
    (false, "3D d'origine", "À la définition de la console, avec ses escaliers", "Original 3D", "At the console's definition, with its jaggies"),
];

/// Pictures made between the game's own (setting `smooth`): (a second, label, note, English label, English note).
const SMOOTH: [(u64, &str, &str, &str, &str); 3] = [
    (0, "Origine", "Les images du jeu, telles quelles (30 par seconde en marchant sur DS)", "Original", "The game's own pictures (30 a second while walking on a DS)"),
    (60, "60 images/s", "Images ajoutées pour les jeux sous 60 ; vues 3 centièmes de seconde plus tard", "60 pictures/s", "Pictures added to the games below 60; seen 3 hundredths of a second later"),
    (120, "120 images/s", "Pour un écran 120 Hz, GBA comprise ; vues 2 à 4 centièmes plus tard", "120 pictures/s", "For a 120 Hz screen, GBA included; seen 2 to 4 hundredths later"),
];

/// An example picture's size on the menu's cards (points).
const CARD_PIC: egui::Vec2 = vec2(240.0, 150.0);

/// The example pictures: the place shown, and the texture of each display.
pub(super) struct Samples {
    /// the middle of the game's screen when the menu opened, and how many times the console's size it is
    pic: Pic,
    k: usize,
    /// a wider part of the same place, which moves on the `SMOOTH` cards
    wide: Pic,
    tex: HashMap<String, TextureHandle>,
}

impl App {
    /// The place the examples show: the middle of the game screen (a DS: of the one shown), as many console pixels
    /// as a card holds at `n` screen pixels each. None before the game's first picture.
    fn sample(&self, n: usize, ppp: f32) -> Option<Samples> {
        let below = self.screen.ds() && self.worker.st.lock().unwrap().str("ds_screens") == "bottom";
        let pic = self.screen.pics[below as usize].as_ref()?;
        let k = self.screen.scale;
        let (cw, ch) = (pic.w / k, pic.h / k);
        let fit = |pt: f32, max: usize| ((pt * ppp) as usize / n).clamp(8, max);
        let (w, h) = (fit(CARD_PIC.x, cw), fit(CARD_PIC.y, ch));
        let (x, y) = ((cw - w) / 2, (ch - h) / 2);
        let ww = (w + w / 3).min(cw);
        let wide = pic.crop((cw - ww) / 2 * k, y * k, ww * k, h * k);
        Some(Samples { pic: pic.crop(x * k, y * k, w * k, h * k), k, wide, tex: HashMap::new() })
    }

    /// The filters and the 3D's two ways, with their examples (arrows + Entrée, or a click; Échap or F6 closes it).
    pub(super) fn look_view(&mut self, ctx: &egui::Context) {
        App::shade(ctx, "picker-shade", 160);
        let ppp = ctx.pixels_per_point();
        // (4 screen pixels per console pixel on a 200 % display: enough for every filter to show)
        let n = ((2.0 * ppp) as usize).max(3);
        // taken once, again when the high definition picture asked for the menu comes in, or while there is nothing
        // to see (a fade to black)
        let plain_pic = |s: &Samples| s.pic.rgb.chunks_exact(3).all(|p| p == &s.pic.rgb[..3]);
        let hd_now = self.screen.scale > 1;
        if self.samples.as_ref().is_none_or(|s| (s.k == 1 && hd_now) || plain_pic(s)) {
            self.samples = self.sample(n, ppp);
        }
        let has_hd = self.dash.lock().unwrap().game["hd"].is_i64();
        let (cur, hd, smooth) = {
            let st = self.worker.st.lock().unwrap();
            (st.str("look"), st.flag("hd3d"), st.0["smooth"].as_u64().unwrap_or(0))
        };
        let screen = ctx.screen_rect().size();
        let gap = 10.0;
        let card_w = CARD_PIC.x + 12.0;
        let cols = (((screen.x - 80.0 + gap) / (card_w + gap)) as usize).clamp(1, 5);
        let rows = rows(cols, has_hd);
        let count = rows.iter().map(|r| r.len()).sum::<usize>();
        let (mut close, left, right, up, down, enter) = ctx.input(|i| {
            let any = |keys: &[Key]| keys.iter().any(|k| i.key_pressed(*k));
            (
                any(&[Key::Escape]),
                any(&[Key::ArrowLeft, Key::Q, Key::A]),
                any(&[Key::ArrowRight, Key::D]),
                any(&[Key::ArrowUp, Key::Z, Key::W]),
                any(&[Key::ArrowDown, Key::S]),
                i.key_pressed(Key::Enter),
            )
        });
        // (F6 again; not the press that has just opened it)
        if !std::mem::take(&mut self.picker_new) && ctx.input(|i| i.key_pressed(Key::F6)) {
            close = true;
        }
        // nothing typed may land in the order box while the menu is up
        ctx.memory_mut(|m| {
            if let Some(id) = m.focused() {
                m.surrender_focus(id);
            }
        });
        let before = self.picker_hl;
        self.picker_hl = moved(self.picker_hl.min(count - 1), (left, right, up, down), &rows);
        let follow = self.picker_hl != before;
        let mut chosen = enter.then_some(self.picker_hl);
        let (title, help) = self.picker_text(Pick::Look);
        egui::Area::new(egui::Id::new("looks")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, col::MAG)).corner_radius(10).inner_margin(Margin::same(18)).show(ui, |ui| {
                let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
                ui.set_width(cols as f32 * (card_w + gap) - gap + 12.0);
                let t = ui.label(RichText::new(title).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(col::MAG)).rect;
                if close_cross(ui, t, "looks-close") {
                    close = true;
                }
                ui.label(RichText::new(help).font(prop(14.0)).color(col::GREY));
                ui.add_space(8.0);
                egui::ScrollArea::vertical().max_height((screen.y - 190.0).max(200.0)).auto_shrink([false, true]).show(ui, |ui| {
                    ui.spacing_mut().item_spacing = vec2(gap, gap);
                    let bold = |text: &str| RichText::new(text).font(FontId::new(16.0, FontFamily::Name("bold".into()))).color(col::MAG);
                    for row in &rows {
                        if row.start == SMOOTH_AT || row.start == HD_AT {
                            ui.horizontal(|ui| {
                                if row.start == SMOOTH_AT {
                                    ui.label(bold(tr("Fluidité", "Smoothness")));
                                }
                                if row.contains(&HD_AT) {
                                    // (over its own cards, on the row of the others)
                                    ui.add_space((((HD_AT - row.start) as f32) * (card_w + gap) - ui.min_rect().width() - if row.start < HD_AT { gap } else { 0.0 }).max(0.0));
                                    ui.label(bold(tr("Graphismes 3D des jeux DS", "The DS games' 3D graphics")));
                                }
                            });
                        }
                        ui.horizontal_top(|ui| {
                            for i in row.clone() {
                                let resp = self.look_card(ui, i, (&cur, hd, smooth), n);
                                if resp.hovered() && ui.input(|i| i.pointer.delta() != egui::Vec2::ZERO) {
                                    self.picker_hl = i;
                                }
                                if resp.clicked() {
                                    chosen = Some(i);
                                }
                                if follow && i == self.picker_hl {
                                    resp.scroll_to_me(None);
                                }
                            }
                        });
                    }
                });
                ui.add_space(8.0);
                ui.label(RichText::new(tr("Les flèches puis Entrée, ou un clic · Échap pour fermer", "The arrows then Enter, or a click · Esc to close")).font(prop(13.0)).color(col::DIM));
            });
        });
        match chosen {
            Some(i) if i < LOOKS.len() => {
                self.choose(Pick::Look, i);
                close = true;
            }
            // (these: the menu stays, its examples change)
            Some(i) if i < HD_AT => self.worker.st.lock().unwrap().set("smooth", json!(SMOOTH[i - SMOOTH_AT].0)),
            Some(i) => self.worker.st.lock().unwrap().set("hd3d", json!(HD3D[i - HD_AT].0)),
            None => {}
        }
        if close {
            self.picker = None;
            self.samples = None;
        }
    }

    /// One display's card: its example, its name, what it does. `cur`: the settings now (filter, 3D, pictures a second).
    fn look_card(&mut self, ui: &mut egui::Ui, i: usize, cur: (&str, bool, u64), n: usize) -> egui::Response {
        let (look, hd, on, label, note) = if i < LOOKS.len() {
            let (v, l, t, le, te) = LOOKS[i];
            (v, cur.1, cur.0 == v, tr(l, le), tr(t, te))
        } else if i < HD_AT {
            let (v, l, t, le, te) = SMOOTH[i - SMOOTH_AT];
            ("net", cur.1, cur.2 == v, tr(l, le), tr(t, te))
        } else {
            let (v, l, t, le, te) = HD3D[i - HD_AT];
            ("net", v, cur.1 == v, tr(l, le), tr(t, te))
        };
        let (rect, resp) = ui.allocate_exact_size(vec2(CARD_PIC.x + 12.0, CARD_PIC.y + 68.0), Sense::click());
        let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand);
        if !ui.is_rect_visible(rect) {
            return resp;
        }
        let p = ui.painter().clone();
        p.rect_filled(rect, 6.0, if i == self.picker_hl { hex(0x2a2f38) } else { hex(0x161b22) });
        let frame = Rect::from_min_size(rect.min + vec2(6.0, 6.0), CARD_PIC);
        p.rect_filled(frame, 2.0, Color32::BLACK);
        let ppp = ui.ctx().pixels_per_point();
        let gba = self.screen.size.0 >= 240;
        if let Some(s) = self.samples.as_mut().filter(|_| !plain() && (SMOOTH_AT..HD_AT).contains(&i)) {
            // the place going from side to side, moved as many times a second as the card says
            let tex = s.tex.entry(format!("wide {hd}")).or_insert_with(|| {
                let (img, smooth) = filters::draw(&s.wide, s.k, &How { look: "net".into(), hd, shown: n, gba });
                ui.ctx().load_texture(format!("look-wide-{hd}"), img, if smooth { TextureOptions::LINEAR } else { TextureOptions::NEAREST })
            });
            let own = if self.screen.ds() || !gba { 30.0 } else { 60.0 };
            let rate = [own, 60.0, 120.0][i - SMOOTH_AT];
            let time = (ui.input(|i| i.time) * rate).floor() / rate;
            let size = vec2((s.wide.w / s.k * n) as f32, (s.wide.h / s.k * n) as f32) / ppp;
            let room = (size.x - frame.width()).max(0.0);
            // (at the pace of a walk: 60 of the console's pixels a second)
            let trip = (time * 60.0 * n as f64 / ppp as f64) as f32 / room.max(1.0) % 2.0;
            let x = frame.left() + (frame.width() - size.x).max(0.0) / 2.0 - room * if trip > 1.0 { 2.0 - trip } else { trip };
            let y = frame.top() + (frame.height() - size.y) / 2.0;
            let r = Rect::from_min_size(pos2((x * ppp).round() / ppp, (y * ppp).round() / ppp), size);
            p.with_clip_rect(frame.intersect(p.clip_rect())).image(tex.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
        } else if let Some(s) = self.samples.as_mut().filter(|_| !plain()) {
            let (w, h) = (s.pic.w / s.k, s.pic.h / s.k);
            let tex = s.tex.entry(format!("{look} {hd}")).or_insert_with(|| {
                let how = How { look: look.to_string(), hd, shown: n, gba };
                let (img, smooth) = filters::draw(&s.pic, s.k, &how);
                ui.ctx().load_texture(format!("look-{look}-{hd}"), img, if smooth { TextureOptions::LINEAR } else { TextureOptions::NEAREST })
            });
            // (on whole screen pixels)
            let size = vec2((w * n) as f32, (h * n) as f32) / ppp;
            let at = frame.min + (frame.size() - size) / 2.0;
            let r = Rect::from_min_size(pos2((at.x * ppp).round() / ppp, (at.y * ppp).round() / ppp), size);
            p.image(tex.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
            look_lines(&p, r, (w, h), look, ppp);
        } else {
            p.text(frame.center(), Align2::CENTER_CENTER, tr("Pas encore d'image du jeu", "No picture of the game yet"), FontId::new(13.0, FontFamily::Proportional), col::DIM);
        }
        let mark = if on { "● " } else { "" };
        let c = if on { col::MAG } else { col::LIGHT };
        p.text(pos2(rect.left() + 8.0, frame.bottom() + 6.0), Align2::LEFT_TOP, format!("{mark}{label}"), mono(14.0), c);
        let text = p.layout(note.to_string(), FontId::new(12.5, FontFamily::Proportional), col::GREY, CARD_PIC.x - 4.0);
        p.galley(pos2(rect.left() + 8.0, frame.bottom() + 25.0), text, col::GREY);
        if on {
            p.rect_stroke(rect, 6.0, Stroke::new(2.0, col::MAG), StrokeKind::Inside);
        }
        resp
    }
}

/// The cards' numbers: the filters, then `SMOOTH`'s, then `HD3D`'s.
const SMOOTH_AT: usize = LOOKS.len();
const HD_AT: usize = SMOOTH_AT + SMOOTH.len();

/// The menu's rows of cards, `cols` at most in each: the filters, the smoothness, a DS's 3D (beside it when there is
/// room).
fn rows(cols: usize, has_hd: bool) -> Vec<std::ops::Range<usize>> {
    let cut = |a: usize, b: usize| (a..b).step_by(cols).map(move |i| i..(i + cols).min(b));
    let end = HD_AT + HD3D.len();
    let mut out: Vec<_> = cut(0, SMOOTH_AT).collect();
    if has_hd && cols >= end - SMOOTH_AT {
        out.push(SMOOTH_AT..end);
    } else {
        out.extend(cut(SMOOTH_AT, HD_AT));
        out.extend(cut(HD_AT, if has_hd { end } else { HD_AT }));
    }
    out
}

/// The highlighted card after the arrows.
fn moved(at: usize, (left, right, up, down): (bool, bool, bool, bool), rows: &[std::ops::Range<usize>]) -> usize {
    let count = rows.iter().map(|r| r.len()).sum::<usize>();
    let Some(row) = rows.iter().position(|r| r.contains(&at)) else { return 0 };
    let col = at - rows[row].start;
    let to = |r: usize| (rows[r].start + col).min(rows[r].end - 1);
    match () {
        _ if left => (at + count - 1) % count,
        _ if right => (at + 1) % count,
        _ if up && row > 0 => to(row - 1),
        _ if down && row + 1 < rows.len() => to(row + 1),
        _ => at,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_arrows_reach_every_card() {
        const N: bool = false;
        // 9 filters in rows of 4, the smoothness's three, the 3D's two
        let four = rows(4, true);
        assert_eq!(four, [0..4, 4..8, 8..9, 9..12, 12..14]);
        let go = |at, keys| moved(at, keys, &four);
        assert_eq!((go(0, (N, true, N, N)), go(0, (true, N, N, N)), go(13, (N, true, N, N))), (1, 13, 0));
        assert_eq!((go(1, (N, N, N, true)), go(5, (N, N, N, true)), go(8, (N, N, N, true)), go(11, (N, N, N, true))), (5, 8, 9, 13));
        assert_eq!((go(10, (N, N, true, N)), go(13, (N, N, true, N)), go(6, (N, N, true, N)), go(2, (N, N, true, N))), (8, 10, 2, 2));
        // on a wide window the last two are side by side; another console has no 3D
        assert_eq!(rows(5, true), [0..5, 5..9, 9..14]);
        assert_eq!(rows(5, false), [0..5, 5..9, 9..12]);
        assert_eq!(moved(10, (N, N, N, true), &rows(5, false)), 10);
    }
}
