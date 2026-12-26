//! Small drawing helpers shared by the window's views: buttons and menu rows, boxed titles, text layout.

use super::*;

/// A button whose words sit in the middle of its box: centred on the capitals' ink rather than on the font's
/// line box (some fonts leave room above or below their letters, which put the words against egui's button top).
pub(super) fn key_button(ui: &mut egui::Ui, job: LayoutJob, fill: Color32, edge: Color32) -> egui::Response {
    let font = job.sections.first().map(|s| s.format.font_id.clone()).unwrap_or_else(|| mono(13.0));
    let galley = ui.fonts(|f| f.layout_job(job));
    let ink = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), font, Color32::WHITE)).mesh_bounds;
    let pad_x = 7.0;
    let h = (ink.height() + 12.0).round();
    let (rect, resp) = ui.allocate_exact_size(vec2(galley.size().x + 2.0 * pad_x, h), Sense::click());
    if ui.is_rect_visible(rect) {
        let (fill, edge) = if resp.hovered() { (hex(0x212834), hex(0x56617a)) } else { (fill, edge) };
        let p = ui.painter();
        p.rect(rect, 3.0, fill, Stroke::new(1.0, edge), StrokeKind::Inside);
        p.galley(pos2(rect.left() + pad_x, (rect.center().y - ink.center().y).round()), galley, col::LIGHT);
    }
    resp
}

/// A row of a right-click menu: the whole width lights up under the mouse, the words centred on their ink.
pub(super) fn menu_item(ui: &mut egui::Ui, t: &str) -> egui::Response {
    let font = mono(14.0);
    let galley = ui.fonts(|f| f.layout_no_wrap(t.to_string(), font.clone(), col::LIGHT));
    let ink = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), font, Color32::WHITE)).mesh_bounds;
    let w = ui.min_rect().width().max(galley.size().x + 24.0); // the menu's width (set_min_width), not the screen's
    let (rect, resp) = ui.allocate_exact_size(vec2(w, (ink.height() + 16.0).round()), Sense::click());
    let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand);
    let on = resp.hovered();
    if on {
        ui.painter().rect_filled(rect, 4.0, hex(0x3e5f8a));
    }
    let y = (rect.center().y - ink.center().y).round();
    ui.painter().galley(pos2(rect.left() + 12.0, y), galley, if on { Color32::WHITE } else { col::LIGHT });
    resp
}

