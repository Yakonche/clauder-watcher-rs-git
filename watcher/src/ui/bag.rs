//! The Partie panel's bag tab: the items, their pictures and hover bubbles.

use super::*;

/// An item's picture in `slot`, at a whole number of screen pixels per picture pixel when it fits; a dot of the
/// pocket's colour while the picture is not there.
fn item_icon(ui: &egui::Ui, slot: Rect, it: &Value, tint: Color32, icon: IconOf) {
    let p = ui.painter();
    if let Some((tex, [w, h])) = it["icon"].as_str().and_then(icon) {
        let ppp = ui.ctx().pixels_per_point();
        let fit = (slot.width() * ppp / w as f32).min(slot.height() * ppp / h as f32);
        let k = if fit >= 1.0 { fit.floor() } else { fit };
        let size = vec2(w as f32, h as f32) * k / ppp;
        let min = ((slot.center() - size / 2.0).to_vec2() * ppp).round() / ppp;
        p.image(tex, Rect::from_min_size(min.to_pos2(), size), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
    } else {
        p.circle_filled(slot.center(), slot.width().min(slot.height()) * 0.14, tint.gamma_multiply(0.55));
    }
}

/// The Partie panel's "Sac" tab: the bag, pocket by pocket, in the panel's language, as a list (one line per
/// item) or a grid (one tile per item). Returns the view picked with the switch of its first line.
pub(super) fn bag_view(ui: &mut egui::Ui, g: &Value, lang: &str, grid: bool, icon: IconOf) -> Option<bool> {
    let s = BagLook { lang, font: mono(SIDE_SIZE), small: mono(SIDE_SIZE - 2.0), bold: FontId::new(SIDE_SIZE, FontFamily::Name("bold".into())), line: hex(0x2a3340) };
    let Some(pockets) = g["pockets"].as_array().filter(|p| !p.is_empty()) else {
        let t = s.word(
            "sac illisible pour l'instant (écran titre, ou l'émulateur démarre)",
            "bag not readable yet (title screen, or the emulator is starting)",
            "バッグは まだ よめません（タイトルがめん、または エミュレーターの きどうちゅう）",
        );
        ui.label(RichText::new(t).font(s.font.clone()).color(col::DIM));
        return None;
    };
    let total: usize = pockets.iter().map(|p| p["items"].as_array().map(|a| a.len()).unwrap_or(0)).sum();
    let mut pick = None;
    ui.horizontal(|ui| {
        ui.label(RichText::new(s.word("Argent", "Money", "おこづかい")).font(s.font.clone()).color(col::GREY));
        // every digit, in groups of three
        let money = g["money"].as_u64().unwrap_or(0).to_string();
        let money: String = money.chars().enumerate().flat_map(|(i, c)| (i > 0 && (money.len() - i) % 3 == 0).then_some(' ').into_iter().chain([c])).collect();
        ui.label(RichText::new(format!("{money} ₽")).font(s.font.clone()).color(col::GOLD));
        ui.add_space(12.0);
        ui.label(RichText::new(format!("{total} {}", s.word("objet(s) différent(s)", "different item(s)", "しゅるい"))).font(s.font.clone()).color(col::GREY));
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
            ui.add_space(12.0);
            // (laid out from the right: the last one first)
            let views = [(tr("grille", "grid"), grid, tr("une tuile par objet", "one tile per item")), (tr("liste", "list"), !grid, tr("une ligne par objet", "one line per item"))];
            if let Some(i) = toggles(ui, &views, col::CLAUDE) {
                pick = Some(i == 0);
            }
        });
    });
    ui.add_space(4.0);
    // the item under the mouse: (name, quantity when its pocket counts, description, the pocket's colour)
    let mut hover: BagHover = None;
    egui::ScrollArea::vertical().id_salt("bag").auto_shrink([false, false]).show(ui, |ui| {
        let width = ui.available_width() - 12.0;
        for p in pockets {
            bag_pocket(ui, &s, p, width, grid, icon, &mut hover);
        }
        ui.add_space(8.0);
    });
    // the bubble: the item's name, its number, what the game says of it; it follows the mouse and comes in fast
    let t = ui.ctx().animate_bool_with_time(egui::Id::new("bag-bubble"), hover.is_some(), 0.1);
    if let (Some((name, qty, desc, tint)), Some(p)) = (hover, ui.ctx().pointer_latest_pos()) {
        item_bubble(ui.ctx(), p, &name, qty, desc.as_deref(), tint, t);
    }
    pick
}

