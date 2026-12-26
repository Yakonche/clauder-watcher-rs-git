//! The window's boxes in their places (see `layout`): drawn, moved by their titles, resized by the room between them,
//! hidden or shown; and the "disposition" window (Maj+F6).

use super::layout::{preset, Bar, Node, Side, EDGE_SHARE, PANES};
use super::*;

/// A box this frame: where it is, and where it comes from and goes to while the layout changes (`t`: 0 to 1).
pub(super) struct Placed {
    pub pane: Pane,
    pub rect: Rect,
    pub from: Rect,
    pub to: Rect,
    pub t: f32,
}

/// The layout as shown, and what the mouse is doing to it.
#[derive(Default)]
pub(super) struct Panes {
    /// the boxes' places in the last frame
    last: Vec<(Pane, Rect)>,
    /// what the layout was made from: when it changes, the boxes slide from their last places
    sig: String,
    slide: Option<(Instant, Vec<(Pane, Rect)>)>,
    /// a divider being dragged: the layout as it is now (kept in the settings when the button is let go)
    live: Option<Node>,
    /// a box being moved by its title
    drag: Option<Pane>,
}

/// The settings of the layout, as read this frame.
struct Wanted {
    size: String,
    own: Option<Node>,
    hidden: Vec<Pane>,
    ds: String,
}

pub(super) fn lerp_rect(a: Rect, b: Rect, t: f32) -> Rect {
    Rect::from_min_max(a.min.lerp(b.min, t), a.max.lerp(b.max, t))
}

/// The DS's screens: (setting `ds_screens`, label, note, English label, English note).
const DS_SCREENS: [(&str, &str, &str, &str, &str); 4] = [
    ("both", "Ensemble", "Les deux dans le même cadre", "Together", "Both in the same box"),
    ("split", "Séparés", "Un cadre chacun, à placer où tu veux", "Apart", "A box each, to place where you want"),
    ("top", "Celui du haut seul", "L'écran tactile est masqué", "Top one only", "The touch screen is hidden"),
    ("bottom", "L'écran tactile seul", "L'écran du haut est masqué", "Touch screen only", "The top screen is hidden"),
];

impl App {
    /// Seconds a change of layout takes (a test may slow it down).
    pub(super) fn move_secs(&self) -> f32 {
        if self.size_test.is_some() { 6.0 } else { SIZE_MOVE }
    }

    fn wanted(&self, st: &Value) -> Wanted {
        Wanted {
            size: st["screen_size"].as_str().unwrap_or("normal").to_string(),
            own: Node::of_json(&st["layout"]).map(Node::complete),
            hidden: st["hidden"].as_array().into_iter().flatten().filter_map(|v| Pane::of(v.as_str()?)).collect(),
            ds: st["ds_screens"].as_str().unwrap_or("both").to_string(),
        }
    }

    /// Whether a box is shown: not hidden, and with something in it (a DS's second screen only when they are apart).
    fn seen(&self, w: &Wanted, p: Pane) -> bool {
        !w.hidden.contains(&p) && (p != Pane::Screen2 || !self.screens_of(p, &w.ds).is_empty())
    }

    /// The layout asked for, every box in it.
    fn tree(&self, w: &Wanted, area: Rect, ctx: &egui::Context) -> Node {
        if let Some(n) = &self.panes.live {
            return n.clone();
        }
        if let (Some(n), "perso") = (&w.own, w.size.as_str()) {
            return n.clone();
        }
        let ppp = ctx.pixels_per_point();
        let room = box_margin();
        let screen_h = |p: Pane, width: f32, max: f32| {
            let n = self.screens_of(p, &w.ds).len();
            self.fit(n, vec2(width - room.x, max), ppp).size.y + room.y
        };
        let made = preset(area, ctx.screen_rect().size(), w.size == "grand", &|p| self.seen(w, p), &screen_h);
        made.unwrap_or(Node::Leaf(Pane::Feed)).complete()
    }

