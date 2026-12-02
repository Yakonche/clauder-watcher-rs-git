//! The live feed of the agent (left): its lines pulled from the workers, laid out, selected and copied.

use super::*;

/// An edit's unfolded block in the feed: at most that many rows shown, the rest scrolls inside it.
const DIFF_ROWS: f32 = 14.0;

/// A feed line's spans as drawn: its hour in white (`col::HOUR`), also on the lines of older recordings, which
/// carry the grey hour they were written with.
fn with_hour(spans: &[Span]) -> Vec<Span> {
    let mut v = spans.to_vec();
    if let Some(hour) = v.first_mut().filter(|s| s.color == col::TIME) {
        hour.color = col::HOUR;
    }
    v
}

/// A milestone line (League beaten, goals done, replay over): its mark is a star; drawn on a gold band.
fn milestone(spans: &[Span]) -> bool {
    spans.get(1).is_some_and(|s| s.text.starts_with('★'))
}

/// A milestone line laid out with a hanging indent: its text's rows all start after the hour and the mark (the gold
/// band behind the text leaves the hour alone, and a long line does not run back under it). The text is laid out
/// alone in the room left, then each of its rows is put again, the ones after the first pushed by the indent.
fn hanging_job(f: &egui::epaint::Fonts, spans: &[Span], width: f32) -> LayoutJob {
    let head = &spans[..spans.len().min(2)];
    let indent = f.layout_job(job(head, FEED_SIZE, f32::INFINITY, FontFamily::Monospace)).size().x;
    let laid = f.layout_job(job(&spans[head.len()..], FEED_SIZE, (width - indent).max(80.0), FontFamily::Monospace));
    let mut j = job(head, FEED_SIZE, f32::INFINITY, FontFamily::Monospace);
    for (k, row) in laid.rows.iter().enumerate() {
        if k > 0 {
            let format = j.sections.last().map(|s| s.format.clone()).unwrap_or_default();
            j.append("\n", 0.0, format);
        }
        // the row's glyphs, by the span they come from (its colour)
        let mut lead = if k > 0 { indent } else { 0.0 };
        let mut at = 0;
        while at < row.glyphs.len() {
            let sec = row.glyphs[at].section_index;
            let end = row.glyphs[at..].iter().position(|g| g.section_index != sec).map_or(row.glyphs.len(), |n| at + n);
            let text: String = row.glyphs[at..end].iter().map(|g| g.chr).collect();
            let format = laid.job.sections[sec as usize].format.clone();
            j.append(&text, lead, format);
            lead = 0.0;
            at = end;
        }
    }
    j
}

/// An edit's lines as one text: removed ones in red after "−", added ones in green after "+", each on a dark tint
/// of its colour; "⋯" for unchanged lines left out.
fn diff_job(d: &Diff, size: f32, width: f32) -> LayoutJob {
    let mut j = LayoutJob::default();
    let font = FontId::new(fonts::px(size), FontFamily::Monospace);
    let n = d.len();
    for (k, (kind, text)) in d.iter().enumerate() {
        let (mark, fg, bg) = match kind {
            // (a minus sign, not a hyphen: memoire.md's own lines often start with "- ")
            '-' => ("− ", col::RED, hex(0x2c1a1d)),
            '+' => ("+ ", col::GREEN, hex(0x1c2a1c)),
            _ => ("  ", col::DIM, Color32::TRANSPARENT),
        };
        let text = if *kind == '…' { "⋯".to_string() } else { text.clone() };
        let end = if k + 1 < n { "\n" } else { "" };
        j.append(&format!("{mark}{text}{end}"), 0.0, TextFormat { font_id: font.clone(), color: fg, background: bg, ..Default::default() });
    }
    j.wrap.max_width = width;
    j
}