/// The item under the mouse: (name, quantity when its pocket counts, description, the pocket's colour).
type BagHover = Option<(String, Option<u64>, Option<String>, Color32)>;

/// What the bag is drawn with: the panel's language, the fonts, the rules' colour.
struct BagLook<'a> {
    lang: &'a str,
    font: FontId,
    small: FontId,
    bold: FontId,
    line: Color32,
}

impl BagLook<'_> {
    /// The word of the panel's language.
    fn word(&self, fr: &'static str, en: &'static str, jp: &'static str) -> &'static str {
        match self.lang {
            "en" => en,
            "jp" => jp,
            _ => fr,
        }
    }

    /// A machine's name with the move it teaches ("CS07 · CASCADE"), for the bubble.
    fn full_name(&self, it: &Value, name: String) -> String {
        let own = match self.lang {
            "en" => "move_en",
            "jp" => "move_jp",
            _ => "move_fr",
        };
        match [own, "move_fr", "move_en"].iter().find_map(|k| it[*k].as_str()) {
            Some(m) => format!("{name} · {m}"),
            None => name,
        }
    }

    /// Its description in the panel's language, else in the one the game gives.
    fn desc_of(&self, it: &Value) -> Option<String> {
        let own = match self.lang {
            "en" => "desc_en",
            "jp" => "desc_jp",
            _ => "desc_fr",
        };
        [own, "desc_fr", "desc_en"].iter().find_map(|k| it[*k].as_str()).map(str::to_string)
    }

    /// An item's name in the panel's language.
    fn text_of(&self, it: &Value) -> String {
        it[self.lang].as_str().or(it["fr"].as_str()).or(it["name"].as_str()).unwrap_or("?").to_string()
    }
}

/// One pocket of the bag: its name, its count and a rule, then its items as a list or as tiles.
fn bag_pocket(ui: &mut egui::Ui, s: &BagLook, p: &Value, width: f32, grid: bool, icon: IconOf, hover: &mut BagHover) {
    let items = p["items"].as_array().cloned().unwrap_or_default();
    let (name, counted, tint) = match p["pocket"].as_str().unwrap_or("") {
        "key" => (s.word("Objets rares", "Key Items", "たいせつなもの"), false, col::MAG),
        "balls" => (s.word("Poké Balls", "Poké Balls", "ボール"), true, col::RED),
        "tm" => (s.word("CT & CS", "TMs & HMs", "わざマシン"), true, col::CYAN),
        "berries" => (s.word("Baies", "Berries", "きのみ"), true, col::GREEN),
        "medicine" => (s.word("Médicaments", "Medicine", "かいふく"), true, hex(0xff8fb1)),
        "mail" => (s.word("Courrier", "Mail", "メール"), true, col::BLUE),
        "battle" => (s.word("Objets de combat", "Battle Items", "せんとうよう"), true, col::YELLOW),
        _ => (s.word("Objets", "Items", "どうぐ"), true, col::GOLD),
    };
    // the pocket's name, its count, a rule to the right edge
    ui.add_space(8.0);
    let (hr, _) = ui.allocate_exact_size(vec2(width, fonts::px(SIDE_SIZE) + 8.0), Sense::hover());
    let y = hr.center().y;
    let pt = ui.painter();
    pt.circle_filled(pos2(hr.left() + 5.0, y), 4.0, tint);
    let t = pt.text(pos2(hr.left() + 16.0, y), Align2::LEFT_CENTER, name, s.bold.clone(), col::GOLD);
    let count = if items.is_empty() { s.word("vide", "empty", "なし").to_string() } else { items.len().to_string() };
    let c = pt.text(pos2(t.right() + 8.0, y), Align2::LEFT_CENTER, count, s.small.clone(), col::DIM);
    pt.line_segment([pos2(c.right() + 10.0, y), pos2(hr.right(), y)], Stroke::new(1.0, s.line));
    ui.add_space(2.0);
    if !grid {
        bag_list(ui, s, &items, width, counted, tint, icon, hover);
        return;
    }
    // tiles: as many columns as fit, all the same width
    let gap = 6.0;
    let cols = (((width + gap) / (104.0 + gap)).floor() as usize).max(1);
    let tile_w = ((width - gap * (cols - 1) as f32) / cols as f32).floor();
    let text_h = (fonts::px(SIDE_SIZE - 2.0) + 3.0) * 2.0;
    let icon_h = 44.0;
    let tile = Tile { size: vec2(tile_w, 8.0 + icon_h + 4.0 + text_h + 6.0), w: tile_w, icon_h, text_h };
    for row in items.chunks(cols) {
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = gap;
            for it in row {
                bag_tile(ui, s, it, &tile, counted, tint, icon, hover);
            }
        });
        ui.add_space(gap);
    }
}