/// A red cross at the top right of `ui`'s box, level with `title` (the window's title row): true when clicked.
pub(super) fn close_cross(ui: &mut egui::Ui, title: Rect, id: &str) -> bool {
    let s = 30.0;
    let r = Rect::from_center_size(pos2(ui.max_rect().right() - s / 2.0 + 4.0, title.center().y), vec2(s, s));
    let resp = ui.interact(r, egui::Id::new(id), Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_text(tr("fermer (Échap)", "close (Esc)"));
    let p = ui.painter();
    if resp.hovered() {
        p.rect_filled(r, 6.0, hex(0x3a1c1c));
    }
    let c = if resp.hovered() { hex(0xff6b6b) } else { col::RED };
    let k = s * 0.26;
    p.line_segment([r.center() + vec2(-k, -k), r.center() + vec2(k, k)], Stroke::new(3.0, c));
    p.line_segment([r.center() + vec2(-k, k), r.center() + vec2(k, -k)], Stroke::new(3.0, c));
    resp.clicked()
}

/// A tab at the top left of `ui`'s box (or ending at `right`), level with `title` (the window's title row):
/// (clicked, its rect).
pub(super) fn tab_button(ui: &mut egui::Ui, title: Rect, text: &str, tip: &str, right: Option<f32>) -> (bool, Rect) {
    let g = ui.painter().layout_no_wrap(text.to_string(), FontId::new(16.0, FontFamily::Name("bold".into())), col::GOLD);
    let size = g.size() + vec2(28.0, 12.0);
    let left = right.map(|x| x - size.x).unwrap_or(ui.max_rect().left());
    let r = Rect::from_min_size(pos2(left, title.center().y - size.y / 2.0), size);
    let id = if right.is_some() { "menu-tab-right" } else { "menu-tab" };
    let resp = ui.interact(r, egui::Id::new(id), Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_text(tip);
    let p = ui.painter();
    p.rect_filled(r, 8.0, if resp.hovered() { hex(0x2a2410) } else { hex(0x161b22) });
    p.rect_stroke(r, 8.0, Stroke::new(1.5, col::GOLD), StrokeKind::Inside);
    p.galley(r.center() - g.size() / 2.0, g, col::GOLD);
    (resp.clicked(), r)
}

/// One row of a list to choose from: the current setting ringed and marked, the highlighted row lit.
pub(super) fn choice_row(ui: &mut egui::Ui, label: &str, note: &str, selected: bool, lit: bool) -> egui::Response {
    let (rect, resp) = ui.allocate_exact_size(vec2(ui.available_width(), 30.0), Sense::click());
    let p = ui.painter();
    if lit {
        p.rect_filled(rect, 4.0, hex(0x2a2f38));
    }
    if selected {
        p.rect_stroke(rect.shrink(1.0), 4.0, Stroke::new(1.5, col::MAG), StrokeKind::Inside);
    }
    let mark = if selected { "● " } else { "  " };
    p.text(rect.left_center() + vec2(10.0, 0.0), Align2::LEFT_CENTER, format!("{mark}{label}"), mono(15.0), if selected { col::MAG } else { col::LIGHT });
    p.text(rect.right_center() - vec2(10.0, 0.0), Align2::RIGHT_CENTER, note, FontId::new(13.0, FontFamily::Proportional), col::DIM);
    resp
}

/// `menu_item` with its key on the right (dim), greyed and inert when `on` is false.
pub(super) fn menu_item_key(ui: &mut egui::Ui, t: &str, key: &str, on: bool) -> bool {
    let font = mono(14.0);
    let fg = if on { col::LIGHT } else { col::DIM };
    let galley = ui.fonts(|f| f.layout_no_wrap(t.to_string(), font.clone(), fg));
    let kg = ui.fonts(|f| f.layout_no_wrap(key.to_string(), mono(12.0), col::DIM));
    let ink = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), font, Color32::WHITE)).mesh_bounds;
    let w = ui.min_rect().width().max(galley.size().x + kg.size().x + 48.0);
    let (rect, resp) = ui.allocate_exact_size(vec2(w, (ink.height() + 16.0).round()), if on { Sense::click() } else { Sense::hover() });
    let hot = on && resp.hovered();
    if hot {
        ui.painter().rect_filled(rect, 4.0, hex(0x3e5f8a));
        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
    }
    let y = (rect.center().y - ink.center().y).round();
    ui.painter().galley(pos2(rect.left() + 12.0, y), galley, if hot { Color32::WHITE } else { fg });
    ui.painter().galley(pos2(rect.right() - 12.0 - kg.size().x, rect.center().y - kg.size().y / 2.0), kg, col::DIM);
    on && resp.clicked()
}

/// Inner margin that puts a text box's letters in the middle of its line (same idea as `key_button`).
pub(super) fn ink_margin(ui: &egui::Ui, font: FontId) -> Margin {
    let g = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), font, Color32::WHITE));
    let off = (g.size().y - 2.0 * g.mesh_bounds.center().y).round().clamp(-40.0, 40.0) as i8;
    Margin { left: 4, right: 4, top: off.max(0), bottom: (-off).max(0) }
}

/// One line of text in one font and colour (for `key_button`).
pub(super) fn line_job(t: &str, font: FontId, c: Color32) -> LayoutJob {
    LayoutJob::simple_singleline(t.to_string(), font, c)
}

/// A selection dragged past the top or bottom of a scroll area's `view` (or into its edge `band`, px inside it)
/// scrolls the area that way, faster the further the pointer is. Called inside the area; returns -1 / 1
/// (scrolling up / down) or 0.
pub(super) fn edge_scroll(ui: &egui::Ui, view: Rect, p: egui::Pos2, band: f32) -> f32 {
    let past = if p.y < view.top() + band {
        p.y - (view.top() + band)
    } else if p.y > view.bottom() - band {
        p.y - (view.bottom() - band)
    } else {
        return 0.0;
    };
    let dt = ui.input(|i| i.stable_dt).min(0.05);
    let speed = (past.abs() * 12.0).clamp(120.0, 3000.0);
    // a positive delta moves the content down, i.e. shows what is above
    ui.scroll_with_delta(vec2(0.0, -past.signum() * speed * dt));
    ui.ctx().request_repaint();
    past.signum()
}

/// A box with a coloured rounded border and its title written over the top edge (as before).
pub(super) fn titled<R>(ui: &mut egui::Ui, title: Vec<(String, Color32)>, edge: Color32, add: impl FnOnce(&mut egui::Ui) -> R) -> R {
    titled_bar(ui, title, edge, |_| {}, add)
}

/// Where the last box drawn has its title: what the mouse moves the box by (panes.rs).
pub(super) fn box_grip() -> egui::Id {
    egui::Id::new("box-grip")
}

/// A box's own frame (see `titled_bar`), its border in colour `edge`.
fn box_frame(edge: Color32) -> egui::Frame {
    egui::Frame::new()
        .stroke(Stroke::new(1.5, edge))
        .corner_radius(8)
        .inner_margin(Margin { left: 10, right: 8, top: 12, bottom: 6 })
        .outer_margin(Margin { left: 2, right: 2, top: 10, bottom: 2 })
}