/// The galley with each row `pad` taller above and below, its text in the middle (rows, meshes and glyphs are
/// in galley coordinates in egui 0.31).
fn pad_rows(g: Arc<Galley>, pad: f32) -> Arc<Galley> {
    if pad <= 0.0 {
        return g;
    }
    let mut g = Arc::unwrap_or_clone(g);
    for (k, row) in g.rows.iter_mut().enumerate() {
        let dy = pad * (2 * k + 1) as f32;
        row.rect = Rect::from_min_max(pos2(row.rect.min.x, row.rect.min.y + dy - pad), pos2(row.rect.max.x, row.rect.max.y + dy + pad));
        for v in row.visuals.mesh.vertices.iter_mut() {
            v.pos.y += dy;
        }
        if row.visuals.mesh_bounds.is_positive() {
            row.visuals.mesh_bounds = row.visuals.mesh_bounds.translate(vec2(0.0, dy));
        }
        for glyph in row.glyphs.iter_mut() {
            glyph.pos.y += dy;
        }
    }
    g.rect.max.y += 2.0 * pad * g.rows.len() as f32;
    g.mesh_bounds = g.rows.iter().map(|r| r.visuals.mesh_bounds).filter(|b| b.is_positive()).fold(Rect::NOTHING, |a, b| a.union(b));
    Arc::new(g)
}

/// One feed line: a selectable text whose id is its feed number, not its place among the lines drawn (an
/// `egui::Label` takes the next id of its `Ui`: while the feed scrolls, the selection would jump to other lines).
/// Drawn by egui's own label selection, so drag-select, double click and copy work as on labels.
fn feed_line(ui: &egui::Ui, at: egui::Pos2, id: egui::Id, galley: Arc<Galley>) -> egui::Response {
    let resp = ui.interact(Rect::from_min_size(at, galley.size()), id, Sense::click_and_drag());
    egui::text_selection::LabelSelectionState::label_text_selection(ui, &resp, at, galley, ui.visuals().text_color(), Stroke::NONE);
    resp
}

/// A feed line made from a worker's entry `seq` (a picture becomes a texture).
fn feed_item(ctx: &egui::Context, seq: &u64, e: &Entry, translate: bool, lang: &str) -> FeedItem {
    match e {
        Entry::Line(spans) => {
            // what Claude thinks and writes, in another language than the panel's: translated in the
            // background as it comes, so the hover bubble has it at once
            if let Some(body) = translate.then(|| said(spans)).flatten() {
                crate::translate::lookup(ctx, &body, lang);
            }
            FeedItem { seq: *seq, spans: spans.clone(), image: None, galley: None, expl: None, diff: None, diff_galley: None }
        }
        Entry::Edit(spans, d) => {
            FeedItem { seq: *seq, spans: spans.clone(), image: None, galley: None, expl: None, diff: Some(d.clone()), diff_galley: None }
        }
        Entry::Image(rgba, w, h) => {
            let img = egui::ColorImage::from_rgba_unmultiplied([*w, *h], rgba);
            let tex = ctx.load_texture(format!("shot{seq}"), img, TextureOptions::NEAREST);
            FeedItem { seq: *seq, spans: vec![], image: Some((tex, [*w, *h], rgba.clone())), galley: None, expl: None, diff: None, diff_galley: None }
        }
    }
}

impl App {
    /// The whole feed as text, one line per entry (Ctrl+A then Ctrl+C; the pictures left out).
    pub(super) fn feed_text(&self) -> String {
        let lines: Vec<String> = self.feed.iter().filter(|i| i.image.is_none()).map(|i| i.spans.iter().map(|s| s.text.as_str()).collect::<String>().trim_end().to_string()).collect();
        lines.join("\n")
    }

    /// New feed lines from the worker threads (copied once; laid out again only when the width changes).
    pub(super) fn pull_feed(&mut self, ctx: &egui::Context) {
        let (translate, lang) = {
            let st = self.worker.st.lock().unwrap();
            (st.flag("translate") && crate::translate::available(), st.str("lang"))
        };
        let d = self.dash.lock().unwrap();
        let since = self.feed_seq;
        for (seq, e) in d.lines.iter().filter(|(s, _)| *s > since) {
            let item = feed_item(ctx, seq, e, translate, &lang);
            self.feed_seq = *seq;
            self.feed.push_back(item);
        }
        // the feed's view cuts it to MAX_LINES (it knows the heights cut, to keep a view scrolled up in place);
        // this bound only holds when the feed is not drawn
        while self.feed.len() > 2 * MAX_LINES {
            self.feed.pop_front();
        }
    }