/// A pocket as a list: one line per item, its picture, its name, its number.
#[allow(clippy::too_many_arguments)]
fn bag_list(ui: &mut egui::Ui, s: &BagLook, items: &[Value], width: f32, counted: bool, tint: Color32, icon: IconOf, hover: &mut BagHover) {
    let row_h = (fonts::px(SIDE_SIZE) + 14.0).max(30.0);
    for (i, it) in items.iter().enumerate() {
        let (rect, resp) = ui.allocate_exact_size(vec2(width, row_h), Sense::hover());
        let pt = ui.painter();
        if resp.hovered() {
            pt.rect_filled(rect, 5.0, hex(0x1d2733));
            *hover = Some((s.full_name(it, s.text_of(it)), counted.then(|| it["qty"].as_u64().unwrap_or(1)), s.desc_of(it), tint));
        } else if i % 2 == 1 {
            pt.rect_filled(rect, 5.0, Color32::from_white_alpha(5));
        }
        let side = row_h - 4.0;
        let slot = Rect::from_min_size(pos2(rect.left() + 6.0, rect.top() + 2.0), vec2(side, side));
        item_icon(ui, slot, it, tint, icon);
        pt.text(pos2(slot.right() + 10.0, rect.center().y), Align2::LEFT_CENTER, s.text_of(it), s.font.clone(), col::LIGHT);
        if counted {
            let qty = format!("× {}", it["qty"].as_u64().unwrap_or(1));
            pt.text(pos2(rect.right() - 8.0, rect.center().y), Align2::RIGHT_CENTER, qty, s.font.clone(), col::CYAN);
        }
    }
}

/// A grid's tile: its size, its width, the picture's height, the name's two lines' height.
struct Tile {
    size: egui::Vec2,
    w: f32,
    icon_h: f32,
    text_h: f32,
}

/// One item's tile in the grid: its picture, its name on two lines at most, its number in a badge.
#[allow(clippy::too_many_arguments)]
fn bag_tile(ui: &mut egui::Ui, s: &BagLook, it: &Value, tile: &Tile, counted: bool, tint: Color32, icon: IconOf, hover: &mut BagHover) {
    let (rect, resp) = ui.allocate_exact_size(tile.size, Sense::hover());
    let pt = ui.painter();
    let fill = if resp.hovered() { hex(0x1d2733) } else { hex(0x131820) };
    pt.rect(rect, 8.0, fill, Stroke::new(1.0, if resp.hovered() { tint.gamma_multiply(0.7) } else { s.line }), StrokeKind::Inside);
    let slot = Rect::from_min_size(pos2(rect.left(), rect.top() + 8.0), vec2(tile.w, tile.icon_h));
    item_icon(ui, slot, it, tint, icon);
    let text = s.text_of(it);
    let mut job = LayoutJob::simple(text.clone(), s.small.clone(), col::LIGHT, tile.w - 8.0);
    job.wrap.max_rows = 2;
    job.wrap.overflow_character = Some('…');
    job.halign = Align::Center;
    let galley = ui.fonts(|f| f.layout_job(job));
    let top = slot.bottom() + 4.0 + (tile.text_h - galley.size().y).max(0.0) / 2.0;
    pt.galley(pos2(rect.center().x, top), galley, col::LIGHT);
    let qty = it["qty"].as_u64().unwrap_or(1);
    if counted {
        let badge = pt.layout_no_wrap(format!("×{qty}"), s.small.clone(), col::CYAN);
        let r = Rect::from_min_size(pos2(rect.right() - badge.size().x - 12.0, rect.top() + 5.0), badge.size() + vec2(8.0, 2.0));
        pt.rect_filled(r, 6.0, hex(0x0c1117));
        pt.galley(r.min + vec2(4.0, 1.0), badge, col::CYAN);
    }
    if resp.hovered() {
        *hover = Some((s.full_name(it, text), counted.then_some(qty), s.desc_of(it), tint));
    }
}