/// How much bigger a box is than its content.
pub(super) fn box_margin() -> egui::Vec2 {
    box_frame(col::BG).total_margin().sum()
}

/// `titled`, with small controls (`bar`, laid out right to left) over the top edge at the right, like the title.
pub(super) fn titled_bar<R>(
    ui: &mut egui::Ui,
    title: Vec<(String, Color32)>,
    edge: Color32,
    bar: impl FnOnce(&mut egui::Ui),
    add: impl FnOnce(&mut egui::Ui) -> R,
) -> R {
    let r = box_frame(edge).show(ui, add);
    let rect = r.response.rect;
    let lay = |parts: &[(String, Color32)]| {
        let mut job = LayoutJob::default();
        for (t, c) in parts {
            job.append(t, 0.0, TextFormat { font_id: FontId::new(SIDE_SIZE, FontFamily::Name("bold".into())), color: *c, ..Default::default() });
        }
        ui.fonts(|f| f.layout_job(job))
    };
    let galley = lay(&title);
    // the first part ("Carte") stays put when the rest (the place's name) is too long and scrolls
    let (head, rest) = if title.len() > 1 { (Some(lay(&title[..1])), lay(&title[1..])) } else { (None, galley.clone()) };
    // on the border line (the frame's rect includes its outer margin)
    let at = pos2(rect.left() + 16.0, rect.top() + 10.0 - galley.size().y / 2.0);
    let line_y = rect.top() + 10.0;
    // the controls first (centred on the border line, on a patch of background that cuts the line): the title gets
    // the room they leave. They never cover a short title (at most its first 120 points)
    let mut room_end = rect.right() - 16.0;
    let slot = Rect::from_min_max(pos2(at.x + galley.size().x.min(120.0) + 25.0, line_y - 12.0), pos2(rect.right() - 16.0, line_y + 12.0));
    let under = ui.painter().add(egui::Shape::Noop);
    // a child Ui, not scope_builder: a scope would move the parent's cursor back up to this line, and the next
    // box of the column would be laid over this one
    if slot.width() >= 20.0 {
        let mut child = ui.new_child(egui::UiBuilder::new().max_rect(slot).layout(Layout::right_to_left(Align::Center)));
        child.style_mut().interaction.selectable_labels = false; // (a selection dragged past the box stays out of them)
        child.set_clip_rect(slot.expand2(vec2(0.0, 4.0)).intersect(ui.clip_rect())); // (a box made narrow: never over its title)
        bar(&mut child);
        let used = child.min_rect().intersect(slot);
        if used.width() > 0.0 {
            let patch = Rect::from_min_max(pos2(used.left() - 5.0, line_y - 2.0), pos2(used.right() + 5.0, line_y + 2.0));
            ui.painter().set(under, egui::epaint::RectShape::filled(patch, 0.0, col::BG));
            room_end = used.left() - 20.0;
        }
    }
    let room = (room_end - at.x).max(40.0);
    let head_w = head.as_ref().map_or(0.0, |h| h.size().x);
    let has_head = head.is_some();
    if let Some(h) = head {
        let bg = Rect::from_min_size(at - vec2(5.0, 0.0), vec2(head_w + 5.0, h.size().y));
        ui.painter().rect_filled(bg, 0.0, col::BG);
        ui.painter().galley(at, h, col::LIGHT);
    }
    ui.data_mut(|d| d.insert_temp(box_grip(), Rect::from_min_max(pos2(rect.left() + 6.0, rect.top() + 2.0), pos2((at.x + room).max(at.x + 40.0), rect.top() + 20.0))));
    title_text(ui, rest, at + vec2(head_w, 0.0), (room - head_w).max(30.0), has_head);
    r.inner
}