    pub(super) fn feed_view(&mut self, ui: &mut egui::Ui, partial: Option<Vec<Span>>, explain: &str) {
        let follow = std::mem::take(&mut self.follow);
        let (translate, lang) = {
            let st = self.worker.st.lock().unwrap();
            (st.flag("translate") && crate::translate::available(), st.str("lang"))
        };
        // not stuck to the bottom while a selection is dragged: an edge auto-scroll up would be pulled back down
        // (egui 0.31 only unsticks on the wheel or the scroll bar)
        let mut area = egui::ScrollArea::vertical().id_salt("feed").auto_shrink([false, false]).stick_to_bottom(!self.feed_drag);
        if follow {
            area = area.vertical_scroll_offset(f32::MAX);
        }
        let width = ui.available_width() - 14.0;
        let ppp = ui.ctx().pixels_per_point();
        // text rows grown above and below (the selection fills a row's box, which hugged accents and
        // descenders) and touching each other (a selection over several lines is one block); pictures keep a gap
        let pad = (1.5 * crate::fonts::size() / crate::fonts::BASE_SIZE * ppp).round() / ppp;
        let gap = 2.0;
        let gap_of = |item: &FeedItem| if item.image.is_some() { gap } else { 0.0 };
        // a memory edit's block, unfolded: under the line's text (after its hour and mark), at most DIFF_ROWS rows
        let mono_px = |s: f32| FontId::new(fonts::px(s), FontFamily::Monospace);
        let indent = ui.fonts(|f| f.layout_no_wrap("00:00:00 » ".into(), mono_px(FEED_SIZE), Color32::WHITE).size().x);
        let diff_w = (width - indent - 26.0).max(80.0);
        let diff_row = ui.fonts(|f| f.row_height(&mono_px(FEED_SIZE - 1.0)));
        // lay out what is new or what a width change invalidated (the rest is reused)
        let open = &self.feed_open;
        for item in self.feed.iter_mut() {
            let gen = self.font_gen;
            if item.image.is_none() && item.galley.as_ref().is_none_or(|(w, g, _)| (*w - width).abs() > 0.5 || *g != gen) {
                let spans = with_hour(&item.spans);
                let j = if milestone(&spans) {
                    ui.fonts(|f| hanging_job(f, &spans, width))
                } else {
                    job(&spans, FEED_SIZE, width, FontFamily::Monospace)
                };
                let g = pad_rows(ui.fonts(|f| f.layout_job(j)), pad);
                item.galley = Some((width, gen, g));
            }
            if let (Some(d), true) = (&item.diff, open.contains(&item.seq)) {
                if item.diff_galley.as_ref().is_none_or(|(w, g, _)| (*w - diff_w).abs() > 0.5 || *g != gen) {
                    item.diff_galley = Some((diff_w, gen, ui.fonts(|f| f.layout_job(diff_job(d, FEED_SIZE - 1.0, diff_w)))));
                }
            }
        }
        let block_h = |item: &FeedItem| match (&item.diff_galley, open.contains(&item.seq)) {
            (Some((_, _, dg)), true) => dg.size().y.min(DIFF_ROWS * diff_row) + 12.0,
            _ => 0.0,
        };
        let partial_galley = partial.map(|p| pad_rows(ui.fonts(|f| f.layout_job(job(&with_hour(&p), FEED_SIZE, width, FontFamily::Monospace))), pad));
        let height = |item: &FeedItem| match (&item.image, &item.galley) {
            (Some((_, [w, h], _)), _) => {
                let k = ((width * 0.5 * ppp) / *w as f32).floor().clamp(1.0, 2.0);
                *h as f32 * k / ppp
            }
            (_, Some((_, _, g))) => g.size().y + block_h(item),
            _ => 0.0,
        };
        let mut heights: Vec<f32> = self.feed.iter().map(height).collect();
        // the oldest lines past MAX_LINES go: a view scrolled up (reading back) moves up by their height, or the
        // lines under it would climb at each new line (the view stuck to the bottom stays there by itself)
        let cut_n = self.feed.len().saturating_sub(MAX_LINES);
        if cut_n > 0 {
            let cut: f32 = self.feed.iter().zip(&heights).take(cut_n).map(|(i, h)| h + gap_of(i)).sum();
            self.feed.drain(..cut_n);
            heights.drain(..cut_n);
            if !follow && !self.feed_slide.stuck {
                area = area.vertical_scroll_offset((self.feed_slide.top - cut).max(0.0));
            }
        }
        let partial_h = partial_galley.as_ref().map(|g| g.size().y).unwrap_or(0.0);
        let total: f32 = self.feed.iter().zip(&heights).map(|(i, h)| h + gap_of(i)).sum::<f32>() + partial_h;
        // what was added under the last line of the frame before (new lines, a new row of the one being written)
        let grown = self.feed_slide.tail.map_or(0.0, |(seq, below)| {
            let mut under = partial_h;
            for (item, h) in self.feed.iter().zip(&heights).rev() {
                if item.seq == seq {
                    return under - below;
                }
                under += h + gap_of(item);
            }
            0.0 // that line is gone (another game, a cleared feed): nothing to slide
        });
        self.feed_slide.tail = self.feed.back().map(|i| (i.seq, partial_h));
        // test: CLAUDE_POKEMON_SNAPSHOT_SLIDE=0.5 holds the slide at that part of the way (a picture of it)
        let held = self.snapshot.as_ref().and_then(|_| std::env::var("CLAUDE_POKEMON_SNAPSHOT_SLIDE").ok()).and_then(|v| v.parse::<f32>().ok());
        let (mut slide, was_end, dragging) = (self.feed_slide.left, self.feed_slide.end, self.feed_drag);
        let dt = ui.input(|i| i.stable_dt).min(0.1);
        self.feed_rect = ui.available_rect_before_wrap();
        if !egui::text_selection::LabelSelectionState::load(ui.ctx()).has_selection() {
            self.sel_span = None;
        }
        let span = self.sel_span.map(|(a, b)| a.min(b)..=a.max(b));
        let (pressed, down, seen_at) = ui.input(|i| (i.pointer.primary_pressed(), i.pointer.primary_down(), i.pointer.interact_pos()));
        let pointer = match seen_at {
            Some(p) => {
                self.feed_pos = Some(p);
                Some(p)
            }
            // the mouse left the window during a drag (the taskbar, the screen's edge): the system no longer says
            // where it is. The drag goes on from the last place seen, pushed past the edge it left by, so the
            // feed keeps scrolling until the button is released.
            None if self.feed_drag && down => self.feed_pos.map(|p| {
                let s = ui.ctx().screen_rect();
                if p.y >= s.bottom() - 24.0 {
                    pos2(p.x, p.y.max(s.bottom() + 40.0))
                } else if p.y <= s.top() + 24.0 {
                    pos2(p.x, p.y.min(s.top() - 40.0))
                } else {
                    p
                }
            }),
            None => None,
        };
        let mut fd = FeedDraw {
            width,
            indent,
            diff_row,
            feed_all: self.feed_all,
            open: &self.feed_open,
            translate,
            lang: &lang,
            explain,
            pointer,
            pressed,
            down,
            act: None,
            shot_rects: Vec::new(),
            flips: Vec::new(),
            seen: None,
            sel_span: self.sel_span,
            feed_drag: self.feed_drag && down,
        };
        let shown = area.show_viewport(ui, |ui, view| {
            ui.set_height(total);
            // the slide: only while the view sits at the bottom (egui keeps it there), not during a selection drag
            // (the view is then free). What moves the lines up is the growth of the scrolled height, not of the
            // content: a feed shorter than its panel just gets its new lines under the others.
            let end = total.max(view.height());
            let stuck = !dragging && view.max.y >= was_end - 1.0;
            let view_top = view.min.y;
            if stuck {
                let moved = end - (total - grown).max(view.height());
                slide = (slide + moved * held.unwrap_or(1.0)).clamp(-view.height(), view.height());
                if held.is_none() {
                    slide *= (-dt / FEED_SLIDE).exp();
                }
                if slide.abs() < 0.5 {
                    slide = 0.0;
                } else if held.is_none() {
                    ui.ctx().request_repaint();
                }
            } else {
                slide = 0.0;
            }
            // egui moves the view to the new bottom one frame after the content grew: that frame is drawn where
            // the view still is, so the slide starts from what was on screen
            let shift = if stuck { ((slide - (end - view.max.y)) * ppp).round() / ppp } else { 0.0 };
            let top = ui.min_rect().top() + shift;
            let view = view.translate(vec2(0.0, -shift));
            let mut y = 0.0;
            for (item, h) in self.feed.iter_mut().zip(&heights) {
                let selected = item.image.is_none() && span.as_ref().is_some_and(|s| s.contains(&item.seq));
                if (y + h >= view.min.y && y <= view.max.y) || selected {
                    let rect = Rect::from_min_size(pos2(ui.min_rect().left(), top + y), vec2(width, *h));
                    fd.entry(ui, item, *h, rect);
                }
                y += h + gap_of(item);
            }
            if let Some(g) = partial_galley {
                feed_line(ui, pos2(ui.min_rect().left(), top + y), egui::Id::new("feed-partial"), g);
            }
            // a selection dragged past the top or bottom: the feed scrolls, and the selection takes in the lines
            // that come into view (the labels' own selection follows the pointer, which is past them all)
            if let (true, Some(p), Some((a, _))) = (fd.feed_drag, fd.pointer, fd.sel_span) {
                let dir = edge_scroll(ui, ui.clip_rect(), p, 16.0);
                if let Some((first, last)) = fd.seen.filter(|_| dir != 0.0) {
                    fd.sel_span = Some((a, if dir < 0.0 { first } else { last }));
                }
            }
            let _ = self.feed.back().map(|i| i.seq);
            (slide, end, view_top, stuck)
        });
        (self.feed_slide.left, self.feed_slide.end, self.feed_slide.top, self.feed_slide.stuck) = shown.inner;
        let FeedDraw { act, shot_rects, flips, sel_span, feed_drag, .. } = fd;
        for seq in flips {
            if !self.feed_open.remove(&seq) {
                self.feed_open.insert(seq);
            }
        }
        self.shot_rects = shot_rects;
        self.sel_span = sel_span;
        self.feed_drag = feed_drag;
        if let Some(a) = act {
            self.shot_act(ui.ctx(), a);
        }
    }
}