/// The bag's bubble at the mouse `p` (under it to the right; on the other side when it would leave the window):
/// the item's name, "× n", and its description on lines of at most 340 points. `t`: 0..1 as it appears.
fn item_bubble(ctx: &egui::Context, p: egui::Pos2, name: &str, qty: Option<u64>, desc: Option<&str>, tint: Color32, t: f32) {
    let a = |c: Color32| Color32::from_rgba_unmultiplied(c.r(), c.g(), c.b(), (255.0 * t) as u8);
    let bold = FontId::new(SIDE_SIZE, FontFamily::Name("bold".into()));
    let (title, count, body) = ctx.fonts(|f| {
        let title = f.layout_no_wrap(name.to_string(), bold, a(col::GOLD));
        let count = qty.map(|q| f.layout_no_wrap(format!("× {q}"), mono(SIDE_SIZE), a(col::CYAN)));
        let body = desc.map(|d| f.layout(d.to_string(), FontId::new(15.0, FontFamily::Proportional), a(col::LIGHT), 340.0f32.max(title.size().x)));
        (title, count, body)
    });
    let head_w = title.size().x + count.as_ref().map_or(0.0, |c| 14.0 + c.size().x);
    let head_h = title.size().y.max(count.as_ref().map_or(0.0, |c| c.size().y));
    let body_size = body.as_ref().map_or(egui::Vec2::ZERO, |b| b.size() + vec2(0.0, 7.0));
    let size = vec2(head_w.max(body_size.x), head_h + body_size.y) + vec2(22.0, 16.0);
    let screen = ctx.screen_rect();
    let mut min = p + vec2(18.0, 20.0);
    if min.x + size.x > screen.right() - 8.0 {
        min.x = p.x - 14.0 - size.x;
    }
    if min.y + size.y > screen.bottom() - 8.0 {
        min.y = p.y - 14.0 - size.y;
    }
    let ppp = ctx.pixels_per_point();
    let min = pos2((min.x.max(8.0) * ppp).round() / ppp, (min.y.max(8.0) * ppp).round() / ppp);
    let r = Rect::from_min_size(min, size);
    let pt = ctx.layer_painter(egui::LayerId::new(egui::Order::Tooltip, egui::Id::new("bag-bubble")));
    pt.rect_filled(r.translate(vec2(0.0, 3.0)).expand(2.0), 10.0, Color32::from_black_alpha((110.0 * t) as u8));
    pt.rect_filled(r, 8.0, a(hex(0x0f1216)));
    pt.rect_stroke(r, 8.0, Stroke::new(1.5, a(tint)), StrokeKind::Inside);
    let at = r.min + vec2(11.0, 8.0);
    pt.galley(at + vec2(0.0, (head_h - title.size().y) / 2.0), title, Color32::WHITE);
    if let Some(c) = count {
        pt.galley(pos2(r.right() - 11.0 - c.size().x, at.y + (head_h - c.size().y) / 2.0), c, Color32::WHITE);
    }
    if let Some(b) = body {
        pt.galley(at + vec2(0.0, head_h + 7.0), b, Color32::WHITE);
    }
}