    /// Every box of the window, in the room left between the header and the order box.
    pub(super) fn panes_view(&mut self, ctx: &egui::Context, fd: &FrameData) {
        self.size_test_step();
        let frame = egui::Frame::central_panel(&ctx.style()).inner_margin(Margin { left: 6, right: 6, top: 2, bottom: 2 });
        self.feed_rect = Rect::NOTHING; // (set again when the feed is shown)
        self.shot_rects.clear();
        self.stylus_now = None;
        egui::CentralPanel::default().frame(frame).show(ctx, |ui| {
            let area = ui.available_rect_before_wrap();
            let want = self.wanted(&fd.st_json);
            let tree = self.tree(&want, area, ctx);
            let (places, bars) = tree.place(area, &|p| self.seen(&want, p));
            let placed = self.slide(ctx, &want, places);
            for at in &placed {
                let mut child = ui.new_child(egui::UiBuilder::new().id_salt(at.pane.name()).max_rect(at.rect));
                child.set_clip_rect(at.rect.expand(2.0).intersect(ui.clip_rect()));
                self.pane_body(&mut child, ctx, fd, at, &want);
                self.pane_title(ui, ctx, at.pane);
            }
            if placed.is_empty() {
                ui.label(RichText::new(tr("Tous les cadres sont masqués : Maj+F6 pour en remettre.", "Every box is hidden: Shift+F6 to bring some back.")).color(col::DIM));
            }
            self.pane_bars(ui, ctx, area, &want, &tree, &bars);
            self.pane_drop(ctx, area, &tree, &placed);
        });
        if self.stylus_now != self.stylus {
            self.stylus = self.stylus_now;
            self.worker.stylus(self.stylus);
        }
    }

    /// Test (OPEN=size-…): a size picked a few seconds in (the move then slowed down for the snapshot to catch it
    /// halfway).
    fn size_test_step(&mut self) {
        let Some((at, size)) = self.size_test.clone() else { return };
        if at.elapsed().as_secs_f32() >= 3.0 {
            self.size_test = Some((at + std::time::Duration::from_secs(3600), String::new()));
            match size.as_str() {
                "seul" => self.solo = true,
                "" => {}
                v => self.worker.st.lock().unwrap().set("screen_size", json!(v)),
            }
        }
    }

    /// The boxes this frame, sliding from their last places when the layout has just changed (not while the mouse
    /// drags a divider, nor with the window's own size).
    fn slide(&mut self, ctx: &egui::Context, w: &Wanted, to: Vec<(Pane, Rect)>) -> Vec<Placed> {
        let own = if w.size == "perso" { w.own.as_ref().map(|n| n.json().to_string()) } else { None };
        let sig = format!("{} {:?} {} {own:?}", w.size, w.hidden, w.ds);
        if sig != self.panes.sig {
            let dragged = self.panes.live.take().is_some();
            if !self.panes.sig.is_empty() && !dragged {
                self.panes.slide = Some((Instant::now(), self.panes.last.clone()));
            }
            self.panes.sig = sig;
        }
        let t = self.panes.slide.as_ref().map_or(1.0, |s| (s.0.elapsed().as_secs_f32() / self.move_secs()).min(1.0));
        if t >= 1.0 {
            self.panes.slide = None;
        } else {
            ctx.request_repaint();
        }
        let t = egui::emath::easing::cubic_in_out(t);
        let from: Vec<(Pane, Rect)> = self.panes.slide.as_ref().map(|s| s.1.clone()).unwrap_or_default();
        let placed: Vec<Placed> = to
            .into_iter()
            .map(|(pane, to)| {
                let from = from.iter().find(|f| f.0 == pane).map_or(to, |f| f.1);
                Placed { pane, rect: lerp_rect(from, to, t), from, to, t }
            })
            .collect();
        self.panes.last = placed.iter().map(|p| (p.pane, p.rect)).collect();
        placed
    }

    fn pane_body(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, fd: &FrameData, at: &Placed, want: &Wanted) {
        match at.pane {
            Pane::Feed => self.feed_panel(ui, fd),
            Pane::Screen | Pane::Screen2 => {
                let title = match (at.pane, want.ds.as_str(), self.screen.ds()) {
                    (Pane::Screen2, _, _) | (_, "bottom", true) => tr("Écran tactile", "Touch screen"),
                    (_, "split" | "top", true) => tr("Écran du haut", "Top screen"),
                    _ => tr("Écran", "Screen"),
                };
                let mut pick = None;
                let bar = |ui: &mut egui::Ui| {
                    if at.pane == Pane::Screen {
                        pick = Self::size_bar(ui, &want.size, want.own.is_some());
                    }
                };
                titled_bar(ui, vec![(title.into(), hex(0x9bbc0f))], hex(0x5a7a0a), bar, |ui| self.screen_view(ui, ctx, fd, at));
                match pick {
                    Some("seul") => self.solo = true,
                    Some("disposition") => self.layout_menu = true,
                    Some(v) => self.worker.st.lock().unwrap().set("screen_size", json!(v)),
                    None => {}
                }
            }
            Pane::Usage => self.usage_panel_box(ui, fd),
            Pane::Map => self.map_panel(ui, ctx, fd),
            Pane::Party => self.team_panel(ui, ctx, fd),
        }
    }