/// A box's title (or its part after a fixed first word) on its border line, within `room` points: a longer one (a
/// long place name) is cut with "…" and, under the mouse, scrolls to its end and back.
pub(super) fn title_text(ui: &egui::Ui, galley: Arc<Galley>, at: egui::Pos2, room: f32, after_head: bool) {
    let size = galley.size();
    let shown = size.x.min(room);
    // (after the fixed part: the background starts at the text, the fixed part has its own)
    let pad = if after_head { 0.0 } else { 5.0 };
    let bg = Rect::from_min_size(at - vec2(pad, 0.0), vec2(shown + pad + 5.0, size.y));
    ui.painter().rect_filled(bg, 0.0, col::BG);
    if size.x <= room {
        ui.painter().galley(at, galley, col::LIGHT);
        return;
    }
    let id = egui::Id::new(("title-scroll", galley.text().to_string()));
    // (the pointer's place alone: the title lies over the frame's edge, out of the box's own clip)
    // (test: OPEN=title-hover, as if the mouse were on every cut title)
    let hovered = ui.ctx().pointer_hover_pos().is_some_and(|p| bg.contains(p)) || std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("title-hover");
    let now = ui.input(|i| i.time);
    let clip = Rect::from_min_size(at, vec2(room, size.y));
    if hovered {
        // from where the mouse came: a pause, the text slides to its end (60 points a second), a pause, again
        let start = ui.data_mut(|d| *d.get_temp_mut_or_insert_with(id, || now));
        let over = size.x - room;
        let travel = over as f64 / 60.0;
        let t = (now - start) % (0.8 + travel + 1.2);
        let off = ((t - 0.8) * 60.0).clamp(0.0, over as f64) as f32;
        ui.painter().with_clip_rect(clip).galley(at - vec2(off, 0.0), galley, col::LIGHT);
        ui.ctx().request_repaint();
    } else {
        ui.data_mut(|d| d.remove::<f64>(id));
        let font = galley.job.sections.first().map(|s| s.format.font_id.clone()).unwrap_or_else(|| FontId::new(SIDE_SIZE, FontFamily::Proportional));
        let dots = ui.fonts(|f| f.layout_no_wrap("…".into(), font, col::LIGHT));
        let cut = Rect::from_min_size(at, vec2(room - dots.size().x - 2.0, size.y));
        ui.painter().with_clip_rect(cut).galley(at, galley, col::LIGHT);
        ui.painter().galley(pos2(cut.right() + 2.0, at.y), dots, col::LIGHT);
    }
}

pub(super) fn job(spans: &[Span], size: f32, width: f32, family: FontFamily) -> LayoutJob {
    let mut j = LayoutJob::default();
    let size = if family == FontFamily::Monospace { fonts::px(size) } else { size };
    for s in spans {
        j.append(&s.text, 0.0, TextFormat { font_id: FontId::new(size, family.clone()), color: s.color, italics: s.italic, ..Default::default() });
    }
    j.wrap.max_width = width;
    j
}

pub(super) fn sp(t: impl Into<String>, c: Color32) -> Span {
    Span { text: t.into(), color: c, italic: false }
}

/// What Claude says in a feed line (its thinking "~" or its text "»"), for the translation; None for the rest
/// (commands, the game's answers, the program's own lines).
pub(super) fn said(spans: &[Span]) -> Option<String> {
    let mark = spans.get(1)?.text.trim();
    if !matches!(mark, "~" | "»") {
        return None;
    }
    // (the window's own "»" lines about the agent's files, in blue: not Claude's words)
    if spans.get(2).is_some_and(|s| s.color == col::BLUE) {
        return None;
    }
    let body: String = spans[2..].iter().map(|s| s.text.as_str()).collect();
    (body.trim().chars().count() >= 12).then(|| body.trim().to_string())
}

/// Small toggles in a right-to-left layout (first item rightmost), each box sized from its own text so they
/// never overlap whatever the font; the selected one is filled with `on_fill`. Returns the clicked, unselected item.
pub(super) fn toggles(ui: &mut egui::Ui, items: &[(&str, bool, &str)], on_fill: Color32) -> Option<usize> {
    let mut picked = None;
    ui.spacing_mut().item_spacing.x = 2.0;
    // the box from the capitals' ink, the words centred on it too (`word_middle`; the font's line box leaves more room
    // above the letters than below: centring that box put the words high)
    let caps = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), mono(12.0), Color32::WHITE)).mesh_bounds;
    let h = (caps.height() + 10.0).round();
    for (i, (label, on, tip)) in items.iter().enumerate() {
        let colour = if *on { Color32::BLACK } else { col::GREY };
        let galley = ui.painter().layout_no_wrap(fonts::capital(label), mono(12.0), colour);
        let size = vec2(galley.size().x + 12.0, h);
        let (rect, resp) = ui.allocate_exact_size(size, Sense::click());
        if *on {
            ui.painter().rect_filled(rect, 3.0, on_fill);
        } else if resp.hovered() {
            ui.painter().rect_filled(rect, 3.0, hex(0x2a2f38));
        }
        let middle = fonts::word_middle(label, galley.mesh_bounds, caps);
        let at = pos2(rect.center().x - galley.size().x / 2.0, (rect.center().y - middle).round());
        ui.painter().galley(at, galley, colour);
        if resp.on_hover_text(*tip).clicked() && !*on {
            picked = Some(i);
        }
    }
    ui.spacing_mut().item_spacing.x = 8.0;
    picked
}