/// The feed's lines being drawn (`App::feed_view`): what each one needs to know, and what they ask for.
struct FeedDraw<'a> {
    width: f32,
    /// a memory edit's unfolded block: its left edge (after the line's hour and mark), the height of one of its rows
    indent: f32,
    diff_row: f32,
    /// the whole feed selected (Ctrl+A)
    feed_all: bool,
    /// the memory edits unfolded
    open: &'a std::collections::HashSet<u64>,
    translate: bool,
    lang: &'a str,
    explain: &'a str,
    /// the mouse (pushed past the window's edge it left by during a drag), pressed this frame, held down
    pointer: Option<egui::Pos2>,
    pressed: bool,
    down: bool,
    /// a screenshot clicked or its menu used
    act: Option<ShotAct>,
    shot_rects: Vec<Rect>,
    /// memory edits clicked this frame (folded / unfolded after the drawing)
    flips: Vec<u64>,
    /// the text lines in view, first and last (a drag past an edge reaches them)
    seen: Option<(u64, u64)>,
    sel_span: Option<(u64, u64)>,
    feed_drag: bool,
}

impl FeedDraw<'_> {
    /// A feed entry in view (or selected), drawn in `rect` (`h` its height): a screenshot or a text line.
    fn entry(&mut self, ui: &mut egui::Ui, item: &mut FeedItem, h: f32, rect: Rect) {
        if let Some((tex, [w, ih], _)) = &item.image {
            self.shot(ui, item.seq, tex, [*w, *ih], h, rect);
        } else if item.galley.is_some() {
            self.line(ui, item, rect);
        }
    }

    /// A screenshot in the feed (`size` its pixels): a click shows it big over the feed, a right click opens its menu.
    fn shot(&mut self, ui: &mut egui::Ui, seq: u64, tex: &TextureHandle, size: [usize; 2], h: f32, rect: Rect) {
        let [w, ih] = size;
        let size = vec2(w as f32 * (h / ih as f32), h);
        let shot = Rect::from_min_size(rect.min, size);
        ui.painter().image(tex.id(), shot, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
        // click: shown big over the feed; right click: its menu
        let resp = ui.interact(shot, egui::Id::new(("shot", seq)), Sense::click()).on_hover_cursor(egui::CursorIcon::ZoomIn);
        if resp.hovered() {
            ui.painter().rect_stroke(shot, 0.0, Stroke::new(2.0, col::GOLD), StrokeKind::Inside);
        }
        if resp.clicked() {
            self.act = Some(ShotAct::Open(seq));
        }
        resp.context_menu(|ui| shot_menu(ui, seq, false, &mut self.act));
        self.shot_rects.push(shot.intersect(ui.clip_rect()));
    }

    /// A text line of the feed: its milestone band, its selectable text, a memory edit's mark and block, the selection
    /// dragged over it, and its bubble under the mouse.
    fn line(&mut self, ui: &mut egui::Ui, item: &mut FeedItem, rect: Rect) {
        let Some((_, _, g)) = &item.galley else { return };
        if milestone(&item.spans) {
            // a milestone (League beaten, goals done, replay): a gold band behind the mark and the text, from the
            // end of the hour (laid out with a hanging indent: its rows all start there)
            let hour = g.rows.first().and_then(|r| r.glyphs.iter().find(|x| x.section_index > 0)).map_or(0.0, |x| x.pos.x);
            let band = Rect::from_min_max(pos2(rect.left() + hour - 5.0, rect.top()), rect.max);
            ui.painter().rect_filled(band, 3.0, Color32::from_rgba_unmultiplied(255, 203, 5, 34));
            ui.painter().rect_filled(Rect::from_min_size(band.min, vec2(3.0, band.height())), 0.0, col::GOLD);
        }
        if self.feed_all {
            // (Ctrl+A: every line highlighted as a selection)
            ui.painter().rect_filled(Rect::from_min_size(rect.min, g.size()), 0.0, ui.visuals().selection.bg_fill);
        }
        let mut resp = feed_line(ui, rect.min, egui::Id::new(("feed-line", item.seq)), g.clone());
        if item.diff.is_some() {
            // a memory edit: a click on the line unfolds what changed under it (a mark after the
            // text says which way it is); a drag still selects the text
            resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand);
            self.diff(ui, item, g, rect, &resp);
        }
        if rect.intersects(ui.clip_rect()) {
            self.seen = Some(self.seen.map_or((item.seq, item.seq), |(a, _)| (a, item.seq)));
        }
        // the lines the selection is dragged over (pressed on one, then the mouse on another)
        let over = self.pointer.is_some_and(|p| rect.contains(p) && ui.clip_rect().contains(p));
        if over && self.pressed {
            self.sel_span = Some((item.seq, item.seq));
            self.feed_drag = true;
        } else if over && self.down {
            if let Some((a, _)) = self.sel_span {
                self.sel_span = Some((a, item.seq));
            }
        }
        // the bubble while the mouse is over the line: its translation (what Claude wrote in another
        // language than the panel's), then its explanation (worked out once per language)
        if resp.hovered() && item.spans.len() > 2 {
            self.bubble(ui, item, resp);
        }
    }

    /// A memory edit's line (`g` its text, `resp` its response): the mark after the text (clickable too) and, unfolded,
    /// the block of what changed under it.
    fn diff(&mut self, ui: &mut egui::Ui, item: &FeedItem, g: &Galley, rect: Rect, resp: &egui::Response) {
        let unfolded = self.open.contains(&item.seq);
        if let Some(row) = g.rows.last() {
            let c = pos2(rect.left() + row.rect.right() + 12.0, rect.top() + row.rect.center().y);
            // the mark itself is clickable too (a square around it, the row's height)
            let hit = Rect::from_center_size(c, vec2(22.0, row.rect.height().max(18.0)));
            let arrow = ui
                .interact(hit, egui::Id::new(("diff-arrow", item.seq)), Sense::click())
                .on_hover_cursor(egui::CursorIcon::PointingHand);
            if arrow.clicked() {
                self.flips.push(item.seq);
            }
            let hot = resp.hovered() || arrow.hovered();
            let s = 4.5;
            let pts = if unfolded {
                vec![c + vec2(-s, -s * 0.55), c + vec2(s, -s * 0.55), c + vec2(0.0, s * 0.75)]
            } else {
                vec![c + vec2(-s * 0.55, -s), c + vec2(-s * 0.55, s), c + vec2(s * 0.75, 0.0)]
            };
            ui.painter().add(egui::Shape::convex_polygon(pts, if hot { col::LIGHT } else { col::GREY }, Stroke::NONE));
        }
        if resp.clicked() {
            self.flips.push(item.seq);
        }
        if let (true, Some((_, _, dg))) = (unfolded, &item.diff_galley) {
            // the block: its own scroll area past DIFF_ROWS rows (the wheel scrolls it first)
            let view_h = dg.size().y.min(DIFF_ROWS * self.diff_row);
            let outer = Rect::from_min_size(pos2(rect.left() + self.indent, rect.top() + g.size().y + 2.0), vec2(self.width - self.indent, view_h + 8.0));
            ui.painter().rect(outer, 4.0, hex(0x10151c), Stroke::new(1.0, hex(0x2a3340)), StrokeKind::Inside);
            let inner = Rect::from_min_max(outer.min + vec2(8.0, 4.0), outer.max - vec2(4.0, 4.0));
            let mut child = ui.new_child(egui::UiBuilder::new().max_rect(inner).layout(Layout::top_down(Align::Min)));
            egui::ScrollArea::vertical().id_salt(("diff", item.seq)).max_height(view_h).auto_shrink([false, true]).show(&mut child, |ui| {
                ui.add(egui::Label::new(dg.clone()).selectable(true));
            });
        }
    }

    /// The bubble of the line under the mouse (`resp` its response): its translation, then its explanation (worked
    /// out once per language).
    fn bubble(&self, ui: &egui::Ui, item: &mut FeedItem, resp: egui::Response) {
        let translated = self.translate.then(|| said(&item.spans)).flatten().and_then(|body| crate::translate::lookup(ui.ctx(), &body, self.lang));
        if self.explain != "off" && item.expl.as_ref().is_none_or(|(l, _)| l != self.explain) {
            let mark = item.spans[1].text.trim().to_string();
            let body: String = item.spans[2..].iter().map(|s| s.text.as_str()).collect();
            item.expl = Some((self.explain.to_string(), crate::explain::explain(&mark, &body, self.explain)));
        }
        let explained = item.expl.as_ref().filter(|_| self.explain != "off").and_then(|(_, e)| e.as_deref());
        if translated.is_some() || explained.is_some() {
            resp.on_hover_ui(|ui| line_bubble(ui, &translated, explained));
        }
    }
}

/// What the bubble of a feed line shows: its translation (or why there is none yet), then its explanation.
fn line_bubble(ui: &mut egui::Ui, translated: &Option<crate::translate::Lookup>, explained: Option<&str>) {
    ui.set_max_width(620.0);
    let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
    match translated {
        Some(crate::translate::Lookup::Ready(t)) => {
            ui.label(RichText::new(t.as_str()).font(prop(15.0)).color(col::TEXT));
        }
        Some(crate::translate::Lookup::Pending) => {
            ui.label(RichText::new(tr("traduction en cours…", "translating…")).font(prop(14.0)).color(col::DIM).italics());
        }
        Some(crate::translate::Lookup::Unavailable(why)) => {
            ui.label(RichText::new(trf!("pas de traduction : {why}", "no translation: {why}")).font(prop(13.0)).color(col::DIM));
        }
        None => {}
    }
    if let Some(e) = explained {
        if translated.is_some() {
            ui.separator();
        }
        ui.label(RichText::new(e).font(prop(if translated.is_some() { 13.0 } else { 15.0 })).color(if translated.is_some() { col::GREY } else { col::LIGHT }));
    }
}