    /// The screen box's bar: seul / perso / grand / normal, and the layout's own window; what was picked, in the
    /// setting's own words.
    fn size_bar(ui: &mut egui::Ui, size: &str, own: bool) -> Option<&'static str> {
        let all = [
            ("disposition", tr("disposition", "layout"), false, tr("déplacer, redimensionner ou masquer les cadres de la fenêtre, séparer les écrans d'une DS (Maj+F6)", "move, resize or hide the window's boxes, split a DS's screens (Shift+F6)")),
            ("seul", tr("seul", "alone"), false, tr("l'écran du jeu seul, aussi grand que la fenêtre le permet (Maj+F11 ; Échap pour revenir)", "the game screen alone, as big as the window allows (Shift+F11; Esc to come back)")),
            ("perso", tr("perso", "custom"), size == "perso", tr("ta disposition : les cadres là où tu les as mis", "your own layout: the boxes where you put them")),
            ("grand", tr("grand", "large"), size == "grand", tr("une colonne plus large pour l'écran du jeu", "a wider column for the game screen")),
            ("normal", "normal", size != "grand" && !(size == "perso" && own), tr("la taille habituelle", "the usual size")),
        ];
        let items: Vec<_> = all.into_iter().filter(|i| i.0 != "perso" || own).collect();
        let shown: Vec<(&str, bool, &str)> = items.iter().map(|i| (i.1, i.2, i.3)).collect();
        toggles(ui, &shown, hex(0x9bbc0f)).map(|i| items[i].0)
    }

    /// A box's title (just drawn): dragged, it moves the box; a right click hides it.
    fn pane_title(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, pane: Pane) {
        let Some(grip) = ui.data(|d| d.get_temp::<Rect>(box_grip())) else { return };
        let resp = ui.interact(grip, egui::Id::new(("pane-title", pane.name())), Sense::click_and_drag());
        if resp.drag_started_by(egui::PointerButton::Primary) {
            self.panes.drag = Some(pane);
        }
        if self.panes.drag.is_none() {
            let tip = tr("glisse le titre pour déplacer ce cadre · clic droit : le masquer", "drag the title to move this box · right click: hide it");
            let resp = resp.on_hover_cursor(egui::CursorIcon::Grab).on_hover_text(tip);
            resp.context_menu(|ui| {
                ui.set_min_width(210.0);
                if menu_item(ui, tr("Masquer ce cadre", "Hide this box")).clicked() {
                    self.show_pane(pane, false);
                    ui.close_menu();
                }
                if menu_item(ui, tr("Disposition… (Maj+F6)", "Layout… (Shift+F6)")).clicked() {
                    self.layout_menu = true;
                    ui.close_menu();
                }
            });
        }
        if self.panes.drag == Some(pane) {
            ctx.set_cursor_icon(egui::CursorIcon::Grabbing);
        }
    }

    pub(super) fn show_pane(&mut self, pane: Pane, on: bool) {
        let mut st = self.worker.st.lock().unwrap();
        let mut hidden: Vec<Value> = st.0["hidden"].as_array().cloned().unwrap_or_default();
        hidden.retain(|v| v.as_str() != Some(pane.name()));
        if !on {
            hidden.push(json!(pane.name()));
        }
        st.set("hidden", json!(hidden));
    }

    /// The owner's layout, kept (and shown from now on).
    fn keep_layout(&mut self, n: &Node) {
        let mut st = self.worker.st.lock().unwrap();
        st.0["layout"] = n.json();
        st.set("screen_size", json!("perso"));
    }

    /// The rooms between the boxes, dragged to resize them.
    fn pane_bars(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, area: Rect, want: &Wanted, tree: &Node, bars: &[Bar]) {
        if self.panes.slide.is_some() || self.panes.drag.is_some() {
            return;
        }
        let seen = |p: Pane| self.seen(want, p);
        let mut next = None;
        for b in bars {
            // (wider than what is seen, over the boxes' own margins)
            let hit = if b.row { b.rect.expand2(vec2(3.0, 0.0)) } else { b.rect.expand2(vec2(0.0, 3.0)) };
            let id = egui::Id::new(("pane-bar", &b.path, b.i));
            let resp = ui.interact(hit, id, Sense::drag());
            let held = resp.dragged_by(egui::PointerButton::Primary);
            if resp.hovered() || held {
                ctx.set_cursor_icon(if b.row { egui::CursorIcon::ResizeHorizontal } else { egui::CursorIcon::ResizeVertical });
                let line = if b.row { b.rect.shrink2(vec2(0.5, 12.0)) } else { b.rect.expand2(vec2(-12.0, 0.5)) };
                ui.painter().rect_filled(line, 1.5, if held { col::GOLD } else { hex(0x56617a) });
            }
            if let (true, Some(p)) = (held, resp.interact_pointer_pos()) {
                let mut n = tree.clone();
                n.drag(b, area, if b.row { p.x } else { p.y }, &seen);
                next = Some(n);
            }
            if resp.drag_stopped() {
                if let Some(n) = self.panes.live.clone() {
                    self.keep_layout(&n);
                    return;
                }
            }
        }
        if let Some(n) = next {
            self.panes.live = Some(n);
        }
    }

    /// A box being moved: where it would go lights up; let go, it goes there (Échap: it stays).
    fn pane_drop(&mut self, ctx: &egui::Context, area: Rect, tree: &Node, placed: &[Placed]) {
        let Some(pane) = self.panes.drag else { return };
        let (at, down, cancel) = ctx.input(|i| (i.pointer.latest_pos(), i.pointer.primary_down(), i.key_pressed(Key::Escape)));
        let Some(p) = at.filter(|_| !cancel) else {
            self.panes.drag = None;
            return;
        };
        // the window's own edges first, then the box under the mouse
        let rim = area.shrink(16.0);
        let target = if !area.expand(12.0).contains(p) {
            None
        } else if !rim.contains(p) {
            Some((None, Side::at(area, p)))
        } else {
            placed.iter().find(|q| q.to.contains(p) && q.pane != pane).map(|q| (Some(q.pane), Side::at(q.to, p)))
        };
        let target = target.filter(|t| t.0.is_some() || t.1 != Side::Middle);
        let painter = ctx.layer_painter(egui::LayerId::new(egui::Order::Foreground, egui::Id::new("pane-drop")));
        if let Some((by, side)) = target {
            let base = by.and_then(|b| placed.iter().find(|q| q.pane == b)).map_or(area, |q| q.to);
            let r = side.half(base, if by.is_some() { 0.5 } else { EDGE_SHARE }).shrink(3.0);
            painter.rect_filled(r, 8.0, col::GOLD.gamma_multiply(0.22));
            painter.rect_stroke(r, 8.0, Stroke::new(2.0, col::GOLD), StrokeKind::Inside);
            if side == Side::Middle {
                painter.text(r.center(), Align2::CENTER_CENTER, tr("échanger les places", "swap places"), mono(15.0), col::GOLD);
            }
        }
        let g = painter.layout_no_wrap(pane.label().to_string(), mono(14.0), Color32::BLACK);
        let tag = Rect::from_min_size(p + vec2(14.0, 10.0), g.size() + vec2(16.0, 10.0));
        painter.rect_filled(tag, 5.0, col::GOLD);
        painter.galley(tag.min + vec2(8.0, 5.0), g, Color32::BLACK);
        ctx.request_repaint();
        if !down {
            self.panes.drag = None;
            if let Some((by, side)) = target {
                self.keep_layout(&tree.moved(pane, by, side));
            }
        }
    }

    /// Maj+F6: the boxes shown, a DS's two screens, the layout (ready-made or the owner's), and back to the usual one.
    pub(super) fn layout_view(&mut self, ctx: &egui::Context) {
        // (a light shade: the window's changes show behind)
        App::shade(ctx, "layout-shade", 60);
        let mut close = ctx.input(|i| i.key_pressed(Key::Escape) || (i.key_pressed(Key::F6) && i.modifiers.shift)) && !std::mem::take(&mut self.layout_new);
        self.layout_new = false;
        let want = {
            let st = self.worker.st.lock().unwrap();
            self.wanted(&st.0)
        };
        let set = |k: &str, v: Value| self.worker.st.lock().unwrap().set(k, v);
        let mut toggle: Option<(Pane, bool)> = None;
        egui::Area::new(egui::Id::new("layout")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, hex(0x9bbc0f))).corner_radius(10).inner_margin(Margin::same(18)).show(ui, |ui| {
                ui.set_width(600.0);
                let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
                let head = |ui: &mut egui::Ui, t: &str| {
                    ui.add_space(10.0);
                    ui.label(RichText::new(t).font(FontId::new(15.0, FontFamily::Name("bold".into()))).color(hex(0x9bbc0f)));
                    ui.add_space(2.0);
                };
                let t = ui.label(RichText::new(tr("Disposition de la fenêtre (Maj+F6)", "Window layout (Shift+F6)")).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(hex(0x9bbc0f))).rect;
                if close_cross(ui, t, "layout-close") {
                    close = true;
                }
                let help = tr(
                    "Déplacer un cadre : glisse son titre. Au bord d'un autre cadre, il se met à côté ; au milieu, ils échangent leurs places ; au bord de la fenêtre, il en prend tout le côté.\nRedimensionner : glisse l'espace entre deux cadres. L'écran du jeu grandit par paliers, pour que ses pixels restent nets.",
                    "Move a box: drag its title. By the edge of another box, it goes beside it; in the middle, they swap places; by the window's edge, it takes that whole side.\nResize: drag the space between two boxes. The game screen grows in steps, so its pixels stay sharp.",
                );
                ui.label(RichText::new(help).font(prop(14.0)).color(col::GREY));
                head(ui, tr("Cadres affichés", "Boxes shown"));
                ui.horizontal_wrapped(|ui| {
                    ui.spacing_mut().item_spacing = vec2(14.0, 6.0);
                    for p in PANES.into_iter().filter(|p| *p != Pane::Screen2 || self.seen(&want, *p) || (want.ds == "split" && self.screen.ds())) {
                        let mut on = !want.hidden.contains(&p);
                        let name = if p == Pane::Screen && want.ds == "split" && self.screen.ds() { tr("Écran du haut", "Top screen") } else { p.label() };
                        if ui.checkbox(&mut on, RichText::new(name).font(prop(15.0))).changed() {
                            toggle = Some((p, on));
                        }
                    }
                });
                head(ui, tr("Les deux écrans d'une DS", "A DS's two screens"));
                for (v, l, n, le, ne) in DS_SCREENS {
                    if choice_row(ui, tr(l, le), tr(n, ne), want.ds == v, false).clicked() {
                        set("ds_screens", json!(v));
                    }
                }
                head(ui, tr("Disposition", "Layout"));
                let own = want.own.is_some();
                let sizes = [
                    ("normal", "Normale", "La disposition habituelle", "Usual", "The usual layout"),
                    ("grand", "Grand écran", "Une colonne plus large pour l'écran du jeu", "Large screen", "A wider column for the game screen"),
                    ("perso", "Perso", "Les cadres là où tu les as mis", "Custom", "The boxes where you put them"),
                ];
                for (v, l, n, le, ne) in sizes.into_iter().filter(|s| s.0 != "perso" || own) {
                    let on = want.size == v || (v == "normal" && want.size == "perso" && !own);
                    if choice_row(ui, tr(l, le), tr(n, ne), on, false).clicked() {
                        set("screen_size", json!(v));
                    }
                }
                ui.add_space(12.0);
                ui.horizontal(|ui| {
                    let b = |t: &str, c: Color32| line_job(t, mono(14.0), c);
                    let tip = tr("la disposition habituelle, tous les cadres affichés, les deux écrans de la DS ensemble ; ta disposition perso est oubliée", "the usual layout, every box shown, the DS's two screens together; your custom layout is forgotten");
                    if key_button(ui, b(tr("Tout remettre comme au départ", "Put everything back"), col::GOLD), hex(0x161b22), hex(0x2c323c)).on_hover_text(tip).clicked() {
                        let mut st = self.worker.st.lock().unwrap();
                        st.0["layout"] = Value::Null;
                        st.0["hidden"] = json!([]);
                        st.0["ds_screens"] = json!("both");
                        st.set("screen_size", json!("normal"));
                    }
                    if key_button(ui, b(tr("Fermer (Échap)", "Close (Esc)"), col::LIGHT), hex(0x161b22), hex(0x2c323c)).clicked() {
                        close = true;
                    }
                });
            });
        });
        if let Some((p, on)) = toggle {
            self.show_pane(p, on);
        }
        if close {
            self.layout_menu = false;
        }
    }
}
