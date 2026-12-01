//! The window: header, live feed (left), game screen + agent/usage + minimap (middle), team (right),
//! order box and key help (bottom); the game menu over everything at launch and on F8, the agent's instructions
//! (F1) and the text font (F12) the same way. A game controller takes the game over from the agent.
//! Everything the keys do is also a button (bottom bar), for the mouse.

use crate::model::{col, dollars, en, fmt_n, fmt_t, hex, money, tr, Diff, Entry, Shared, Span, MAX_LINES};
use crate::trf;
use crate::sys::{self, Frames};
use crate::usage;
use crate::worker::{title_of, Worker, EFFORTS, MODELS, SPEEDS};
use crate::fonts::{self, mono};
use crate::{cards, minimap};
use eframe::egui::{
    self, pos2, text::LayoutJob, vec2, Align, Align2, Color32, FontFamily, FontId, Galley, Key, Layout, Margin, Rect,
    RichText, Sense, Stroke, StrokeKind, TextFormat, TextureHandle, TextureId, TextureOptions,
};
use serde_json::{json, Value};
use std::collections::{HashMap, VecDeque};
use std::sync::Arc;
use std::time::{Duration, Instant};

const FEED_SIZE: f32 = 14.0;
/// The feed's rise when lines are added at the bottom: the time (seconds) in which the distance left shrinks by e
/// (0.055: nine tenths of the way in an eighth of a second, whatever the number of lines).
const FEED_SLIDE: f32 = 0.055;
/// seconds the game screen takes to change size (normal / grand / seul)
const SIZE_MOVE: f32 = 0.35;

/// The feed's slide (see `App::feed_view`): the feed stays stuck to its bottom, and what is added there used to
/// show at once, the lines above jumping up by as much. They are drawn `left` lower than their place instead, and
/// that distance runs out.
/// The Partie panel's tabs.
#[derive(Clone, Copy, PartialEq)]
enum PartyTab {
    Team,
    Bag,
    Dex,
    Boxes,
    Options,
}

#[derive(Default)]
struct FeedSlide {
    /// how far (points) the lines are still drawn under their place
    left: f32,
    /// the last line of the frame before, and the height then under it (the line being written): what is found
    /// under that line now is what was added (the feed also loses lines at its top, so its height says nothing)
    tail: Option<(u64, f32)>,
    /// where the content ended in the view at the frame before (the view sits there while stuck to the bottom)
    end: f32,
    /// the view's top at the frame before, and whether it sat at the bottom then (lines cut at the feed's top
    /// move a view scrolled up by their height, so it keeps showing the same lines)
    top: f32,
    stuck: bool,
}
const SIDE_SIZE: f32 = 14.0;

/// Controller buttons → game buttons (Xbox names; PlayStation: cross = A, circle = B). X/Y (square/triangle),
/// the back triggers LT/RT (L2/R2), the sticks and their clicks do nothing.
const PAD_MAP: [(gilrs::Button, &str); 10] = [
    (gilrs::Button::South, "a"),
    (gilrs::Button::East, "b"),
    (gilrs::Button::Start, "start"),
    (gilrs::Button::Select, "select"),
    (gilrs::Button::DPadUp, "up"),
    (gilrs::Button::DPadDown, "down"),
    (gilrs::Button::DPadLeft, "left"),
    (gilrs::Button::DPadRight, "right"),
    (gilrs::Button::LeftTrigger, "l"),
    (gilrs::Button::RightTrigger, "r"),
];

/// Names the agent's instructions may use (filled in for each game by the engine, agent.py).
const TEMPLATE_FIELDS: [&str; 13] = [
    "title", "rom", "goal", "after_note", "grid_note", "goto_note", "map_note", "catch_note", "switch_note", "exp_note", "blocked_note", "buttons_note", "menu_note",
];

/// What each field becomes (tooltips of the editor's insert buttons): French, English.
const FIELD_TIPS: [(&str, &str); 13] = [
    ("nom du jeu (« Pokémon Rouge »...)", "the game's name (\"Pokémon Red\"...)"),
    ("fichier ROM du jeu", "the game's ROM file"),
    ("objectif de la partie", "the game's goal"),
    ("objectifs d'après-ligue de ce jeu (Mewtwo, Kanto et Red, Zone de Combat, Pokédex…)", "this game's post-League goals (Mewtwo, Kanto and Red, Battle Frontier, Pokédex…)"),
    ("comment lire les coordonnées x / y", "how to read the x / y coordinates"),
    ("comment marche ./g goto", "how ./g goto works"),
    ("légende de ./g map pour ce jeu", "the ./g map legend for this game"),
    ("comment capturer", "how to catch"),
    ("comment changer de Pokémon en combat", "how to switch Pokémon in battle"),
    ("où obtenir le Multi Exp dans ce jeu et comment il marche", "where to get the Exp. Share in this game and how it works"),
    ("quoi faire quand le chemin est bloqué", "what to do when the way is blocked"),
    ("boutons de la console (L/R sur GBA)", "the console's buttons (L/R on GBA)"),
    ("comment naviguer dans les menus", "how to move through the menus"),
];

/// What a key or a bottom-bar button does.
#[derive(Clone, Copy, PartialEq)]
enum Act {
    Auto,
    Stop,
    Model,
    Effort,
    Palette,
    Sound,
    Games,
    Speed,
    Lang,
    Editor,
    Fonts,
    Fullscreen,
    Explain,
    Pad,
    Follow,
    Quit,
    /// the colours of a monochrome Game Boy game
    Colours,
}

/// The menus of F4, F5 and F9.
#[derive(Clone, Copy, PartialEq)]
enum Pick {
    Model,
    Effort,
    Speed,
    /// the screen's display filter (F6)
    Look,
    /// the colours of a monochrome Game Boy game
    Palette,
}

/// Display filters of the game screen (setting `look`): (name, label, note, English label, English note). Only
/// what the owner sees: the agent's screenshots stay sharp, in the game's own colours.
const LOOKS: [(&str, &str, &str, &str, &str); 6] = [
    ("net", "net", "pixels exacts, tels que le jeu les envoie", "sharp", "exact pixels, as the game sends them"),
    ("lisse", "lissé", "pixels fondus entre eux (moins d'escaliers, plus flou)", "smooth", "pixels blended together (fewer jaggies, blurrier)"),
    ("grille", "grille LCD", "la grille noire entre les pixels d'un écran de console", "LCD grid", "the black grid between a console screen's pixels"),
    ("lignes", "lignes", "lignes sombres horizontales, comme sur une télé", "scanlines", "dark horizontal lines, as on a TV"),
    ("lcd", "couleurs d'époque", "couleurs plus douces et plus sombres, comme l'écran de la GBA / GBC", "period colours", "softer, darker colours, like the GBA / GBC screen"),
    ("lcd-grille", "couleurs d'époque + grille", "les deux : le plus proche d'une vraie console", "period colours + grid", "both: the closest to a real console"),
];

/// The Game Boy palettes' English names (the engine's labels are French: games.DMG_PALETTES).
const PALETTES_EN: [(&str, &str); 17] = [
    ("gbc", "Game Boy Color: the game's colours"),
    ("brown", "GBC brown (up)"),
    ("red", "GBC red (up + A)"),
    ("darkbrown", "GBC dark brown (up + B)"),
    ("pastel", "GBC pastel (down)"),
    ("orange", "GBC orange (down + A)"),
    ("yellow", "GBC yellow (down + B)"),
    ("blue", "GBC blue (left)"),
    ("darkblue", "GBC dark blue (left + A)"),
    ("gray", "GBC grey (left + B)"),
    ("lime", "GBC green (right)"),
    ("darkgreen", "GBC dark green (right + A)"),
    ("inverted", "GBC inverted (right + B)"),
    ("green", "original Game Boy (green)"),
    ("pocket", "Game Boy Pocket (grey-green)"),
    ("light", "Game Boy Light (backlit)"),
    ("grey", "greyscale"),
];

/// Speeds of a replay (F9 goes round them); 0 = as fast as the PC goes.
const REPLAY_SPEEDS: [i64; 6] = [1, 2, 3, 5, 10, 0];

/// The two lists of the game menu's "Modèle / Effort" tab, left to right.
const SET_PICKS: [Pick; 2] = [Pick::Model, Pick::Effort];

/// The same rules as Python's str.format for the template: {name} of a known field, {{ and }} for braces.
fn check_template(text: &str) -> Result<(), String> {
    let line_of = |i: usize| text[..i].matches('\n').count() + 1;
    let b = text.as_bytes();
    let mut i = 0;
    while i < b.len() {
        match b[i] {
            b'{' if b.get(i + 1) == Some(&b'{') => i += 2,
            b'{' => {
                let Some(end) = text[i + 1..].find('}') else {
                    return Err(trf!("ligne {} : « {{ » sans « }} »", "line {}: \"{{\" without \"}}\"", line_of(i)));
                };
                let name = &text[i + 1..i + 1 + end];
                if !TEMPLATE_FIELDS.contains(&name) {
                    return Err(trf!(
                        "ligne {} : {{{name}}} inconnu (pour écrire une accolade : {{{{ ou }}}})",
                        "line {}: unknown {{{name}}} (to write a brace: {{{{ or }}}})",
                        line_of(i)
                    ));
                }
                i += end + 2;
            }
            b'}' if b.get(i + 1) == Some(&b'}') => i += 2,
            b'}' => return Err(trf!("ligne {} : « }} » seul (écris }}}})", "line {}: \"}}\" alone (write }}}})", line_of(i))),
            _ => i += 1,
        }
    }
    Ok(())
}

struct Editor {
    text: String,
    status: (String, Color32),
    /// where the text cursor was (characters), for the insert buttons
    cursor: Option<usize>,
    /// the text's visible box (the scroll area), for the drag test (OPEN=editor-drag)
    view: Rect,
    /// Some(game, title): the orders kept for that game (agent\<game>\ordres.md, one per line) instead of the
    /// agents' instructions (a right click on the game's box art in the games menu)
    orders: Option<(String, String)>,
}

struct FontMenu {
    /// the fonts found, each with its name drawn in itself; then the default font's line, drawn the same way
    list: Arc<std::sync::Mutex<Option<(Vec<fonts::Choice>, Option<Arc<fonts::Preview>>)>>>,
    filter: String,
    textures: HashMap<(std::path::PathBuf, u32), TextureHandle>,
}

struct FeedItem {
    seq: u64,
    spans: Vec<Span>,
    image: Option<(TextureHandle, [usize; 2], Arc<Vec<u8>>)>,
    galley: Option<(f32, u64, Arc<Galley>)>,
    /// the line's explanation, for the language it was made in
    expl: Option<(String, Option<String>)>,
    /// an edit of the agent's memory: what changed, and its block laid out (width, font generation)
    diff: Option<Arc<Diff>>,
    diff_galley: Option<(f32, u64, Arc<Galley>)>,
}

/// An edit's unfolded block in the feed: at most that many rows shown, the rest scrolls inside it.
const DIFF_ROWS: f32 = 14.0;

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

struct Menu {
    items: Vec<Value>,
    hl: usize,
    first: bool,
    /// cards per row (arrow up / down move by a row)
    cols: usize,
    /// the highlighted card last brought into view (the list scrolls when the arrows move past the edge)
    shown: Option<usize>,
    /// the "Modèle / Effort" tab instead of the games (Tab or the tab at the top left)
    tab: bool,
    /// on that tab: the list the arrows move in (0 model, 1 effort), the highlighted row of each (None: the
    /// current settings, set on the first frame), and the row last brought into view
    col: usize,
    set_hl: Option<[usize; 2]>,
    set_seen: Option<(usize, usize)>,
    /// the "Relectures" tab (the recorded games) instead of the games, and its highlighted row
    replays: bool,
    rep_hl: usize,
}

impl Menu {
    fn new(items: Vec<Value>, hl: usize, first: bool) -> Self {
        Menu { items, hl, first, cols: 1, shown: None, tab: false, col: 0, set_hl: None, set_seen: None, replays: false, rep_hl: 0 }
    }
}

pub struct App {
    dash: Shared,
    worker: Arc<Worker>,
    frames: Option<Frames>,
    screen: Option<TextureHandle>,
    shown: u32,
    fps_t0: Instant,
    fps_frames0: u32,
    menu: Option<Menu>,
    order: String,
    feed: VecDeque<FeedItem>,
    feed_seq: u64,
    follow: bool,
    icons: HashMap<String, Option<(TextureHandle, [usize; 2])>>,
    /// the drawn map's view moved away from the player, in cells (wheel, drag), and the map it was moved on
    map_pan: egui::Vec2,
    map_pan_for: String,
    /// the minimap's zoom (the wheel; 1 = the usual size; a double click puts it back)
    map_zoom: f32,
    snapshot: Option<Snapshot>,
    font_gen: u64,
    editor: Option<Editor>,
    font_menu: Option<FontMenu>,
    pad: Option<gilrs::Gilrs>,
    pad_held: Vec<&'static str>,
    /// the controller on the games menu / a list: the buttons held last frame, the direction held and when it next
    /// repeats; and, after the menu, the buttons ignored until all are let go (the A that started a game must not
    /// reach it and pause the agent)
    pad_nav: (Vec<&'static str>, Option<(&'static str, Instant)>),
    pad_block: bool,
    /// box art of each ROM (rom\<name>.png/.jpg/.jpeg): file date and picture, looked at again every 2 s
    covers: HashMap<String, (Option<std::time::SystemTime>, Option<(TextureHandle, [usize; 2])>)>,
    covers_t: Option<Instant>,
    /// the game screen alone, as big as the window holds it (Maj+F11, Échap)
    solo: bool,
    /// where the game screen is drawn in its column (the "seul" view grows from there and shrinks back to it)
    screen_at: Option<Rect>,
    /// test (OPEN=size-grand / size-seul / size-normal): that size picked 3 s after the start, the move slowed down
    size_test: Option<(Instant, String)>,
    /// the controller settings (auto-resume timer)
    pad_menu: bool,
    /// the model / effort / speed menu, and its highlighted row
    picker: Option<Pick>,
    picker_hl: usize,
    /// unfolded team cards
    fold: cards::Fold,
    /// the feed's area and its screenshots, last frame (where a right click opens which menu)
    feed_rect: Rect,
    shot_rects: Vec<Rect>,
    /// right click on selected feed text: where, and the text once grabbed (`Grab`)
    copy_menu: Option<(egui::Pos2, Option<String>)>,
    grab: Arc<std::sync::Mutex<Grab>>,
    /// the screenshot shown big over the feed (its feed number)
    lightbox: Option<u64>,
    toast: crate::shots::Toast,
    hwnd: isize,
    /// the feed lines (first, last) a text selection was dragged over: drawn even out of view, so the selection
    /// keeps its two ends while the feed scrolls (egui only follows the labels it is given)
    sel_span: Option<(u64, u64)>,
    /// the last click was in the feed (Ctrl+A is then the feed's, not the order box's)
    feed_focus: bool,
    /// the whole feed selected (Ctrl+A): drawn and copied by the feed itself (egui's label selection cannot be set
    /// across lines from outside); a click anywhere or Échap ends it
    feed_all: bool,
    /// a selection is being dragged in the feed (pressed on a line, button still down): edge auto-scroll
    feed_drag: bool,
    /// where the mouse was last seen (a selection dragged out of the window goes on from there)
    feed_pos: Option<egui::Pos2>,
    /// the feed's rise: what is added at the bottom comes up in a short slide instead of a jump
    feed_slide: FeedSlide,
    /// the memory edits unfolded in the feed (their feed numbers): a click on the line folds / unfolds
    feed_open: std::collections::HashSet<u64>,
    /// the order panel's height for its content (last frame): a bottom panel never shrinks by itself
    order_h: Option<f32>,
    /// the order box (its text), for the right-click test (OPEN=order-menu)
    order_rect: Rect,
    /// what the Partie panel shows: the team, the bag, the Pokédex, the game's options
    party_tab: PartyTab,
    /// the Pokédex tab's own state (its filter, its view)
    dex: crate::dex::DexState,
    /// the Boîte tab's own state (the box shown, its view)
    boxes: crate::boxes::BoxState,
    /// the Réglages tab's own state (the options changed in the panel, not yet sent to the agent)
    opts: crate::options::OptState,
    /// the screen at each game's last save point (states\<game>\resume.webp): file date and picture
    shots: HashMap<String, (Option<std::time::SystemTime>, Option<(TextureHandle, [usize; 2])>)>,
    /// the menu's hover bubble: the picture and caption last shown (kept while it fades out)
    bubble: Option<(String, String)>,
    /// a game was picked in the menu since the launch (else leaving a replay goes back to the first menu)
    picked: bool,
    /// the title the window has now (sent again only when it changes)
    win_title: String,
    /// the mouse held on a DS's touch screen: the stylus, at that pixel of the bottom screen
    stylus: Option<(i64, i64)>,
}

/// The text egui copies from the selected labels, taken back before it reaches the clipboard: a right click
/// only opens the menu, "Copier" copies.
#[derive(Default)]
struct Grab {
    armed: bool,
    text: Option<String>,
}

/// What a screenshot's menu asks for.
enum ShotAct {
    Open(u64),
    Save(u64),
    Copy(u64),
}

/// A screenshot's right-click menu.
fn shot_menu(ui: &mut egui::Ui, seq: u64, big: bool, act: &mut Option<ShotAct>) {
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

/// A button whose words sit in the middle of its box: centred on the capitals' ink rather than on the font's
/// line box (some fonts leave room above or below their letters, which put the words against egui's button top).
fn key_button(ui: &mut egui::Ui, job: LayoutJob, fill: Color32, edge: Color32) -> egui::Response {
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
fn menu_item(ui: &mut egui::Ui, t: &str) -> egui::Response {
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
fn close_cross(ui: &mut egui::Ui, title: Rect, id: &str) -> bool {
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
fn tab_button(ui: &mut egui::Ui, title: Rect, text: &str, tip: &str, right: Option<f32>) -> (bool, Rect) {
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
fn choice_row(ui: &mut egui::Ui, label: &str, note: &str, selected: bool, lit: bool) -> egui::Response {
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
fn menu_item_key(ui: &mut egui::Ui, t: &str, key: &str, on: bool) -> bool {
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
fn ink_margin(ui: &egui::Ui, font: FontId) -> Margin {
    let g = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), font, Color32::WHITE));
    let off = (g.size().y - 2.0 * g.mesh_bounds.center().y).round().clamp(-40.0, 40.0) as i8;
    Margin { left: 4, right: 4, top: off.max(0), bottom: (-off).max(0) }
}

/// One line of text in one font and colour (for `key_button`).
fn line_job(t: &str, font: FontId, c: Color32) -> LayoutJob {
    LayoutJob::simple_singleline(t.to_string(), font, c)
}

/// Test mode (CLAUDE_POKEMON_SNAPSHOT=out.png [CLAUDE_POKEMON_SNAPSHOT_GAME=name, ..._MENU=1]): the window
/// opens off screen, starts the game, takes one picture of itself after a few seconds and closes.
pub struct Snapshot {
    path: std::path::PathBuf,
    t0: Instant,
    asked: bool,
    menu: bool,
    /// frames of the injected mouse test (OPEN=select)
    step: u32,
    /// keys of CLAUDE_POKEMON_SNAPSHOT_KEYS already pressed (one bit each)
    keys_done: u32,
}

/// The window's title; the game played comes after it (`App::window_title`).
pub const TITLE: &str = "Claude-Watcheur";

pub fn snapshot_wanted() -> bool {
    std::env::var_os("CLAUDE_POKEMON_SNAPSHOT").is_some()
}

/// Test mode, CLAUDE_POKEMON_SNAPSHOT_PLAIN=1: a picture with nothing of the games in it (for the repository's
/// screenshots): the game screen is an empty frame, no Pokémon or item icon, no box art.
fn plain() -> bool {
    static PLAIN: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *PLAIN.get_or_init(|| snapshot_wanted() && std::env::var_os("CLAUDE_POKEMON_SNAPSHOT_PLAIN").is_some())
}

impl App {
    pub fn new(cc: &eframe::CreationContext<'_>, dash: Shared, worker: Arc<Worker>) -> App {
        {
            let st = worker.st.lock().unwrap();
            fonts::set_size(st.0["font_size"].as_f64().unwrap_or(14.0) as f32);
            let path = st.str("font");
            let index = st.0["font_index"].as_u64().unwrap_or(0) as u32;
            fonts::install(&cc.egui_ctx, (!path.is_empty()).then(|| (std::path::Path::new(&path), index)));
        }
        fonts::dir(); // the owner's own fonts go there
        let mut v = egui::Visuals::dark();
        v.panel_fill = col::BG;
        v.window_fill = hex(0x111418);
        v.extreme_bg_color = hex(0x111418);
        v.override_text_color = Some(col::LIGHT);
        v.selection.bg_fill = hex(0x3e5f8a);
        v.selection.stroke = Stroke::new(1.0, Color32::WHITE);
        // always dark, whatever Windows' own theme: every colour here is picked for a dark window (a light
        // Windows gave egui's light theme: white panels under colours made for black)
        cc.egui_ctx.set_theme(egui::Theme::Dark);
        cc.egui_ctx.send_viewport_cmd(egui::ViewportCommand::SetTheme(egui::SystemTheme::Dark)); // the title bar too
        cc.egui_ctx.set_visuals(v);
        cc.egui_ctx.style_mut(|s| {
            s.spacing.item_spacing = vec2(6.0, 2.0);
            s.interaction.selectable_labels = true;
        });
        // after egui's own end of pass (it puts the selected text on the clipboard there): a copy we asked for
        // on a right click is kept for the "Copier" menu instead
        let grab = Arc::new(std::sync::Mutex::new(Grab::default()));
        let g = grab.clone();
        cc.egui_ctx.on_end_pass(
            "grab-copy",
            Arc::new(move |ctx| {
                let mut g = g.lock().unwrap();
                if !std::mem::take(&mut g.armed) {
                    return;
                }
                let mut text = None;
                ctx.output_mut(|o| {
                    o.commands.retain(|c| match c {
                        egui::OutputCommand::CopyText(t) => {
                            text = Some(t.clone());
                            false
                        }
                        _ => true,
                    })
                });
                g.text = text;
            }),
        );
        let items = sys::games_menu();
        crate::worker::remember_titles(&items);
        let current = sys::current_game();
        let hl = items.iter().position(|g| g["name"] == current.as_str()).unwrap_or(0);
        if !snapshot_wanted() {
            sys::fetch_covers(); // box art for the menu, found or drawn in the background (runtime\covers.log)
        }
        App {
            dash,
            worker,
            frames: Frames::open(),
            screen: None,
            shown: 0,
            fps_t0: Instant::now(),
            fps_frames0: 0,
            menu: Some(Menu::new(items, hl, true)),
            snapshot: std::env::var_os("CLAUDE_POKEMON_SNAPSHOT").map(|p| Snapshot {
                path: p.into(),
                t0: Instant::now(),
                asked: false,
                menu: std::env::var_os("CLAUDE_POKEMON_SNAPSHOT_MENU").is_some(),
                step: 0,
                keys_done: 0,
            }),
            order: String::new(),
            feed: VecDeque::new(),
            feed_seq: 0,
            follow: false,
            icons: HashMap::new(),
            map_pan: egui::Vec2::ZERO,
            map_pan_for: String::new(),
            map_zoom: std::env::var("CLAUDE_POKEMON_SNAPSHOT_ZOOM").ok().and_then(|z| z.parse().ok()).unwrap_or(1.0),
            font_gen: 0,
            editor: None,
            font_menu: None,
            pad: gilrs::Gilrs::new().ok(),
            pad_held: Vec::new(),
            pad_nav: (Vec::new(), None),
            pad_block: false,
            covers: HashMap::new(),
            covers_t: None,
            solo: snapshot_wanted() && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("solo"),
            screen_at: None,
            size_test: std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN")
                .ok()
                .filter(|o| snapshot_wanted() && o.starts_with("size-"))
                .map(|o| (Instant::now(), o["size-".len()..].to_string())),
            pad_menu: false,
            picker: None,
            picker_hl: 0,
            fold: Default::default(),
            feed_rect: Rect::NOTHING,
            shot_rects: Vec::new(),
            copy_menu: None,
            grab,
            lightbox: None,
            toast: Default::default(),
            hwnd: 0,
            sel_span: None,
            feed_focus: false,
            feed_all: false,
            feed_drag: false,
            feed_pos: None,
            feed_slide: FeedSlide::default(),
            feed_open: Default::default(),
            order_h: None,
            order_rect: Rect::NOTHING,
            party_tab: PartyTab::Team,
            dex: Default::default(),
            boxes: Default::default(),
            opts: Default::default(),
            shots: HashMap::new(),
            bubble: None,
            picked: false,
            win_title: TITLE.to_string(),
            stylus: None,
        }
    }

    fn open_menu(&mut self) {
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
    fn start_replay(&mut self, name: String) {
        self.menu = None;
        self.worker.start_replay(name, !self.picked);
    }

    /// Leaves the replay: back to the game being played, or to the first menu when none was chosen yet.
    fn leave_replay(&mut self) {
        self.worker.stop_replay(None);
        if !self.picked {
            let items = sys::games_menu();
            let current = sys::current_game();
            let hl = items.iter().position(|g| g["name"] == current.as_str()).unwrap_or(0);
            self.menu = Some(Menu::new(items, hl, true));
        }
    }

    /// The window's title: the name alone until a game is picked, then with the game played; with the game whose
    /// recording plays during a replay.
    fn window_title(&self) -> String {
        match self.worker.replay_name() {
            Some(name) => trf!("{TITLE} - relecture de : {}", "{TITLE} - replay of: {}", title_of(&name)),
            None if !self.picked => TITLE.to_string(),
            None => trf!("{TITLE} - actuellement en train de jouer à : {}", "{TITLE} - now playing: {}", title_of(&sys::current_game())),
        }
    }

    fn pick(&mut self, name: String) {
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

    fn keys(&mut self, ctx: &egui::Context) {
        let (pressed, quit) = ctx.input_mut(|i| {
            let keys = [Key::F2, Key::F3, Key::F4, Key::F5, Key::F6, Key::F7, Key::F8, Key::F9, Key::F10, Key::End];
            let p: Vec<Key> = keys.into_iter().filter(|k| i.key_pressed(*k)).collect();
            (p, i.consume_key(egui::Modifiers::CTRL, Key::Q))
        });
        if quit {
            self.act(ctx, Act::Quit);
        }
        if ctx.input(|i| i.key_pressed(Key::F11)) {
            if ctx.input(|i| i.modifiers.shift) {
                self.solo = !self.solo; // the game screen alone
            } else {
                self.act(ctx, Act::Fullscreen); // whatever is open
            }
        }
        if self.solo && ctx.input(|i| i.key_pressed(Key::Escape)) {
            self.solo = false;
        }
        if self.editor.is_some() || self.font_menu.is_some() || self.pad_menu || self.picker.is_some() {
            return; // their own keys (Échap, Ctrl+S) are read where they are drawn
        }
        let (f1, f12) = ctx.input(|i| (i.key_pressed(Key::F1), i.key_pressed(Key::F12)));
        if self.menu.is_none() && f1 {
            self.open_editor();
            return;
        }
        if self.menu.is_none() && f12 {
            self.open_font_menu();
            return;
        }
        // on the menu's "Modèle / Effort" tab: (row count, current row) of each list
        let sets = self.menu.as_ref().filter(|m| m.tab).map(|_| {
            SET_PICKS.map(|p| {
                let rows = self.picker_rows(p);
                let cur = self.picker_current(p);
                (rows.len(), rows.iter().position(|r| r.0 == cur).unwrap_or(0))
            })
        });
        if let Some(menu) = &mut self.menu {
            let n = menu.items.len();
            // nothing typed may land in the order box while the menu is up
            ctx.memory_mut(|m| {
                if let Some(id) = m.focused() {
                    m.surrender_focus(id);
                }
            });
            if ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, Key::Tab)) {
                menu.tab = !menu.tab;
                menu.replays = false;
                menu.set_hl = None;
                return;
            }
            // arrows, ZQSD (AZERTY) or WASD (QWERTY), Enter
            let (up, down, left, right, enter, escape) = ctx.input(|i| {
                let any = |keys: &[Key]| keys.iter().any(|k| i.key_pressed(*k));
                (
                    any(&[Key::ArrowUp, Key::Z, Key::W]),
                    any(&[Key::ArrowDown, Key::S]),
                    any(&[Key::ArrowLeft, Key::Q, Key::A]),
                    any(&[Key::ArrowRight, Key::D]),
                    i.key_pressed(Key::Enter),
                    i.key_pressed(Key::Escape),
                )
            });
            if menu.replays {
                // the recorded games: ↑ ↓, Entrée plays, Échap back to the games
                let recs: Vec<String> = menu.items.iter().filter(|g| g["replay"].is_object()).filter_map(|g| g["name"].as_str().map(String::from)).collect();
                if escape {
                    menu.replays = false;
                    return;
                }
                let n = recs.len();
                if n > 0 {
                    if up {
                        menu.rep_hl = (menu.rep_hl + n - 1) % n;
                    }
                    if down {
                        menu.rep_hl = (menu.rep_hl + 1) % n;
                    }
                    menu.rep_hl = menu.rep_hl.min(n - 1);
                    if enter {
                        let name = recs[menu.rep_hl].clone();
                        self.start_replay(name);
                    }
                }
                return;
            }
            if let Some(sets) = sets {
                // the model and effort lists: ↑ ↓ in one, ← → to the other, Entrée sets, Échap back to the games
                if escape {
                    menu.tab = false;
                    return;
                }
                let hl = menu.set_hl.get_or_insert([sets[0].1, sets[1].1]);
                if left || right {
                    menu.col = 1 - menu.col.min(1);
                }
                let c = menu.col.min(1);
                let n = sets[c].0;
                if n > 0 {
                    if up {
                        hl[c] = (hl[c] + n - 1) % n;
                    }
                    if down {
                        hl[c] = (hl[c] + 1) % n;
                    }
                    hl[c] = hl[c].min(n - 1);
                    if enter {
                        let k = hl[c];
                        self.choose(SET_PICKS[c], k);
                    }
                }
                return;
            }
            // Escape: back to the game being played (at start there is none: a game must be chosen)
            if escape && !menu.first {
                self.menu = None;
                return;
            }
            if n > 0 {
                let row = menu.cols.clamp(1, n);
                if left {
                    menu.hl = (menu.hl + n - 1) % n;
                }
                if right {
                    menu.hl = (menu.hl + 1) % n;
                }
                if up {
                    menu.hl = if menu.hl >= row { menu.hl - row } else { menu.hl };
                }
                if down && menu.hl + row < n {
                    menu.hl += row;
                }
            }
            let playable = |m: &Menu, k: usize| m.items.get(k).is_some_and(|g| g["rom_ok"].as_bool().unwrap_or(false));
            if enter && playable(menu, menu.hl) {
                let name = menu.items[menu.hl]["name"].as_str().unwrap_or("red").to_string();
                self.pick(name);
            }
            return;
        }
        for k in pressed {
            let a = match k {
                Key::F2 => Act::Auto,
                Key::F3 => Act::Stop,
                Key::F4 => Act::Model,
                Key::F5 => Act::Effort,
                Key::F6 => Act::Palette,
                Key::F7 => Act::Sound,
                Key::F8 => Act::Games,
                Key::F9 => Act::Speed,
                Key::F10 => Act::Lang,
                _ => Act::Follow,
            };
            self.act(ctx, a);
        }
    }

    /// One action, from its key or its button.
    fn act(&mut self, ctx: &egui::Context, a: Act) {
        if self.worker.replaying() {
            // a recording plays: F2 pauses it, F3 leaves it, F9 changes its speed
            let rp = self.dash.lock().unwrap().game["replay"].clone();
            match a {
                Act::Auto => return self.worker.replay_ctl(json!({"pause": !rp["paused"].as_bool().unwrap_or(false)})),
                Act::Stop => return self.leave_replay(),
                Act::Speed => {
                    let now = rp["speed"].as_i64().unwrap_or(1);
                    let next = REPLAY_SPEEDS[(REPLAY_SPEEDS.iter().position(|s| *s == now).unwrap_or(0) + 1) % REPLAY_SPEEDS.len()];
                    return self.worker.replay_ctl(json!({"speed": next}));
                }
                _ => {}
            }
        }
        match a {
            Act::Auto => self.worker.command("/auto"),
            Act::Stop => self.worker.stop(),
            Act::Model => self.open_picker(Pick::Model),
            Act::Effort => self.open_picker(Pick::Effort),
            Act::Palette => self.open_picker(Pick::Look),
            Act::Colours => self.open_picker(Pick::Palette),
            Act::Sound => self.worker.toggle_sound(),
            Act::Games => self.open_menu(),
            Act::Speed => self.open_picker(Pick::Speed),
            Act::Lang => self.worker.toggle_lang(),
            Act::Editor => self.open_editor(),
            Act::Fonts => self.open_font_menu(),
            Act::Fullscreen => {
                let on = ctx.input(|i| i.viewport().fullscreen.unwrap_or(false));
                ctx.send_viewport_cmd(egui::ViewportCommand::Fullscreen(!on));
            }
            Act::Explain => {
                let mut st = self.worker.st.lock().unwrap();
                let green = self.dash.lock().unwrap().game["game"].as_str() == Some("green");
                let next = match st.str("explain").as_str() {
                    "fr" => "en",
                    "en" if green => "jp",
                    "en" | "jp" => "off",
                    _ => "fr",
                };
                st.set("explain", json!(next));
            }
            Act::Pad => self.pad_menu = true,
            Act::Follow => self.follow = true,
            Act::Quit => ctx.send_viewport_cmd(egui::ViewportCommand::Close),
        }
    }

    fn set_explain(&mut self, lang: &str) {
        self.worker.st.lock().unwrap().set("explain", json!(lang));
    }

    /// The whole feed as text, one line per entry (Ctrl+A then Ctrl+C; the pictures left out).
    fn feed_text(&self) -> String {
        let lines: Vec<String> = self.feed.iter().filter(|i| i.image.is_none()).map(|i| i.spans.iter().map(|s| s.text.as_str()).collect::<String>().trim_end().to_string()).collect();
        lines.join("\n")
    }

    /// New feed lines from the worker threads (copied once; laid out again only when the width changes).
    fn pull_feed(&mut self, ctx: &egui::Context) {
        let (translate, lang) = {
            let st = self.worker.st.lock().unwrap();
            (st.flag("translate") && crate::translate::available(), st.str("lang"))
        };
        let d = self.dash.lock().unwrap();
        let since = self.feed_seq;
        for (seq, e) in d.lines.iter().filter(|(s, _)| *s > since) {
            let item = match e {
                Entry::Line(spans) => {
                    if translate {
                        // what Claude thinks and writes, in another language than the panel's: translated in the
                        // background as it comes, so the hover bubble has it at once
                        if let Some(body) = said(spans) {
                            crate::translate::lookup(ctx, &body, &lang);
                        }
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
            };
            self.feed_seq = *seq;
            self.feed.push_back(item);
        }
        // the feed's view cuts it to MAX_LINES (it knows the heights cut, to keep a view scrolled up in place);
        // this bound only holds when the feed is not drawn
        while self.feed.len() > 2 * MAX_LINES {
            self.feed.pop_front();
        }
    }

    fn update_screen(&mut self, ctx: &egui::Context) {
        let Some(frames) = self.frames.as_mut() else {
            self.frames = Frames::open();
            return;
        };
        let (pic, count) = frames.read();
        if let Some((mut rgb, w, h)) = pic {
            let look = self.worker.st.lock().unwrap().str("look");
            if look.starts_with("lcd") {
                lcd_colours(&mut rgb, w >= 240);
            }
            let opt = if look == "lisse" { TextureOptions::LINEAR } else { TextureOptions::NEAREST };
            let img = egui::ColorImage::from_rgb([w, h], &rgb);
            match &mut self.screen {
                Some(t) => t.set(img, opt),
                None => self.screen = Some(ctx.load_texture("screen", img, opt)),
            }
            self.shown += 1;
        }
        let dt = self.fps_t0.elapsed().as_secs_f32();
        if dt >= 1.0 {
            let (shown, game) = (self.shown as f32 / dt, count.saturating_sub(self.fps_frames0) as f32 / dt);
            self.dash.lock().unwrap().fps_text = trf!("écran {shown:.0} img/s · jeu {game:.0} fps", "screen {shown:.0} fps · game {game:.0} fps");
            self.shown = 0;
            self.fps_t0 = Instant::now();
            self.fps_frames0 = count;
        }
    }

    fn icon(&mut self, ctx: &egui::Context, path: &str) -> Option<(TextureId, [usize; 2])> {
        if plain() {
            return None;
        }
        let entry = self.icons.entry(path.to_string()).or_insert_with(|| {
            let mut img = image::open(path).ok()?.to_rgba8();
            // a party icon's two animation frames (<dex>.png, <dex>b.png) are cut the same way: the icon must not
            // jump or change size from one to the other
            let other = match path.strip_suffix("b.png") {
                Some(stem) => Some(format!("{stem}.png")),
                None => path.strip_suffix(".png").map(|stem| format!("{stem}b.png")),
            }
            .filter(|_| std::path::Path::new(path).file_stem().is_some_and(|s| s.to_string_lossy().trim_end_matches('b').chars().all(|c| c.is_ascii_digit())))
            .and_then(|o| image::open(o).ok())
            .map(|o| o.to_rgba8())
            .filter(|o| o.dimensions() == img.dimensions());
            // only the drawn part (GBA icons are 32x32 with a wide empty border): bigger on the card
            let (mut x0, mut y0, mut x1, mut y1) = (u32::MAX, u32::MAX, 0, 0);
            for (x, y, p) in img.enumerate_pixels().chain(other.iter().flat_map(|o| o.enumerate_pixels())) {
                if p[3] > 0 {
                    (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x), y1.max(y));
                }
            }
            if x0 <= x1 {
                img = image::imageops::crop_imm(&img, x0, y0, x1 - x0 + 1, y1 - y0 + 1).to_image();
            }
            let size = [img.width() as usize, img.height() as usize];
            let ci = egui::ColorImage::from_rgba_unmultiplied(size, img.as_raw());
            Some((ctx.load_texture(path, ci, TextureOptions::NEAREST), size))
        });
        entry.as_ref().map(|(t, s)| (t.id(), *s))
    }

    fn overlay(&self) -> bool {
        self.menu.is_some() || self.editor.is_some() || self.font_menu.is_some() || self.pad_menu || self.picker.is_some()
    }

    /// The owner's controller: the first button pressed pauses the agent and stops its command; from then on the
    /// buttons go to the game. Only while this window has the focus (a controller used in another game or
    /// program is left alone).
    /// The controller's buttons held now (only while this window has the focus).
    fn pad_buttons(&mut self, ctx: &egui::Context) -> Vec<&'static str> {
        if let (Some(s), Ok(plan)) = (&self.snapshot, std::env::var("CLAUDE_POKEMON_SNAPSHOT_PAD")) {
            // test: "down@4-4.1,a@6-6.3": those buttons held between those seconds (no controller needed)
            let t = s.t0.elapsed().as_secs_f32();
            let mut held: Vec<&'static str> = plan
                .split(',')
                .filter_map(|p| {
                    let (b, span) = p.trim().split_once('@')?;
                    let (from, to) = span.split_once('-')?;
                    let on = (from.parse::<f32>().ok()?..to.parse::<f32>().ok()?).contains(&t);
                    PAD_MAP.iter().map(|(_, n)| *n).find(|n| *n == b).filter(|_| on)
                })
                .collect();
            held.sort_unstable();
            held.dedup();
            return held;
        }
        let Some(g) = self.pad.as_mut() else { return Vec::new() };
        while g.next_event().is_some() {}
        let mut held: Vec<&'static str> = Vec::new();
        if ctx.input(|i| i.focused) {
            for (_, gp) in g.gamepads() {
                for (b, name) in PAD_MAP {
                    if gp.is_pressed(b) && !held.contains(&name) {
                        held.push(name);
                    }
                }
            }
        }
        held.sort_unstable();
        held
    }

    /// The games menu (and the model / effort / speed lists) with the controller: its buttons become the keys those
    /// already read: the D-pad the arrows (held: repeated), A Enter, B Échap, Select Tab (the other tab).
    fn pad_keys(&mut self, ctx: &egui::Context) {
        if self.menu.is_none() && self.picker.is_none() {
            self.pad_nav = (Vec::new(), None);
            return;
        }
        self.pad_block = true;
        let held = self.pad_buttons(ctx);
        let key = |b: &str| match b {
            "up" => Some(Key::ArrowUp),
            "down" => Some(Key::ArrowDown),
            "left" => Some(Key::ArrowLeft),
            "right" => Some(Key::ArrowRight),
            "a" | "start" => Some(Key::Enter),
            "b" => Some(Key::Escape),
            "select" => Some(Key::Tab),
            _ => None,
        };
        let now = Instant::now();
        let mut keys: Vec<Key> = held.iter().filter(|b| !self.pad_nav.0.contains(b)).filter_map(|b| key(b)).collect();
        // a direction kept down: again after 0.4 s, then every 0.12 s (a long list of games)
        let dir = held.iter().copied().find(|b| matches!(*b, "up" | "down" | "left" | "right"));
        self.pad_nav.1 = match (dir, self.pad_nav.1) {
            (Some(d), Some((was, at))) if was == d => {
                if now >= at {
                    keys.extend(key(d));
                    Some((d, now + Duration::from_millis(120)))
                } else {
                    Some((d, at))
                }
            }
            (Some(d), _) => Some((d, now + Duration::from_millis(400))),
            (None, _) => None,
        };
        if !keys.is_empty() {
            ctx.input_mut(|i| {
                for key in keys {
                    i.events.push(egui::Event::Key { key, physical_key: None, pressed: true, repeat: false, modifiers: egui::Modifiers::NONE });
                }
            });
            ctx.request_repaint();
        }
        if held.iter().any(|b| matches!(*b, "up" | "down" | "left" | "right")) {
            ctx.request_repaint_after(Duration::from_millis(30));
        }
        self.pad_nav.0 = held;
    }

    fn poll_pad(&mut self, ctx: &egui::Context) {
        let free = !self.overlay();
        if self.pad.is_none() && self.snapshot.is_none() {
            return;
        }
        let mut held = if free { self.pad_buttons(ctx) } else { Vec::new() };
        // (after the menu: nothing goes to the game until every button is let go)
        if self.pad_block {
            if held.is_empty() {
                self.pad_block = false;
            }
            held.clear();
        }
        if held != self.pad_held {
            if !held.is_empty() {
                self.worker.pad_takeover(&held);
            }
            if !held.is_empty() || self.worker.pad_mode() {
                self.worker.pad(held.clone());
            }
            self.pad_held = held;
        }
    }

    fn open_editor(&mut self) {
        let text = std::fs::read_to_string(sys::root().join("data").join("agent_template.md")).unwrap_or_default();
        self.editor = Some(Editor { text, status: (String::new(), col::DIM), cursor: None, view: Rect::NOTHING, orders: None });
    }

    /// The orders kept for a game (said again to its agent at every step), to correct or remove the ones that no
    /// longer hold: one per line.
    fn open_orders_editor(&mut self, game: &str, title: &str) {
        let text = crate::worker::kept_orders(game).join("\n");
        self.editor = Some(Editor { text, status: (String::new(), col::DIM), cursor: None, view: Rect::NOTHING, orders: Some((game.to_string(), title.to_string())) });
    }

    fn open_font_menu(&mut self) {
        let list = Arc::new(std::sync::Mutex::new(None));
        let l = list.clone();
        std::thread::spawn(move || {
            let default = fonts::default_font().and_then(|p| fonts::preview(&p, 0, tr("Par défaut (Cascadia Mono)", "Default (Cascadia Mono)")));
            *l.lock().unwrap() = Some((fonts::scan(), default));
        });
        self.font_menu = Some(FontMenu { list, filter: String::new(), textures: HashMap::new() });
    }

    fn set_font(&mut self, ctx: &egui::Context, choice: Option<&fonts::Choice>) {
        let used = fonts::install(ctx, choice.map(|c| (c.path.as_path(), c.index)));
        let mut st = self.worker.st.lock().unwrap();
        st.set("font", json!(used));
        st.set("font_index", json!(choice.map(|c| c.index).unwrap_or(0)));
        self.font_gen += 1;
    }

    fn set_font_size(&mut self, s: f32) {
        fonts::set_size(s);
        self.worker.st.lock().unwrap().set("font_size", json!(fonts::size()));
        self.font_gen += 1;
    }
}

/// A selection dragged past the top or bottom of a scroll area's `view` (or into its edge `band`, px inside it)
/// scrolls the area that way, faster the further the pointer is. Called inside the area; returns -1 / 1
/// (scrolling up / down) or 0.
fn edge_scroll(ui: &egui::Ui, view: Rect, p: egui::Pos2, band: f32) -> f32 {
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
fn titled<R>(ui: &mut egui::Ui, title: Vec<(String, Color32)>, edge: Color32, add: impl FnOnce(&mut egui::Ui) -> R) -> R {
    titled_bar(ui, title, edge, |_| {}, add)
}

/// `titled`, with small controls (`bar`, laid out right to left) over the top edge at the right, like the title.
fn titled_bar<R>(
    ui: &mut egui::Ui,
    title: Vec<(String, Color32)>,
    edge: Color32,
    bar: impl FnOnce(&mut egui::Ui),
    add: impl FnOnce(&mut egui::Ui) -> R,
) -> R {
    let frame = egui::Frame::new()
        .stroke(Stroke::new(1.5, edge))
        .corner_radius(8)
        .inner_margin(Margin { left: 10, right: 8, top: 12, bottom: 6 })
        .outer_margin(Margin { left: 2, right: 2, top: 10, bottom: 2 });
    let r = frame.show(ui, add);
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
        bar(&mut child);
        let used = child.min_rect();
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
    title_text(ui, rest, at + vec2(head_w, 0.0), (room - head_w).max(30.0), has_head);
    r.inner
}

/// A box's title (or its part after a fixed first word) on its border line, within `room` points: a longer one (a
/// long place name) is cut with "…" and, under the mouse, scrolls to its end and back.
fn title_text(ui: &egui::Ui, galley: Arc<Galley>, at: egui::Pos2, room: f32, after_head: bool) {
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

fn job(spans: &[Span], size: f32, width: f32, family: FontFamily) -> LayoutJob {
    let mut j = LayoutJob::default();
    let size = if family == FontFamily::Monospace { fonts::px(size) } else { size };
    for s in spans {
        j.append(&s.text, 0.0, TextFormat { font_id: FontId::new(size, family.clone()), color: s.color, italics: s.italic, ..Default::default() });
    }
    j.wrap.max_width = width;
    j
}

fn sp(t: impl Into<String>, c: Color32) -> Span {
    Span { text: t.into(), color: c, italic: false }
}

pub(crate) type IconOf<'a> =&'a mut dyn FnMut(&str) -> Option<(TextureId, [usize; 2])>;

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
fn bag_view(ui: &mut egui::Ui, g: &Value, lang: &str, grid: bool, icon: IconOf) -> Option<bool> {
    let font = mono(SIDE_SIZE);
    let small = mono(SIDE_SIZE - 2.0);
    let bold = FontId::new(SIDE_SIZE, FontFamily::Name("bold".into()));
    let word = |fr: &'static str, en: &'static str, jp: &'static str| match lang {
        "en" => en,
        "jp" => jp,
        _ => fr,
    };
    let Some(pockets) = g["pockets"].as_array().filter(|p| !p.is_empty()) else {
        let t = word(
            "sac illisible pour l'instant (écran titre, ou l'émulateur démarre)",
            "bag not readable yet (title screen, or the emulator is starting)",
            "バッグは まだ よめません（タイトルがめん、または エミュレーターの きどうちゅう）",
        );
        ui.label(RichText::new(t).font(font).color(col::DIM));
        return None;
    };
    let total: usize = pockets.iter().map(|p| p["items"].as_array().map(|a| a.len()).unwrap_or(0)).sum();
    let mut pick = None;
    ui.horizontal(|ui| {
        ui.label(RichText::new(word("Argent", "Money", "おこづかい")).font(font.clone()).color(col::GREY));
        // every digit, in groups of three
        let money = g["money"].as_u64().unwrap_or(0).to_string();
        let money: String = money.chars().enumerate().flat_map(|(i, c)| (i > 0 && (money.len() - i) % 3 == 0).then_some(' ').into_iter().chain([c])).collect();
        ui.label(RichText::new(format!("{money} ₽")).font(font.clone()).color(col::GOLD));
        ui.add_space(12.0);
        ui.label(RichText::new(format!("{total} {}", word("objet(s) différent(s)", "different item(s)", "しゅるい"))).font(font.clone()).color(col::GREY));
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
    let line = hex(0x2a3340);
    // the item under the mouse: (name, quantity when its pocket counts, description, the pocket's colour)
    let mut hover: Option<(String, Option<u64>, Option<String>, Color32)> = None;
    // a machine's name with the move it teaches ("CS07 · CASCADE"), for the bubble
    let full_name = |it: &Value, name: String| {
        let own = match lang {
            "en" => "move_en",
            "jp" => "move_jp",
            _ => "move_fr",
        };
        match [own, "move_fr", "move_en"].iter().find_map(|k| it[*k].as_str()) {
            Some(m) => format!("{name} · {m}"),
            None => name,
        }
    };
    // its description in the panel's language, else in the one the game gives
    let desc_of = |it: &Value| {
        let own = match lang {
            "en" => "desc_en",
            "jp" => "desc_jp",
            _ => "desc_fr",
        };
        [own, "desc_fr", "desc_en"].iter().find_map(|k| it[*k].as_str()).map(str::to_string)
    };
    egui::ScrollArea::vertical().id_salt("bag").auto_shrink([false, false]).show(ui, |ui| {
        let width = ui.available_width() - 12.0;
        for p in pockets {
            let items = p["items"].as_array().cloned().unwrap_or_default();
            let (name, counted, tint) = match p["pocket"].as_str().unwrap_or("") {
                "key" => (word("Objets rares", "Key Items", "たいせつなもの"), false, col::MAG),
                "balls" => (word("Poké Balls", "Poké Balls", "ボール"), true, col::RED),
                "tm" => (word("CT & CS", "TMs & HMs", "わざマシン"), true, col::CYAN),
                "berries" => (word("Baies", "Berries", "きのみ"), true, col::GREEN),
                "medicine" => (word("Médicaments", "Medicine", "かいふく"), true, hex(0xff8fb1)),
                "mail" => (word("Courrier", "Mail", "メール"), true, col::BLUE),
                "battle" => (word("Objets de combat", "Battle Items", "せんとうよう"), true, col::YELLOW),
                _ => (word("Objets", "Items", "どうぐ"), true, col::GOLD),
            };
            // the pocket's name, its count, a rule to the right edge
            ui.add_space(8.0);
            let (hr, _) = ui.allocate_exact_size(vec2(width, fonts::px(SIDE_SIZE) + 8.0), Sense::hover());
            let y = hr.center().y;
            let pt = ui.painter();
            pt.circle_filled(pos2(hr.left() + 5.0, y), 4.0, tint);
            let t = pt.text(pos2(hr.left() + 16.0, y), Align2::LEFT_CENTER, name, bold.clone(), col::GOLD);
            let count = if items.is_empty() { word("vide", "empty", "なし").to_string() } else { items.len().to_string() };
            let c = pt.text(pos2(t.right() + 8.0, y), Align2::LEFT_CENTER, count, small.clone(), col::DIM);
            pt.line_segment([pos2(c.right() + 10.0, y), pos2(hr.right(), y)], Stroke::new(1.0, line));
            ui.add_space(2.0);
            let text_of = |it: &Value| it[lang].as_str().or(it["fr"].as_str()).or(it["name"].as_str()).unwrap_or("?").to_string();
            if !grid {
                let row_h = (fonts::px(SIDE_SIZE) + 14.0).max(30.0);
                for (i, it) in items.iter().enumerate() {
                    let (rect, resp) = ui.allocate_exact_size(vec2(width, row_h), Sense::hover());
                    let pt = ui.painter();
                    if resp.hovered() {
                        pt.rect_filled(rect, 5.0, hex(0x1d2733));
                        hover = Some((full_name(it, text_of(it)), counted.then(|| it["qty"].as_u64().unwrap_or(1)), desc_of(it), tint));
                    } else if i % 2 == 1 {
                        pt.rect_filled(rect, 5.0, Color32::from_white_alpha(5));
                    }
                    let side = row_h - 4.0;
                    let slot = Rect::from_min_size(pos2(rect.left() + 6.0, rect.top() + 2.0), vec2(side, side));
                    item_icon(ui, slot, it, tint, icon);
                    pt.text(pos2(slot.right() + 10.0, rect.center().y), Align2::LEFT_CENTER, text_of(it), font.clone(), col::LIGHT);
                    if counted {
                        let qty = format!("× {}", it["qty"].as_u64().unwrap_or(1));
                        pt.text(pos2(rect.right() - 8.0, rect.center().y), Align2::RIGHT_CENTER, qty, font.clone(), col::CYAN);
                    }
                }
                continue;
            }
            // tiles: as many columns as fit, all the same width
            let gap = 6.0;
            let cols = (((width + gap) / (104.0 + gap)).floor() as usize).max(1);
            let tile_w = ((width - gap * (cols - 1) as f32) / cols as f32).floor();
            let text_h = (fonts::px(SIDE_SIZE - 2.0) + 3.0) * 2.0;
            let icon_h = 44.0;
            let tile = vec2(tile_w, 8.0 + icon_h + 4.0 + text_h + 6.0);
            for row in items.chunks(cols) {
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = gap;
                    for it in row {
                        let (rect, resp) = ui.allocate_exact_size(tile, Sense::hover());
                        let pt = ui.painter();
                        let fill = if resp.hovered() { hex(0x1d2733) } else { hex(0x131820) };
                        pt.rect(rect, 8.0, fill, Stroke::new(1.0, if resp.hovered() { tint.gamma_multiply(0.7) } else { line }), StrokeKind::Inside);
                        let slot = Rect::from_min_size(pos2(rect.left(), rect.top() + 8.0), vec2(tile_w, icon_h));
                        item_icon(ui, slot, it, tint, icon);
                        let text = text_of(it);
                        let mut job = LayoutJob::simple(text.clone(), small.clone(), col::LIGHT, tile_w - 8.0);
                        job.wrap.max_rows = 2;
                        job.wrap.overflow_character = Some('…');
                        job.halign = Align::Center;
                        let galley = ui.fonts(|f| f.layout_job(job));
                        let top = slot.bottom() + 4.0 + (text_h - galley.size().y).max(0.0) / 2.0;
                        pt.galley(pos2(rect.center().x, top), galley, col::LIGHT);
                        let qty = it["qty"].as_u64().unwrap_or(1);
                        if counted {
                            let badge = pt.layout_no_wrap(format!("×{qty}"), small.clone(), col::CYAN);
                            let r = Rect::from_min_size(pos2(rect.right() - badge.size().x - 12.0, rect.top() + 5.0), badge.size() + vec2(8.0, 2.0));
                            pt.rect_filled(r, 6.0, hex(0x0c1117));
                            pt.galley(r.min + vec2(4.0, 1.0), badge, col::CYAN);
                        }
                        if resp.hovered() {
                            hover = Some((full_name(it, text), counted.then_some(qty), desc_of(it), tint));
                        }
                    }
                });
                ui.add_space(gap);
            }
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

/// The colours of a console's own screen (the libretro gba-color / gbc-color matrices): softer and darker than
/// the raw values the game sends.
fn lcd_colours(rgb: &mut [u8], gba: bool) {
    use std::sync::OnceLock;
    static LUTS: OnceLock<[(Vec<f32>, Vec<u8>); 2]> = OnceLock::new();
    let luts = LUTS.get_or_init(|| {
        [2.4f32, 2.2].map(|gamma| {
            let lin: Vec<f32> = (0..256).map(|v| (v as f32 / 255.0).powf(gamma)).collect();
            let out: Vec<u8> = (0..1024).map(|v| ((v as f32 / 1023.0).powf(1.0 / 2.2) * 255.0 + 0.5) as u8).collect();
            (lin, out)
        })
    });
    let ((lin, out), m, lum) = if gba {
        (&luts[0], [[0.82, 0.24, -0.06], [0.125, 0.665, 0.21], [0.195, 0.075, 0.73f32]], 0.94f32)
    } else {
        (&luts[1], [[0.80, 0.275, -0.075], [0.135, 0.64, 0.225], [0.195, 0.155, 0.65f32]], 0.93f32)
    };
    for px in rgb.chunks_exact_mut(3) {
        let (r, g, b) = (lin[px[0] as usize], lin[px[1] as usize], lin[px[2] as usize]);
        for (c, row) in m.iter().enumerate() {
            let v = ((row[0] * r + row[1] * g + row[2] * b) * lum).clamp(0.0, 1.0);
            px[c] = out[(v * 1023.0) as usize];
        }
    }
}

/// What Claude says in a feed line (its thinking "~" or its text "»"), for the translation; None for the rest
/// (commands, the game's answers, the program's own lines).
fn said(spans: &[Span]) -> Option<String> {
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

/// A thin gauge, green → yellow → red.
fn gauge(ui: &mut egui::Ui, pct: f64, width: f32) {
    let h = fonts::px(SIDE_SIZE);
    let (rect, _) = ui.allocate_exact_size(vec2(width, h), Sense::hover());
    let r = Rect::from_min_size(rect.min + vec2(0.0, 3.0), vec2(width, h - 5.0));
    ui.painter().rect_filled(r, 2.0, hex(0x2c323c));
    let c = if pct < 60.0 { col::GREEN } else if pct < 85.0 { col::YELLOW } else { col::RED };
    let f = Rect::from_min_size(r.min, vec2(r.width() * (pct.clamp(0.0, 100.0) / 100.0) as f32, r.height()));
    ui.painter().rect_filled(f, 2.0, c);
}

/// A day and hour from their parts (year, month, day as digits, "21:38"): 16/11/2026 21:38, 16 Nov 2026 21:38.
fn date_text(y: &str, m: &str, d: &str, hm: &str) -> String {
    if !en() {
        return format!("{d}/{m}/{y} {hm}");
    }
    const MONTHS: [&str; 12] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    let month = m.parse::<usize>().ok().and_then(|k| MONTHS.get(k.wrapping_sub(1))).copied().unwrap_or(m);
    format!("{} {month} {y} {hm}", d.trim_start_matches('0'))
}

fn fmt_reset(when: &Option<chrono::DateTime<chrono::Local>>) -> String {
    let Some(w) = when else { return String::new() };
    let days = if en() { ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] } else { ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"] };
    use chrono::Datelike;
    let same = w.date_naive() == chrono::Local::now().date_naive();
    format!("↺ {}{}", if same { String::new() } else { format!("{} ", days[w.weekday().num_days_from_monday() as usize]) }, w.format("%H:%M"))
}

impl eframe::App for App {
    /// A right click on selected feed text: kept away from the labels (they would drop the selection) and turned
    /// into a copy that `Grab` takes back, for the "Copier" menu.
    fn raw_input_hook(&mut self, ctx: &egui::Context, raw: &mut egui::RawInput) {
        if let Some(s) = self.snapshot.as_mut() {
            // test: CLAUDE_POKEMON_SNAPSHOT_KEYS="F9@6,F2@9.5" presses those keys at those seconds (the real key path)
            if let Ok(at) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_HOVER") {
                // test: the mouse resting at "x,y" from the 5th second (hover bubbles)
                let xy: Vec<f32> = at.split(',').filter_map(|v| v.trim().parse().ok()).collect();
                if xy.len() == 2 && s.t0.elapsed().as_secs_f32() > 5.0 {
                    raw.events.push(egui::Event::PointerMoved(pos2(xy[0], xy[1])));
                }
            }
            if let Ok(at) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_CLICK") {
                // test: "x,y@seconds": the mouse pressed there at that time, held 0.4 s
                let (xy, t0) = at.split_once('@').unwrap_or((at.as_str(), "7"));
                let xy: Vec<f32> = xy.split(',').filter_map(|v| v.trim().parse().ok()).collect();
                let (t, t0) = (s.t0.elapsed().as_secs_f32(), t0.trim().parse::<f32>().unwrap_or(7.0));
                if xy.len() == 2 && t >= t0 - 0.5 {
                    let pos = pos2(xy[0], xy[1]);
                    raw.events.push(egui::Event::PointerMoved(pos));
                    let button = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
                    if t >= t0 && s.keys_done >> 29 & 1 == 0 {
                        s.keys_done |= 1 << 29;
                        raw.events.push(button(true));
                    }
                    if t >= t0 + 0.4 && s.keys_done >> 30 & 1 == 0 {
                        s.keys_done |= 1 << 30;
                        raw.events.push(button(false));
                    }
                }
            }
            if let Ok(keys) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_KEYS") {
                let t = s.t0.elapsed().as_secs_f32();
                for (i, item) in keys.split(',').enumerate().take(29) {
                    let Some((name, at)) = item.split_once('@') else { continue };
                    if s.keys_done & (1 << i) == 0 && at.trim().parse::<f32>().is_ok_and(|a| t >= a) {
                        s.keys_done |= 1 << i;
                        // ("Ctrl+A@8": with Ctrl held)
                        let (ctrl, name) = match name.trim().strip_prefix("Ctrl+") {
                            Some(rest) => (true, rest),
                            None => (false, name.trim()),
                        };
                        let modifiers = if ctrl { egui::Modifiers::COMMAND } else { Default::default() };
                        if let Some(key) = Key::from_name(name) {
                            raw.events.push(egui::Event::Key { key, physical_key: None, pressed: true, repeat: false, modifiers });
                        }
                    }
                }
            }
        }
        if let Some(s) = self.snapshot.as_mut().filter(|s| s.t0.elapsed().as_secs_f32() > 5.5) {
            // test: "feed-drag" = a long feed scrolled up with the wheel, then a selection pressed on one of its
            // lines and dragged below the window (where a real mouse stops: no more events); "feed-drag-gone":
            // the system then says the pointer left the window
            let open = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
            let (t, r) = (s.t0.elapsed().as_secs_f32(), self.feed_rect);
            if open.starts_with("feed-drag") && r.is_positive() {
                let on = pos2(r.left() + 120.0, r.top() + r.height() * 0.3);
                let mut once = |bit: u32, at: f32| {
                    let go = t >= at && s.keys_done >> bit & 1 == 0;
                    if go {
                        s.keys_done |= 1 << bit;
                    }
                    go
                };
                if once(20, 5.5) {
                    raw.events.push(egui::Event::PointerMoved(on));
                    raw.events.push(egui::Event::MouseWheel { unit: egui::MouseWheelUnit::Point, delta: vec2(0.0, 1500.0), modifiers: Default::default() });
                }
                if once(21, 7.0) {
                    raw.events.push(egui::Event::PointerMoved(on));
                    raw.events.push(egui::Event::PointerButton { pos: on, button: egui::PointerButton::Primary, pressed: true, modifiers: Default::default() });
                }
                if once(22, 7.3) {
                    raw.events.push(egui::Event::PointerMoved(pos2(on.x + 200.0, ctx.screen_rect().bottom() + 30.0)));
                }
                if open == "feed-drag-gone" && once(23, 7.5) {
                    raw.events.push(egui::Event::PointerGone);
                }
            }
        }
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
        if let Some(s) = self.snapshot.as_mut().filter(|s| s.t0.elapsed().as_secs_f32() > 7.0) {
            let open = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
            if open == "order-drag" && self.order_rect.is_positive() {
                // test: a press on the order box's first line, then the button held under the box: it must scroll
                // down and the selection follow
                let (p0, p1) = (self.order_rect.left_top() + vec2(5.0, 8.0), pos2(self.order_rect.left() + 60.0, ctx.screen_rect().bottom() - 4.0));
                let button = |pos, pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
                match s.step {
                    0 => raw.events.push(egui::Event::PointerMoved(p0)),
                    1 => raw.events.push(button(p0, true)),
                    2 => raw.events.push(egui::Event::PointerMoved(p1)),
                    _ => {}
                }
                s.step += 1;
            }
            if open == "order-menu" && self.order_rect.is_positive() {
                // test: a drag selects the first letters of the order box, then a right click opens its edit menu with
                // the selection kept (Couper / Copier usable)
                let r = self.order_rect;
                let (p0, p1, p2) = (r.left_center() + vec2(5.0, 0.0), r.left_center() + vec2(75.0, 0.0), r.left_center() + vec2(40.0, 0.0));
                let button = |pos, b, pressed| egui::Event::PointerButton { pos, button: b, pressed, modifiers: Default::default() };
                use egui::PointerButton::{Primary, Secondary};
                match s.step {
                    0 => raw.events.push(egui::Event::PointerMoved(p0)),
                    1 => raw.events.push(button(p0, Primary, true)),
                    2 => raw.events.push(egui::Event::PointerMoved(p1)),
                    3 => raw.events.push(button(p1, Primary, false)),
                    5 => raw.events.push(egui::Event::PointerMoved(p2)),
                    6 => raw.events.push(button(p2, Secondary, true)),
                    7 => raw.events.push(button(p2, Secondary, false)),
                    _ => {}
                }
                s.step += 1;
            }
            if open == "select-drag" {
                // test: 80 lines, a press in the middle of the feed, then the button held above it: the feed must
                // scroll up and the selection take in the lines above
                let r = self.feed_rect;
                let (p1, p2) = (pos2(r.left() + 200.0, r.center().y), pos2(r.left() + 200.0, r.top() - 40.0));
                let button = |pos, pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
                match s.step {
                    0 => {
                        let mut d = self.dash.lock().unwrap();
                        for k in 0..80 {
                            d.add("←", &format!("ligne de test {k}"), "result");
                        }
                    }
                    6 => raw.events.push(egui::Event::PointerMoved(p1)),
                    7 => raw.events.push(button(p1, true)),
                    8 => raw.events.push(egui::Event::PointerMoved(p2)),
                    _ => {}
                }
                s.step += 1;
            }
            if let (true, Some(ed)) = (open == "editor-drag", self.editor.as_ref()) {
                // test: press on the first line, then hold the button under the box: the text must scroll down
                // and the selection follow
                let v = ed.view;
                if v.is_positive() {
                    let (p1, p2) = (v.min + vec2(40.0, 10.0), pos2(v.center().x, v.bottom() + 60.0));
                    let button = |pos, pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
                    match s.step {
                        0 => raw.events.push(egui::Event::PointerMoved(p1)),
                        1 => raw.events.push(button(p1, true)),
                        2 => raw.events.push(egui::Event::PointerMoved(p2)),
                        _ => {}
                    }
                    s.step += 1;
                }
            }
            if open == "select" || open == "select-scroll" {
                // test: drag over the first feed lines, then a right click on the selection (select-scroll: 60 new
                // lines first, which push the selected ones out of view; the copy must still be those lines)
                let (p1, p2) = (self.feed_rect.min + vec2(30.0, 8.0), self.feed_rect.min + vec2(420.0, 46.0));
                let button = |pos, b, pressed| egui::Event::PointerButton { pos, button: b, pressed, modifiers: Default::default() };
                use egui::PointerButton::{Primary, Secondary};
                match s.step {
                    0 => raw.events.push(egui::Event::PointerMoved(p1)),
                    1 => raw.events.push(button(p1, Primary, true)),
                    2 => raw.events.push(egui::Event::PointerMoved((p1 + p2.to_vec2()) / 2.0)),
                    3 => raw.events.push(egui::Event::PointerMoved(p2)),
                    4 => raw.events.push(button(p2, Primary, false)),
                    6 if open == "select-scroll" => {
                        let mut d = self.dash.lock().unwrap();
                        for k in 0..60 {
                            d.add("←", &format!("ligne ajoutée {k} pendant la sélection"), "result");
                        }
                    }
                    8 => raw.events.push(button(p2, Secondary, true)),
                    9 => raw.events.push(button(p2, Secondary, false)),
                    14 => raw.events.push(egui::Event::PointerMoved(p2 + vec2(40.0, 14.0))), // over the menu
                    _ => {}
                }
                s.step += 1;
            }
        }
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
        let title = self.window_title();
        if title != self.win_title {
            ctx.send_viewport_cmd(egui::ViewportCommand::Title(title.clone()));
            self.win_title = title;
        }

        // --- header ------------------------------------------------------------------------------
        egui::TopBottomPanel::top("head").show_separator_line(false).show(ctx, |ui| {
            // not selectable: a feed selection dragged up past the feed would take the header in
            ui.style_mut().interaction.selectable_labels = false;
            ui.horizontal(|ui| {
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
            });
        });

        // --- bottom: key help, then the order box ------------------------------------------------
        let mut clicked: Option<Act> = None;
        egui::TopBottomPanel::bottom("help").show_separator_line(false).show(ctx, |ui| {
            ui.add_space(2.0);
            ui.horizontal_wrapped(|ui| {
                ui.spacing_mut().item_spacing = vec2(4.0, 4.0);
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
                let mut items: Vec<(Act, &str, String, Color32, &str)> = vec![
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
            });
        });
        if let Some(a) = clicked {
            self.act(ctx, a);
        }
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
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let busy = run.is_some();
                    let b = |t: &str, c: Color32| line_job(t, mono(14.0), c);
                    let later = key_button(ui, b(tr("Après l'étape", "After the step"), col::LIGHT), hex(0x161b22), hex(0x2c323c))
                        .on_hover_text(tr("attend la fin de l'étape en cours", "waits for the running step to end"));
                    body_h = later.rect.height();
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
                            .show(ui, |ui| {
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
                        })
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
                    let caret_id = egui::Id::new("order-caret");
                    if r.has_focus() || test_cursor || away {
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
                });
            });
            order_h = Some(body_h + order_frame.total_margin().sum().y + egui::Frame::side_top_panel(&ctx.style()).inner_margin.sum().y);
        });
        if order_h.zip(self.order_h).is_none_or(|(a, b)| (a - b).abs() > 0.5) {
            self.order_h = order_h;
            ctx.request_repaint();
        }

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
        let mid_w_of = |big: bool| if big { (total.width() * 0.42).clamp(300.0, 1700.0) } else { (total.width() * 0.24).clamp(300.0, 760.0) };
        let mid_w = egui::lerp(mid_w_of(false)..=mid_w_of(true), grow);

        // --- right: the team ---------------------------------------------------------------------
        // the three columns close together: a few points between their boxes (each box has its own 2-point margin)
        let side_frame = |left: i8, right: i8| {
            egui::Frame::side_top_panel(&ctx.style()).inner_margin(Margin { left, right, top: 2, bottom: 2 })
        };
        egui::SidePanel::right("team")
            .exact_width(team_w)
            .resizable(false)
            .show_separator_line(false)
            .frame(side_frame(2, 6))
            .show(ctx, |ui| {
            let jp_game = game["game"].as_str() == Some("green");
            let mut set_lang: Option<&str> = None;
            let tab = self.party_tab;
            let mut set_tab: Option<PartyTab> = None;
            let still = st_json["icons_still"].as_bool().unwrap_or(false);
            let mut set_still: Option<bool> = None;
            let bar = |ui: &mut egui::Ui| {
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
                    set_lang = Some(items[i].3);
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
                    set_tab = Some(order[i]);
                }
                if tab == PartyTab::Team && ui.available_width() > 150.0 {
                    ui.add_space(14.0);
                    let tip = tr(
                        "les icônes de l'équipe bougent comme dans le menu Pokémon du jeu (plus lentement quand les PV baissent), ou restent fixes",
                        "the team's icons move as in the game's Pokémon menu (slower as HP drops), or stay still",
                    );
                    if let Some(i) = toggles(ui, &[(tr("fixes", "still"), still, tip), (tr("animées", "animated"), !still, tip)], col::CLAUDE) {
                        set_still = Some(i == 0);
                    }
                }
            };
            titled_bar(ui, vec![(tr("Partie", "Game").into(), col::CLAUDE)], hex(0xa33a3a), bar, |ui| {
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
                    crate::boxes::view(ui, &game, &lang, &mut boxes, &mut icon);
                    self.boxes = boxes;
                    return;
                }
                if tab == PartyTab::Options {
                    let mut opts = std::mem::take(&mut self.opts);
                    let mut icon = |path: &str| self.icon(&ctx2, path);
                    // "Envoyer l'ordre": the options changed in the panel, as an order the agent does right now
                    let order = crate::options::view(ui, &game, &lang, &mut opts, &mut icon);
                    self.opts = opts;
                    if let Some(order) = order {
                        if self.snapshot.is_some() {
                            // test: never a real step (it costs); the order is left for the test to read
                            let _ = std::fs::write("runtime/snapshot-order.txt", &order);
                        } else {
                            self.worker.order_once(&order);
                        }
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
            });
            if let Some(on) = set_still {
                self.worker.st.lock().unwrap().set("icons_still", json!(on));
            }
            if let Some(code) = set_lang {
                self.worker.set_lang(code);
            }
            if let Some(t) = set_tab {
                self.party_tab = t;
            }
        });

        // --- middle: screen, agent / usage, minimap ----------------------------------------------
        let mut stylus: Option<(i64, i64)> = None;
        let mut screen_at: Option<Rect> = None;
        egui::SidePanel::right("mid")
            .exact_width(mid_w)
            .resizable(false)
            .show_separator_line(false)
            .frame(side_frame(2, 2))
            .show(ctx, |ui| {
            let mut set_size: Option<&str> = None;
            let bar = |ui: &mut egui::Ui| {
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
            };
            titled_bar(ui, vec![(tr("Écran", "Screen").into(), hex(0x9bbc0f))], hex(0x5a7a0a), bar, |ui| {
                let avail = ui.available_width();
                let ppp = ctx.pixels_per_point();
                let (w, h) = self.screen.as_ref().map(|t| (t.size()[0] as f32, t.size()[1] as f32)).unwrap_or((240.0, 160.0));
                // whole multiples of the console's pixels: sharp (while the column slides from one size to the
                // other, the scale goes smoothly from one whole multiple to the other)
                let margin = mid_w - avail;
                let k_of = |big: bool| {
                    let hmax = total.height() * if big { 0.62 } else { 0.42 };
                    (((mid_w_of(big) - margin) * ppp / w).min(hmax * ppp / h)).floor().max(1.0)
                };
                let k = if grow <= 0.0 || grow >= 1.0 { k_of(big) } else { egui::lerp(k_of(false)..=k_of(true), grow) };
                let size = vec2(w * k / ppp, h * k / ppp);
                let (rect, _) = ui.allocate_exact_size(vec2(avail, size.y), Sense::hover());
                let r = Rect::from_center_size(rect.center(), size);
                screen_at = Some(r);
                ui.painter().rect_filled(r, 0.0, Color32::BLACK);
                if plain() {
                    ui.painter().rect_filled(r, 0.0, hex(0x161b22));
                    ui.painter().text(r.center(), Align2::CENTER_CENTER, tr("écran du jeu", "game screen"), FontId::new(15.0, FontFamily::Proportional), col::DIM);
                } else if let Some(t) = &self.screen {
                    ui.painter().image(t.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
                }
                // a DS: the bottom screen takes the mouse as its stylus (button held = stylus down, wherever it goes)
                if game["stylus"].as_bool().unwrap_or(false) && h > w && !replaying {
                    let bottom = Rect::from_min_max(pos2(r.left(), r.center().y), r.max);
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
                            stylus = Some((x, y));
                        }
                    }
                }
                // display filters drawn over the picture: the LCD's grid, a television's lines
                let look = st_json["look"].as_str().unwrap_or("net");
                let cell = k / ppp; // one console pixel, in points
                if look.ends_with("grille") && k >= 3.0 {
                    let line = Stroke::new((cell * 0.16).max(1.0 / ppp), Color32::from_black_alpha(105));
                    for i in 1..w as usize {
                        let x = r.left() + i as f32 * cell;
                        ui.painter().line_segment([pos2(x, r.top()), pos2(x, r.bottom())], line);
                    }
                    for i in 1..h as usize {
                        let y = r.top() + i as f32 * cell;
                        ui.painter().line_segment([pos2(r.left(), y), pos2(r.right(), y)], line);
                    }
                } else if look == "lignes" && k >= 2.0 {
                    let dark = (cell / 3.0).max(1.0 / ppp);
                    for i in 0..h as usize {
                        let y = r.top() + (i + 1) as f32 * cell - dark;
                        ui.painter().rect_filled(Rect::from_min_size(pos2(r.left(), y), vec2(r.width(), dark)), 0.0, Color32::from_black_alpha(115));
                    }
                }
            });
            // the box's own language (its FR / EN switch; the window's until one is picked)
            let usage_lang = st_json["usage_lang"].as_str().map(str::to_string).unwrap_or_else(|| (if crate::model::en() { "en" } else { "fr" }).to_string());
            let mut set_usage_lang: Option<&str> = None;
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
            let usage_box = |ui: &mut egui::Ui| {
                let bar = |ui: &mut egui::Ui| {
                    let tip = crate::model::with_lang(&usage_lang, || {
                        tr(
                            "la langue de ce cadre : ses libellés, et l'étape et le résumé traduits quand le traducteur est installé",
                            "this box's language: its labels, and the step and the summary translated when the translator is installed",
                        )
                    });
                    if let Some(i) = toggles(ui, &[("EN", usage_lang == "en", tip), ("FR", usage_lang == "fr", tip)], col::CYAN) {
                        set_usage_lang = Some(["en", "fr"][i]);
                    }
                };
                titled_bar(ui, title, edge, bar, |ui| {
                    ui.set_height(usage_h.max(60.0));
                    // (both ways: in the wide column's half box a long line scrolls instead of widening the box
                    // over the map's)
                    egui::ScrollArea::both().id_salt("usage").auto_shrink([false, false]).show(ui, |ui| {
                        crate::model::with_lang(&usage_lang, || self.usage_panel(ui, &run, &last, &note, &st_json, &model, &effort, auto));
                    });
                });
            };
            ui.scope_builder(egui::UiBuilder::new().max_rect(usage_rect), |ui| usage_box(ui));
            if let Some(l) = set_usage_lang {
                self.worker.st.lock().unwrap().set("usage_lang", json!(l));
            }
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
                } else if fm["rows"].is_array() {
                    let (rect, resp) = ui.allocate_exact_size(body, Sense::click_and_drag());
                    let (px, py) = (game["x"].as_i64().unwrap_or(0), game["y"].as_i64().unwrap_or(0));
                    // the wheel zooms in / out around the mouse; a drag (left button held) moves the view over the
                    // rest of the map; a double click puts both back (the player in the middle, the usual size)
                    let ppp = ui.ctx().pixels_per_point();
                    if let (true, Some(m)) = (resp.hovered(), resp.hover_pos()) {
                        let wheel = ui.input(|i| i.smooth_scroll_delta.y);
                        if wheel != 0.0 {
                            minimap::zoom_at(rect, ppp, fm, px, py, m, 1.0015f32.powf(wheel), &mut zoom, &mut pan);
                        }
                    }
                    let cell = minimap::tile(rect, ppp, zoom);
                    if resp.dragged_by(egui::PointerButton::Primary) {
                        pan -= resp.drag_delta() / cell;
                        ui.ctx().set_cursor_icon(egui::CursorIcon::Grabbing);
                    } else if resp.hovered() {
                        ui.ctx().set_cursor_icon(egui::CursorIcon::Grab);
                    }
                    if resp.double_clicked() {
                        pan = egui::Vec2::ZERO;
                        zoom = 1.0;
                    }
                    let hover = minimap::draw(&ui.painter_at(rect), rect, fm, px, py, resp.hover_pos(), &mut pan, zoom, head, &obj_icons);
                    let moved = pan.round() != egui::Vec2::ZERO || zoom != 1.0;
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
                } else {
                    ui.allocate_exact_size(body, Sense::hover());
                    (tr("pas de carte pour ce jeu (Gen 2) ou pendant un changement de carte", "no map for this game (Gen 2) or while the map changes").to_string(), col::DIM)
                };
                ui.horizontal(|ui| {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let views = [
                            (tr("texte", "text"), raw, tr("la carte telle que Claude la reçoit (./g map)", "the map as Claude gets it (./g map)")),
                            (tr("carte", "map"), !raw, tr("la carte dessinée", "the drawn map")),
                        ];
                        if toggles(ui, &views, col::GOLD).is_some() {
                            flip_raw = true;
                        }
                        ui.add_space(6.0);
                        ui.add(egui::Label::new(RichText::new(text).font(mono(13.0)).color(c)).truncate());
                    });
                });
            });
            ui.scope_builder(egui::UiBuilder::new().max_rect(map_rect), map_box);
            self.map_pan = pan;
            self.map_zoom = zoom;
            if flip_raw {
                self.worker.st.lock().unwrap().set("map_raw", json!(!raw));
            }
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
        let alone = ctx.animate_bool_with_time_and_easing(egui::Id::new("screen-alone"), self.solo, size_secs, egui::emath::easing::cubic_in_out);
        if alone > 0.0 {
            egui::Area::new(egui::Id::new("solo-screen")).order(egui::Order::Foreground).fixed_pos(total.min).show(ctx, |ui| {
                let (r, _) = ui.allocate_exact_size(total.size(), if self.solo { Sense::click() } else { Sense::hover() });
                let p = ui.painter();
                p.rect_filled(r, 0.0, Color32::BLACK.gamma_multiply(alone));
                let ppp = ctx.pixels_per_point();
                let (w, h) = self.screen.as_ref().map(|t| (t.size()[0] as f32, t.size()[1] as f32)).unwrap_or((240.0, 160.0));
                let k = ((r.width() * ppp / w).min((r.height() - 22.0) * ppp / h)).floor().max(1.0);
                let full = Rect::from_center_size(r.center() - vec2(0.0, 9.0), vec2(w * k / ppp, h * k / ppp));
                let from = self.screen_at.unwrap_or(full);
                let img = if alone >= 1.0 { full } else { Rect::from_min_max(from.min.lerp(full.min, alone), from.max.lerp(full.max, alone)) };
                if plain() {
                    p.rect_filled(img, 0.0, hex(0x161b22));
                    p.text(img.center(), Align2::CENTER_CENTER, tr("écran du jeu", "game screen"), FontId::new(15.0, FontFamily::Proportional), col::DIM);
                } else if let Some(t) = &self.screen {
                    p.image(t.id(), img, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
                }
                let back = tr("Échap ou Maj+F11 : revenir à la fenêtre complète", "Esc or Shift+F11: back to the whole window");
                p.text(pos2(r.center().x, r.bottom() - 4.0), Align2::CENTER_BOTTOM, back, mono(12.0), col::DIM.gamma_multiply(alone));
            });
        }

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
            let bar = |ui: &mut egui::Ui| {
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
            };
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

/// Small toggles in a right-to-left layout (first item rightmost), each box sized from its own text so they
/// never overlap whatever the font; the selected one is filled with `on_fill`. Returns the clicked, unselected item.
fn toggles(ui: &mut egui::Ui, items: &[(&str, bool, &str)], on_fill: Color32) -> Option<usize> {
    let mut picked = None;
    ui.spacing_mut().item_spacing.x = 2.0;
    // the box from the capitals' ink, the words centred on their own ink (the font's line box leaves more room
    // above the letters than below: centring that box put the words high)
    let caps = ui.fonts(|f| f.layout_no_wrap("HXE0".into(), mono(12.0), Color32::WHITE)).mesh_bounds;
    let h = (caps.height() + 10.0).round();
    for (i, (label, on, tip)) in items.iter().enumerate() {
        let colour = if *on { Color32::BLACK } else { col::GREY };
        let galley = ui.painter().layout_no_wrap(label.to_string(), mono(12.0), colour);
        let size = vec2(galley.size().x + 12.0, h);
        let (rect, resp) = ui.allocate_exact_size(size, Sense::click());
        if *on {
            ui.painter().rect_filled(rect, 3.0, on_fill);
        } else if resp.hovered() {
            ui.painter().rect_filled(rect, 3.0, hex(0x2a2f38));
        }
        let ink = if galley.mesh_bounds.is_positive() { galley.mesh_bounds } else { caps };
        let at = pos2(rect.center().x - galley.size().x / 2.0, (rect.center().y - ink.center().y).round());
        ui.painter().galley(at, galley, colour);
        if resp.on_hover_text(*tip).clicked() && !*on {
            picked = Some(i);
        }
    }
    ui.spacing_mut().item_spacing.x = 8.0;
    picked
}

impl App {
    fn snapshot_step(&mut self, ctx: &egui::Context) {
        let Some(s) = &mut self.snapshot else { return };
        if s.menu && s.step == 0 && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("settings") {
            // the start menu on its "Modèle / Effort" tab
            if let Some(m) = &mut self.menu {
                m.tab = true;
            }
        }
        if s.menu && s.step == 0 && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("replays") {
            if let Some(m) = &mut self.menu {
                m.replays = true;
            }
        }
        match std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() {
            Ok(v) if v.starts_with("bag") => self.party_tab = PartyTab::Bag,
            // (OPEN=dex..., OPEN=options...: the tab, and what follows for the tab's own tests)
            Ok(v) if v.starts_with("dex") => self.party_tab = PartyTab::Dex,
            Ok(v) if v.starts_with("boxes") => self.party_tab = PartyTab::Boxes,
            Ok(v) if v.starts_with("options") => self.party_tab = PartyTab::Options,
            _ => {}
        }
        if let (Ok(game), true, true) = (std::env::var("CLAUDE_POKEMON_SNAPSHOT_REPLAY"), self.menu.as_ref().is_some_and(|m| m.first), s.keys_done >> 31 == 0) {
            // test: a recording played from the start menu (once: leaving it shows that menu again)
            s.keys_done |= 1 << 31;
            self.start_replay(game);
            return;
        }
        if !s.menu && self.menu.as_ref().is_some_and(|m| m.first) {
            let game = std::env::var("CLAUDE_POKEMON_SNAPSHOT_GAME").unwrap_or_else(|_| sys::current_game());
            self.pick(game);
            let mut d = self.dash.lock().unwrap();
            d.add("♦", "./g state && ./g map", "cyan");
            d.add("←", "Route 102 (0:17) x=40 y=11 facing left | $800 badges=0 dex=1 battle=0", "result");
            d.stream("Je vais chercher un Tarsal dans les hautes herbes de la Route 102, au carré 36-39.", "text");
            d.close_partial();
            d.stream("Le chemin le plus court passe au nord des arbres", "think");
            drop(d);
            if let Ok(order) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_SEND") {
                self.worker.command(&order); // test: an order typed in the box (its step really runs)
            }
            if let Some((secs, cmd)) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_SEND_LATER").ok().as_deref().and_then(|v| v.split_once('|')) {
                // test: "seconds|command", typed in the box that long after (a model picked during a step)
                let (w, secs, cmd) = (self.worker.clone(), secs.parse::<f32>().unwrap_or(10.0), cmd.to_string());
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_secs_f32(secs));
                    w.command(&cmd);
                });
            }
            match std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() {
                Ok("fonts") => self.open_font_menu(),
                Ok("games") => self.open_menu(), // the game menu over a game (with its close cross)
                Ok("editor") | Ok("editor-drag") => self.open_editor(),
                Ok("pad") => self.pad_menu = true,
                Ok("model") => self.open_picker(Pick::Model),
                Ok("effort") => self.open_picker(Pick::Effort),
                Ok("speed") => self.open_picker(Pick::Speed),
                Ok("look") => self.open_picker(Pick::Look),
                Ok("palette") => self.open_picker(Pick::Palette),
                Ok("feed-drag") | Ok("feed-drag-gone") | Ok("feed-slide") => {
                    let mut d = self.dash.lock().unwrap();
                    for i in 1..=150 {
                        d.add("←", &format!("ligne {i} du fil, pour une sélection qui dépasse le bas de la fenêtre"), "result");
                    }
                }
                Ok("edit") | Ok("edit-open") => self.test_edits(),
                // the kept orders' editor of the game being shown (a right click on its box art in the menu)
                Ok("orders") => {
                    let game = sys::current_game();
                    self.open_orders_editor(&game, &game);
                }
                Ok("shot") => {
                    // a GBA-sized test picture in the feed
                    let (w, h) = (240usize, 160usize);
                    let rgba: Vec<u8> = (0..w * h).flat_map(|i| {
                        let (x, y) = (i % w, i / w);
                        let c = if (x / 16 + y / 16) % 2 == 0 { 200u8 } else { 60 };
                        [c, (x * 255 / w) as u8, (y * 255 / h) as u8, 255]
                    }).collect();
                    self.dash.lock().unwrap().add_image(rgba, w, h);
                }
                _ => {}
            }
            return;
        }
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("card") && self.fold.open.is_empty() {
            // the first team card unfolded, once the game is known
            let uid = self.dash.lock().unwrap().game["party"][0]["uid"].as_str().map(str::to_string);
            if let Some(uid) = uid {
                self.fold.open.insert(uid);
            }
        }
        let rec_due = self.snapshot.as_ref().is_some_and(|s| s.keys_done >> 27 & 1 == 0);
        if rec_due && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("edit-rec") && self.dash.lock().unwrap().game.get("map").is_some() {
            // test: the same edits once the emulator answers (their notes reach the game's recording; a note sent
            // before the engine is up is lost)
            if let Some(s) = self.snapshot.as_mut() {
                s.keys_done |= 1 << 27;
            }
            self.test_edits();
        }
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("edit-open") {
            // every memory edit of the feed unfolded
            let all: Vec<u64> = self.feed.iter().filter(|i| i.diff.is_some()).map(|i| i.seq).collect();
            self.feed_open.extend(all);
        }
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("shot") && self.lightbox.is_none() {
            self.lightbox = self.feed.iter().rev().find(|i| i.image.is_some()).map(|i| i.seq);
        }
        if let Some((_, Some(t))) = &self.copy_menu {
            let _ = std::fs::write(sys::runtime().join("copy-test.txt"), t);
        }
        let s = self.snapshot.as_mut().unwrap();
        // CLAUDE_POKEMON_SNAPSHOT_AT=seconds: an earlier picture (0.5 = the start, before the emulator answers)
        let at = std::env::var("CLAUDE_POKEMON_SNAPSHOT_AT").ok().and_then(|v| v.parse::<f32>().ok()).unwrap_or(12.0);
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("feed-slide") && s.keys_done >> 28 & 1 == 0 && s.t0.elapsed().as_secs_f32() > at - 2.0 {
            // test: three lines added to a full feed shortly before the picture (with ..._SLIDE=0.5: the picture
            // shows them half risen)
            s.keys_done |= 1 << 28;
            let mut d = self.dash.lock().unwrap();
            for k in 1..=3 {
                d.add("←", &format!("ligne ajoutée {k}, qui monte"), "result");
            }
        }
        if !s.asked && s.t0.elapsed().as_secs_f32() > at {
            s.asked = true;
            ctx.send_viewport_cmd(egui::ViewportCommand::Screenshot(Default::default()));
        }
        let shot = ctx.input(|i| {
            i.raw.events.iter().find_map(|e| match e {
                egui::Event::Screenshot { image, .. } => Some(image.clone()),
                _ => None,
            })
        });
        if let Some(img) = shot {
            let [w, h] = img.size;
            let rgba: Vec<u8> = img.pixels.iter().flat_map(|c| c.to_array()).collect();
            if let Some(buf) = image::RgbaImage::from_raw(w as u32, h as u32, rgba) {
                let _ = buf.save(&s.path);
            }
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }
        if s.t0.elapsed().as_secs() > 40 {
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }
    }

    /// Test (CLAUDE_POKEMON_SNAPSHOT_OPEN=edit, or edit-open: unfolded): memory edits in the feed, through the real
    /// paths: two Edit tool uses as Claude Code streams them (a small one, a long one that scrolls in its block),
    /// then the first one's recording note played back as a replay does, then an older note without its lines.
    fn test_edits(&mut self) {
        let old = "## Équipe\n- Poussifeu N.12 (Flammèche, Griffe, Rugissement)\n- Zigzaton N.5\n- Nirondelle N.7\n\n## Prochain objectif\n- Aller à Clémenti-Ville\n- Battre Norman (Normal)";
        let new = "## Équipe\n- Galifeu N.16 (Flammèche, Double Pied, Griffe, Rugissement)\n- Zigzaton N.5\n- Nirondelle N.7\n\n## Prochain objectif\n- Aller à Clémenti-Ville par la Route 104\n- Battre Norman (Normal) : monter Galifeu au N.20 avant\n- Acheter 5 Potions";
        let edit = |input: Value| json!({"message": {"content": [{"type": "tool_use", "name": "Edit", "input": input}]}});
        let path = sys::root().join("agent").join(sys::current_game()).join("memoire.md");
        self.worker.on_tool_uses(&edit(json!({"file_path": path.to_string_lossy(), "old_string": old, "new_string": new})), "opus", "medium");
        // a long one: a whole journal section rewritten in the middle of 40 kept lines
        let kept: Vec<String> = (1..=40).map(|k| format!("- jour {k} : rien de neuf sur la route")).collect();
        let mut long_new = kept.clone();
        long_new[10] = "- jour 11 : capturé un Tarsal au N.4 (Route 102), surnommé Kiki".into();
        long_new.splice(20..22, (1..=24).map(|k| format!("- note ajoutée {k} : les dresseurs de la Route 104 sont battus, la boutique vend des Super Balls")));
        self.worker.on_tool_uses(&edit(json!({"file_path": "./memoire.md", "old_string": kept.join("\n"), "new_string": long_new.join("\n")})), "opus", "medium");
        // as a replay gives it back: the first edit's note (what the recording keeps), then an older note
        let first = self.dash.lock().unwrap().lines.iter().find_map(|(_, e)| matches!(e, Entry::Edit(..)).then(|| crate::model::note_of(e)));
        let ms = chrono::Local::now().timestamp_millis();
        let old_note = json!({"k": "l", "s": [["» ", 0x61afef, 0], ["Met à jour memoire.md", 0x61afef, 0]]});
        let notes: Vec<Value> = first.into_iter().chain([old_note]).enumerate().map(|(k, n)| json!([k + 1, ms, n])).collect();
        self.worker.replay_notes(&json!({"replay": {"notes": notes}}));
    }

    fn feed_view(&mut self, ui: &mut egui::Ui, partial: Option<Vec<Span>>, explain: &str) {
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
                let j = job(&item.spans, FEED_SIZE, width, FontFamily::Monospace);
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
        let partial_galley = partial.map(|p| pad_rows(ui.fonts(|f| f.layout_job(job(&p, FEED_SIZE, width, FontFamily::Monospace))), pad));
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
        let mut shot_rects = Vec::new();
        let mut act: Option<ShotAct> = None;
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
        let mut sel_span = self.sel_span;
        let mut feed_drag = self.feed_drag && down;
        // memory edits clicked this frame (folded / unfolded after the drawing)
        let mut flips: Vec<u64> = Vec::new();
        let feed_all = self.feed_all;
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
            // the text lines in view, first and last (a drag past an edge reaches them)
            let mut seen: Option<(u64, u64)> = None;
            for (item, h) in self.feed.iter_mut().zip(&heights) {
                let selected = item.image.is_none() && span.as_ref().is_some_and(|s| s.contains(&item.seq));
                if (y + h >= view.min.y && y <= view.max.y) || selected {
                    let rect = Rect::from_min_size(pos2(ui.min_rect().left(), top + y), vec2(width, *h));
                    if let Some((tex, [w, ih], _)) = &item.image {
                        let size = vec2(*w as f32 * (*h / *ih as f32), *h);
                        let shot = Rect::from_min_size(rect.min, size);
                        ui.painter().image(tex.id(), shot, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
                        // click: shown big over the feed; right click: its menu
                        let resp = ui.interact(shot, egui::Id::new(("shot", item.seq)), Sense::click()).on_hover_cursor(egui::CursorIcon::ZoomIn);
                        if resp.hovered() {
                            ui.painter().rect_stroke(shot, 0.0, Stroke::new(2.0, col::GOLD), StrokeKind::Inside);
                        }
                        if resp.clicked() {
                            act = Some(ShotAct::Open(item.seq));
                        }
                        let seq = item.seq;
                        resp.context_menu(|ui| shot_menu(ui, seq, false, &mut act));
                        shot_rects.push(shot.intersect(ui.clip_rect()));
                    } else if let Some((_, _, g)) = &item.galley {
                        if item.spans.get(1).is_some_and(|s| s.text.starts_with('★')) {
                            // a milestone (League beaten, goals done, replay): a gold band behind the line
                            ui.painter().rect_filled(rect, 3.0, Color32::from_rgba_unmultiplied(255, 203, 5, 34));
                            ui.painter().rect_filled(Rect::from_min_size(rect.min, vec2(3.0, rect.height())), 0.0, col::GOLD);
                        }
                        if feed_all {
                            // (Ctrl+A: every line highlighted as a selection)
                            ui.painter().rect_filled(Rect::from_min_size(rect.min, g.size()), 0.0, ui.visuals().selection.bg_fill);
                        }
                        let mut resp = feed_line(ui, rect.min, egui::Id::new(("feed-line", item.seq)), g.clone());
                        if item.diff.is_some() {
                            // a memory edit: a click on the line unfolds what changed under it (a mark after the
                            // text says which way it is); a drag still selects the text
                            resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand);
                            let unfolded = self.feed_open.contains(&item.seq);
                            if let Some(row) = g.rows.last() {
                                let c = pos2(rect.left() + row.rect.right() + 12.0, rect.top() + row.rect.center().y);
                                // the mark itself is clickable too (a square around it, the row's height)
                                let hit = Rect::from_center_size(c, vec2(22.0, row.rect.height().max(18.0)));
                                let arrow = ui
                                    .interact(hit, egui::Id::new(("diff-arrow", item.seq)), Sense::click())
                                    .on_hover_cursor(egui::CursorIcon::PointingHand);
                                if arrow.clicked() {
                                    flips.push(item.seq);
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
                                flips.push(item.seq);
                            }
                            if let (true, Some((_, _, dg))) = (unfolded, &item.diff_galley) {
                                // the block: its own scroll area past DIFF_ROWS rows (the wheel scrolls it first)
                                let view_h = dg.size().y.min(DIFF_ROWS * diff_row);
                                let outer = Rect::from_min_size(pos2(rect.left() + indent, rect.top() + g.size().y + 2.0), vec2(width - indent, view_h + 8.0));
                                ui.painter().rect(outer, 4.0, hex(0x10151c), Stroke::new(1.0, hex(0x2a3340)), StrokeKind::Inside);
                                let inner = Rect::from_min_max(outer.min + vec2(8.0, 4.0), outer.max - vec2(4.0, 4.0));
                                let mut child = ui.new_child(egui::UiBuilder::new().max_rect(inner).layout(Layout::top_down(Align::Min)));
                                egui::ScrollArea::vertical().id_salt(("diff", item.seq)).max_height(view_h).auto_shrink([false, true]).show(&mut child, |ui| {
                                    ui.add(egui::Label::new(dg.clone()).selectable(true));
                                });
                            }
                        }
                        if rect.intersects(ui.clip_rect()) {
                            seen = Some(seen.map_or((item.seq, item.seq), |(a, _)| (a, item.seq)));
                        }
                        // the lines the selection is dragged over (pressed on one, then the mouse on another)
                        let over = pointer.is_some_and(|p| rect.contains(p) && ui.clip_rect().contains(p));
                        if over && pressed {
                            sel_span = Some((item.seq, item.seq));
                            feed_drag = true;
                        } else if over && down {
                            if let Some((a, _)) = sel_span {
                                sel_span = Some((a, item.seq));
                            }
                        }
                        // the bubble while the mouse is over the line: its translation (what Claude wrote in another
                        // language than the panel's), then its explanation (worked out once per language)
                        if resp.hovered() && item.spans.len() > 2 {
                            let translated = (translate).then(|| said(&item.spans)).flatten().and_then(|body| crate::translate::lookup(ui.ctx(), &body, &lang));
                            if explain != "off" && item.expl.as_ref().is_none_or(|(l, _)| l != explain) {
                                let mark = item.spans[1].text.trim().to_string();
                                let body: String = item.spans[2..].iter().map(|s| s.text.as_str()).collect();
                                item.expl = Some((explain.to_string(), crate::explain::explain(&mark, &body, explain)));
                            }
                            let explained = item.expl.as_ref().filter(|_| explain != "off").and_then(|(_, e)| e.as_deref());
                            if translated.is_some() || explained.is_some() {
                                resp.on_hover_ui(|ui| {
                                    ui.set_max_width(620.0);
                                    let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
                                    match &translated {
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
                                });
                            }
                        }
                    }
                }
                y += h + gap_of(item);
            }
            if let Some(g) = partial_galley {
                feed_line(ui, pos2(ui.min_rect().left(), top + y), egui::Id::new("feed-partial"), g);
            }
            // a selection dragged past the top or bottom: the feed scrolls, and the selection takes in the lines
            // that come into view (the labels' own selection follows the pointer, which is past them all)
            if let (true, Some(p), Some((a, _))) = (feed_drag, pointer, sel_span) {
                let dir = edge_scroll(ui, ui.clip_rect(), p, 16.0);
                if let Some((first, last)) = seen.filter(|_| dir != 0.0) {
                    sel_span = Some((a, if dir < 0.0 { first } else { last }));
                }
            }
            let _ = self.feed.back().map(|i| i.seq);
            (slide, end, view_top, stuck)
        });
        (self.feed_slide.left, self.feed_slide.end, self.feed_slide.top, self.feed_slide.stuck) = shown.inner;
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

    fn shot_act(&mut self, ctx: &egui::Context, a: ShotAct) {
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
    fn copy_menu_view(&mut self, ctx: &egui::Context) {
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
    fn lightbox_view(&mut self, ctx: &egui::Context) {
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
    fn toast_view(&mut self, ctx: &egui::Context) {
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

    #[allow(clippy::too_many_arguments)]
    fn usage_panel(&self, ui: &mut egui::Ui, run: &Option<crate::model::Run>, last: &Option<crate::model::Last>, note: &str, st: &Value, model: &str, effort: &str, auto: bool) {
        let mut rows: Vec<(String, Vec<Span>)> = Vec::new();
        // the step's order and the last summary in the box's language: the local translator (as the feed's), the
        // text as written while it works or when it is not installed
        let ctx = ui.ctx().clone();
        let into = if crate::model::en() { "en" } else { "fr" };
        let tl = |text: String| -> String {
            if !crate::translate::available() {
                return text;
            }
            match crate::translate::lookup(&ctx, &text, into) {
                Some(crate::translate::Lookup::Ready(t)) => t,
                _ => text,
            }
        };
        let figures = self.worker.usage.figures.lock().unwrap().clone();
        let mut gauges: Vec<(String, f64, String)> = Vec::new();
        for (label, w) in [("session", &figures.session), (tr("semaine", "week"), &figures.week)] {
            if let Some(w) = w {
                gauges.push((label.into(), w.pct, fmt_reset(&w.resets)));
            }
        }
        // (the model of the running step, else the one set for the next)
        let playing = run.as_ref().map(|r| r.model.as_str()).unwrap_or(model);
        // (and of the model just picked, while the step still runs on the other one)
        let mut scoped: Vec<String> = Vec::new();
        for m in [playing, model] {
            if let Some((name, w)) = self.worker.usage.scoped_for(m) {
                if !scoped.contains(&name) {
                    gauges.push((trf!("sem. {name}", "wk {name}"), w.pct, fmt_reset(&w.resets)));
                    scoped.push(name);
                }
            }
        }
        if let Some(c) = &figures.credits {
            let mut v = if let Some(limit) = c.limit {
                let left = money((limit - c.used).max(0.0), &c.currency);
                vec![sp(trf!("reste {left}", "{left} left"), col::GOLD)]
            } else {
                let used = money(c.used, &c.currency);
                vec![sp(trf!("{used} utilisés ce mois", "{used} used this month"), col::GOLD)]
            };
            if figures.overage {
                let mut t = tr(" (plan épuisé : payé en crédits", " (plan used up: paid with credits").to_string();
                if let Some(r) = run {
                    let (cost, _) = usage::step_cost(r, st["price_k"][&r.model].as_f64());
                    let cost = dollars(cost);
                    t += &trf!(", étape ~{cost}", ", step ~{cost}");
                }
                v.push(sp(t + ")", col::RED));
            }
            rows.push((tr("crédits", "credits").into(), v));
        }
        if figures.session.is_none() && figures.week.is_some() {
            // only the agent's own limit events came (the week): the usage page is not read, say why
            let why = if figures.error.is_empty() { tr("pas encore lue", "not read yet").to_string() } else { trf!("illisible ({})", "unreadable ({})", figures.error) };
            rows.push(("session".into(), vec![sp(why, col::DIM)]));
        }
        if figures.session.is_none() && figures.week.is_none() {
            // nothing read yet: "chargement…" while the first reads go (a refusal for a moment is usual at start:
            // HTTP 429), the reason only once it lasts
            let text = if figures.error == "HTTP 401" {
                tr(
                    "illisibles (connexion Claude à renouveler : se fait au prochain lancement de l'agent)",
                    "unreadable (the Claude login needs renewing: done when the agent next starts)",
                )
                .to_string()
            } else if figures.error.is_empty() {
                tr("chargement…", "loading…").to_string()
            } else if figures.tries <= 4 {
                trf!("chargement… ({}, nouvel essai)", "loading… ({}, trying again)", figures.error)
            } else {
                trf!("indisponibles pour l'instant ({}) · nouvel essai dans quelques minutes", "unavailable for now ({}) · tried again in a few minutes", figures.error)
            };
            rows.push((tr("limites", "limits").into(), vec![sp(text, col::DIM)]));
        }
        rows.push((String::new(), vec![]));
        if let Some(r) = run {
            let mut v = vec![sp(&r.model, col::MAG), sp(" · effort ", col::LIGHT), sp(&r.effort, col::MAG)];
            if r.model != model || r.effort != effort {
                // a new setting was picked: the step is about to go on with it
                v.extend([sp(" → ", col::LIGHT), sp(model, col::GOLD), sp(" · ", col::LIGHT), sp(effort, col::GOLD), sp(tr(" (reprise…)", " (resuming…)"), col::DIM)]);
            }
            rows.push((tr("modèle", "model").into(), v));
            rows.push((tr("étape", "step").into(), vec![sp(tl(r.order.clone()).chars().take(200).collect::<String>(), col::YELLOW)]));
            rows.push(("conversation".into(), vec![sp(fmt_n(r.ctx), col::BLUE), sp(" tokens", col::LIGHT)]));
            rows.push((
                tr("nouveau", "new").into(),
                vec![sp(fmt_n(r.input + r.cache_w), col::BLUE), sp(tr(" lus · ", " read · "), col::LIGHT), sp(fmt_n(r.out), col::GREEN), sp(tr(" écrits", " written"), col::LIGHT)],
            ));
            let cached = fmt_n(r.cache_r);
            rows.push((tr("relu (cache)", "cache reads").into(), vec![sp(trf!("{cached} (~10 % du prix)", "{cached} (~10% of the price)"), col::DIM)]));
            rows.push((tr("appels / outils", "calls / tools").into(), vec![sp(format!("{} / {}", r.turns, r.tools), col::CYAN)]));
            let secs = r.t0.map(|t| t.elapsed().as_secs_f64()).unwrap_or(0.0);
            rows.push((tr("écoulé", "elapsed").into(), vec![sp(fmt_t(secs), col::YELLOW)]));
        } else {
            rows.push((tr("état", "state").into(), vec![sp(tr("inactif", "idle"), col::DIM)]));
        }
        if let Some(l) = last {
            rows.push((String::new(), vec![]));
            let (took, tools) = (fmt_t(l.seconds), l.tools);
            rows.push((tr("étape préc.", "last step").into(), vec![
                if l.ok { sp("ok", col::GREEN) } else { sp(tr("échec", "failed"), col::RED) },
                sp(trf!(" en {took} · ", " in {took} · "), col::LIGHT),
                sp(dollars(l.cost), col::GOLD),
                sp(trf!(" · {tools} commandes", " · {tools} commands"), col::LIGHT),
            ]));
            let new = fmt_n(l.new);
            rows.push(("tokens".into(), vec![
                sp("conv. ", col::LIGHT), sp(fmt_n(l.ctx_max), col::BLUE), sp(trf!(" max · {new} lus · ", " max · {new} read · "), col::LIGHT),
                sp(fmt_n(l.out), col::GREEN), sp(tr(" écrits", " written"), col::LIGHT),
            ]));
            rows.push((tr("résumé", "summary").into(), vec![sp(tl(l.result.clone()).chars().take(300).collect::<String>(), hex(0xd7dae0))]));
        }
        rows.push((String::new(), vec![]));
        let today = &st["spend"][chrono::Local::now().format("%Y-%m-%d").to_string()];
        let steps = |v: &Value| {
            let n = v["steps"].as_u64().unwrap_or(0);
            trf!("{n} étape(s) · ", "{n} step(s) · ")
        };
        rows.push((tr("aujourd'hui", "today").into(), vec![sp(steps(today), col::LIGHT), sp(dollars(today["cost"].as_f64().unwrap_or(0.0)), col::GOLD)]));
        // this game's ("totals" per game) and every game's ("total")
        let (tot, game_tot) = (&st["total"], &st["totals"][sys::current_game()]);
        let secs = |v: &Value| fmt_t(v["seconds"].as_f64().unwrap_or(0.0));
        rows.push((tr("total partie", "game total").into(), vec![sp(steps(game_tot), col::LIGHT), sp(dollars(game_tot["cost"].as_f64().unwrap_or(0.0)), col::GOLD)]));
        rows.push((tr("total général", "all games").into(), vec![sp(steps(tot), col::LIGHT), sp(dollars(tot["cost"].as_f64().unwrap_or(0.0)), col::GOLD)]));
        let (game_t, all_t) = (secs(game_tot), secs(tot));
        rows.push((tr("temps agent", "agent time").into(), vec![
            sp(game_t, col::LIGHT), sp(trf!(" · {all_t} en tout", " · {all_t} in all"), col::DIM),
        ]));
        rows.push((tr("réglages", "settings").into(), vec![
            sp(model, col::MAG), sp(" · ", col::LIGHT), sp(effort, col::MAG), sp(" · auto ", col::LIGHT),
            if auto { sp("ON", col::GREEN) } else { sp("off", col::DIM) },
        ]));
        if !note.is_empty() {
            rows.push(("note".into(), vec![sp(note, col::YELLOW)]));
        }

        // the grey column is as wide as its longest word, no more: the gauges and values get the room
        let label_font = mono(SIDE_SIZE - 1.0);
        let label_w = gauges
            .iter()
            .map(|g| g.0.as_str())
            .chain(rows.iter().map(|r| r.0.as_str()))
            .map(|t| ui.fonts(|f| f.layout_no_wrap(t.to_string(), label_font.clone(), col::GREY)).size().x)
            .fold(0.0_f32, f32::max)
            .ceil()
            + 2.0;
        let value_w = (ui.available_width() - label_w - 8.0).max(60.0);
        let label = |ui: &mut egui::Ui, t: &str| {
            let (r, _) = ui.allocate_exact_size(vec2(label_w, fonts::px(SIDE_SIZE) + 2.0), Sense::hover());
            ui.painter().text(pos2(r.right(), r.center().y), Align2::RIGHT_CENTER, t, mono(SIDE_SIZE - 1.0), col::GREY);
        };
        // the bars give way when the box is narrow (the percentages and the reset hours stay whole: no sideways
        // scrolling); 135 points at most, 36 at least
        let text_w = |t: &str, f: egui::FontId| ui.fonts(|fo| fo.layout_no_wrap(t.to_string(), f, col::LIGHT)).size().x;
        let tail_w = gauges
            .iter()
            .map(|(_, pct, reset)| text_w(&trf!("{pct:.0} %", "{pct:.0}%"), mono(SIDE_SIZE)) + text_w(reset, mono(SIDE_SIZE - 1.0)))
            .fold(0.0_f32, f32::max);
        let bar_w = (ui.available_width() - label_w - tail_w - 3.0 * ui.spacing().item_spacing.x - 4.0).clamp(36.0, 135.0).floor();
        for (name, pct, reset) in gauges {
            ui.horizontal(|ui| {
                label(ui, &name);
                gauge(ui, pct, bar_w);
                ui.label(RichText::new(trf!("{pct:.0} %", "{pct:.0}%")).font(mono(SIDE_SIZE)).color(col::LIGHT).strong());
                ui.label(RichText::new(reset).font(mono(SIDE_SIZE - 1.0)).color(col::DIM));
            });
        }
        for (name, spans) in rows {
            if spans.is_empty() {
                ui.add_space(6.0);
                continue;
            }
            ui.horizontal_top(|ui| {
                label(ui, &name);
                let g = ui.fonts(|f| f.layout_job(job(&spans, SIDE_SIZE - 1.0, value_w, FontFamily::Monospace)));
                ui.add(egui::Label::new(g).selectable(true));
            });
        }
    }

    /// The box art of the menu's ROMs: (re)loaded when a file appears or changes (the background job adds them).
    fn refresh_covers(&mut self, ctx: &egui::Context, roms: &[String]) {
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

    fn menu_view(&mut self, ctx: &egui::Context) {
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
        let mut choice: Option<(Pick, usize)> = None;
        let mut flip = false;
        let (mut flip_rep, mut rep_pick): (bool, Option<String>) = (false, None);
        // the card under the mouse (its save picture is shown in a bubble)
        let mut hovered: Option<(usize, egui::Pos2)> = None;
        let bubble_test = self.snapshot.is_some() && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("bubble");
        egui::Area::new(egui::Id::new("menu-shade")).order(egui::Order::Foreground).fixed_pos(screen.min).show(ctx, |ui| {
            let (r, _) = ui.allocate_exact_size(screen.size(), Sense::click());
            ui.painter().rect_filled(r, 0.0, Color32::from_black_alpha(215));
        });
        let mut picked = None;
        let mut orders_of: Option<(String, String)> = None;
        let mut close = false;
        let covers = &self.covers;
        let menu = self.menu.as_mut().unwrap();
        let n = menu.items.len().max(1);
        let (card_w, card_h, gap) = (236.0_f32, 392.0_f32, 14.0_f32);
        let cols = (((screen.width() * 0.94 - 40.0 + gap) / (card_w + gap)).floor() as usize).clamp(1, n);
        menu.cols = cols;
        let width = cols as f32 * (card_w + gap) - gap;
        egui::Area::new(egui::Id::new("menu")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x0f1216)).stroke(Stroke::new(2.0, hex(0xc9a227))).corner_radius(12).inner_margin(Margin::same(20)).show(ui, |ui| {
                ui.set_width(width);
                let title = ui.vertical_centered(|ui| {
                    ui.label(RichText::new("Claude-Watcheur").font(FontId::new(24.0, FontFamily::Name("bold".into()))).color(col::CLAUDE));
                }).response.rect;
                // a red cross at the top right: back to the game being played (none at start: no cross)
                if !menu.first {
                    close = close_cross(ui, title, "menu-close");
                }
                // a tab at the top left: the model and effort lists, then back to the games
                let (label, tip) = if menu.tab {
                    (tr("Choisir un jeu", "Pick a game"), tr("revenir aux jeux (Tab)", "back to the games (Tab)"))
                } else {
                    (tr("Modèle / Effort", "Model / Effort"), tr("choisir le modèle et l'effort de Claude (Tab)", "pick Claude's model and effort (Tab)"))
                };
                let (hit, tab) = tab_button(ui, title, label, tip, None);
                flip = hit;
                if !menu.tab && width >= 900.0 {
                    ui.painter().text(pos2(tab.right() + 12.0, tab.center().y), Align2::LEFT_CENTER, &now, mono(13.0), col::DIM);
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
                flip_rep = hit;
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
                if let Some(sets) = &sets {
                    // the same height as the cards (the box does not jump), at least enough for the model list
                    // (less the help line under the lists)
                    let body_h = max_h.min(need.max(640.0)) - 30.0;
                    let gutter = 28.0;
                    let cw = (width - gutter) / 2.0;
                    let hl = *menu.set_hl.get_or_insert([0, 1].map(|c| sets[c].1.iter().position(|r| r.0 == sets[c].2).unwrap_or(0)));
                    let mut hover = None;
                    ui.horizontal_top(|ui| {
                        ui.spacing_mut().item_spacing.x = gutter;
                        for (c, (p, rows, cur, (head, help))) in sets.iter().enumerate() {
                            ui.allocate_ui_with_layout(vec2(cw, body_h), egui::Layout::top_down(egui::Align::Min), |ui| {
                                ui.set_width(cw);
                                ui.set_min_height(body_h);
                                let on = menu.col.min(1) == c;
                                let head = head.split(" (F").next().unwrap_or(head);
                                ui.label(RichText::new(head).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(if on { col::MAG } else { col::LIGHT }));
                                ui.label(RichText::new(*help).font(FontId::new(14.0, FontFamily::Proportional)).color(col::GREY));
                                ui.add_space(8.0);
                                egui::ScrollArea::vertical()
                                    .id_salt(("menu-set", c))
                                    .max_height(ui.available_height())
                                    .auto_shrink([false, false])
                                    .show(ui, |ui| {
                                        for (k, (value, label, note)) in rows.iter().enumerate() {
                                            let lit = on && k == hl[c];
                                            let resp = choice_row(ui, label, note, value == cur, lit);
                                            if lit && menu.set_seen != Some((c, k)) {
                                                menu.set_seen = Some((c, k));
                                                if !resp.hovered() {
                                                    ui.scroll_to_rect(resp.rect, None);
                                                }
                                            }
                                            if resp.hovered() {
                                                hover = Some((c, k));
                                            }
                                            if resp.clicked() {
                                                choice = Some((*p, k));
                                            }
                                        }
                                    });
                            });
                        }
                    });
                    // (the mouse only takes the highlight when it moves: a resting pointer leaves the arrows alone)
                    if let Some((c, k)) = hover.filter(|_| ui.input(|i| i.pointer.delta() != egui::Vec2::ZERO)) {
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
                } else if menu.replays {
                    let body_h = max_h.min(need.max(640.0));
                    ui.allocate_ui_with_layout(vec2(width, body_h), egui::Layout::top_down(egui::Align::Min), |ui| {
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
                                // 2026-11-16 21:38:09 -> 16/11/2026 21:38
                                let s = |key: &str| {
                                    let t = r[key].as_str().unwrap_or("");
                                    match (t.get(0..4), t.get(5..7), t.get(8..10), t.get(11..16)) {
                                        (Some(y), Some(m), Some(d), Some(hm)) => date_text(y, m, d, hm),
                                        _ => t.to_string(),
                                    }
                                };
                                let secs = r["frames"].as_f64().unwrap_or(0.0) / 59.7275;
                                let n = r["sessions"].as_u64().unwrap_or(0);
                                let (played, plural, from, to) = (fmt_t(secs), if n > 1 { "s" } else { "" }, s("created"), s("updated"));
                                let note = trf!(
                                    "{played} de jeu · {n} session{plural} · commencée le {from} · dernière image le {to}",
                                    "{played} played · {n} session{plural} · begun {from} · last frame {to}"
                                );
                                let resp = choice_row(ui, g["title"].as_str().unwrap_or("?"), &note, false, k == menu.rep_hl);
                                if resp.hovered() && moved {
                                    menu.rep_hl = k;
                                }
                                if resp.clicked() {
                                    rep_pick = g["name"].as_str().map(String::from);
                                }
                            }
                        });
                    });
                } else {
                egui::ScrollArea::vertical()
                    .id_salt("menu-cards")
                    .max_height(max_h)
                    .min_scrolled_height(max_h.min(need))
                    .auto_shrink([false, true])
                    .show(ui, |ui| {
                ui.set_width(width);
                for row in 0..rows {
                    ui.horizontal(|ui| {
                        ui.spacing_mut().item_spacing = vec2(gap, gap);
                        for k in row * cols..((row + 1) * cols).min(menu.items.len()) {
                            let g = &menu.items[k];
                            let ok = g["rom_ok"].as_bool().unwrap_or(false);
                            let (rect, resp) = ui.allocate_exact_size(vec2(card_w, card_h), if ok { Sense::click() } else { Sense::hover() });
                            if resp.hovered() && ok {
                                menu.hl = k;
                            }
                            if let Some(p) = resp.hover_pos() {
                                hovered = Some((k, p));
                            } else if bubble_test && k == menu.hl {
                                hovered = Some((k, rect.center())); // test: the bubble of the highlighted card
                            }
                            if resp.clicked() && ok {
                                picked = g["name"].as_str().map(String::from);
                            }
                            if resp.secondary_clicked() || (resp.hovered() && ui.input(|i| i.pointer.secondary_clicked())) {
                                // the orders kept for this game, to edit
                                orders_of = g["name"].as_str().map(|n| (n.to_string(), g["title"].as_str().unwrap_or(n).to_string()));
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
                            // text under the art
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
                    });
                    ui.add_space(gap - 4.0);
                }
                });
                }
            });
        });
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
    fn shot_tex(&mut self, ctx: &egui::Context, path: &str) -> Option<(TextureId, [usize; 2])> {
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

    fn shade(ctx: &egui::Context, id: &str, alpha: u8) {
        let screen = ctx.screen_rect();
        egui::Area::new(egui::Id::new(id)).order(egui::Order::Foreground).fixed_pos(screen.min).show(ctx, |ui| {
            let (r, _) = ui.allocate_exact_size(screen.size(), Sense::click());
            ui.painter().rect_filled(r, 0.0, Color32::from_black_alpha(alpha));
        });
    }

    /// F1: the agents' instructions (data\agent_template.md → agent\<game>\CLAUDE.md before every step).
    fn editor_view(&mut self, ctx: &egui::Context) {
        let screen = ctx.screen_rect();
        App::shade(ctx, "editor-shade", 210);
        let (mut save, mut close) = ctx.input_mut(|i| (i.consume_key(egui::Modifiers::CTRL, Key::S), i.key_pressed(Key::Escape)));
        let mut reset = false;
        let mut insert: Option<&str> = None;
        let ed = self.editor.as_mut().unwrap();
        let orders = ed.orders.clone();
        egui::Area::new(egui::Id::new("editor")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, col::BLUE)).corner_radius(10).inner_margin(Margin::same(16)).show(ui, |ui| {
                ui.set_width((screen.width() * 0.8).min(1500.0));
                let title = ui
                    .horizontal(|ui| {
                        let bold = FontId::new(20.0, FontFamily::Name("bold".into()));
                        match &orders {
                            Some((game, name)) => {
                                ui.label(RichText::new(trf!("Ordres gardés · {name}", "Kept orders · {name}")).font(bold).color(col::BLUE));
                                ui.label(RichText::new(format!("agent\\{game}\\ordres.md")).font(mono(13.0)).color(col::DIM));
                            }
                            None => {
                                ui.label(RichText::new(tr("Instructions des agents", "The agents' instructions")).font(bold).color(col::BLUE));
                                ui.label(RichText::new("data\\agent_template.md").font(mono(13.0)).color(col::DIM));
                            }
                        }
                    })
                    .response
                    .rect;
                if close_cross(ui, title, "editor-close") {
                    close = true;
                }
                if orders.is_some() {
                    ui.label(
                        RichText::new(tr(
                            "Les ordres donnés à l'agent de ce jeu et rappelés au début de chaque étape, un par ligne. \
                             Corrigez ou effacez ceux qui ne valent plus (une ligne vide n'est pas gardée).",
                            "The orders given to this game's agent and said again at the start of every step, one per line. \
                             Correct or delete the ones that no longer hold (an empty line is not kept).",
                        ))
                        .font(FontId::new(14.0, FontFamily::Proportional))
                        .color(col::GREY),
                    );
                } else {
                ui.label(
                    RichText::new(tr(
                        "Ce texte devient le CLAUDE.md de l'agent de chaque jeu (agent\\<jeu>\\CLAUDE.md), relu au début de chaque étape. \
                         Les champs entre accolades sont remplis par le programme selon le jeu : {title} {goal} {after_note} {rom} {map_note} {goto_note} \
                         {grid_note} {catch_note} {switch_note} {exp_note} {blocked_note} {buttons_note} {menu_note}. Pour écrire une accolade : {{ ou }}. \
                         La mémoire de partie (memoire.md) est à part et n'est pas modifiée ici.",
                        "This text becomes the CLAUDE.md of each game's agent (agent\\<game>\\CLAUDE.md), read again at the start of every step. \
                         The fields in braces are filled in by the program for each game: {title} {goal} {after_note} {rom} {map_note} {goto_note} \
                         {grid_note} {catch_note} {switch_note} {exp_note} {blocked_note} {buttons_note} {menu_note}. To write a brace: {{ or }}. \
                         The game memory (memoire.md) is separate and is not changed here. The text itself stays in French: it is what the agents read.",
                    ))
                    .font(FontId::new(14.0, FontFamily::Proportional))
                    .color(col::GREY),
                );
                }
                ui.add_space(6.0);
                egui::Frame::new().fill(hex(0x0b0d10)).corner_radius(6).inner_margin(Margin::same(6)).show(ui, |ui| {
                    egui::ScrollArea::vertical().id_salt("editor-scroll").max_height(screen.height() * 0.58).auto_shrink([false, false]).show(ui, |ui| {
                        let out = egui::TextEdit::multiline(&mut ed.text)
                            .id(egui::Id::new("editor-text"))
                            .font(mono(14.0))
                            .lock_focus(true)
                            .frame(false)
                            .desired_width(f32::INFINITY)
                            .desired_rows(30)
                            .show(ui);
                        if let Some(r) = out.state.cursor.char_range() {
                            ed.cursor = Some(r.primary.index);
                        }
                        // the keyboard is the text's from the start (Ctrl+A, typing), without a click in it first
                        if ctx.memory(|m| m.focused().is_none()) {
                            out.response.request_focus();
                        }
                        // a selection dragged past the top or bottom of the box scrolls it (TextEdit then stretches
                        // the selection to the pointer each frame)
                        let view = ui.clip_rect(); // (only its height is the box's: across, it is the parent's)
                        ed.view = Rect::from_x_y_ranges(out.response.rect.x_range(), view.y_range());
                        if out.response.is_pointer_button_down_on() {
                            if let Some(p) = ctx.pointer_interact_pos() {
                                edge_scroll(ui, view, p, 16.0);
                            }
                        }
                    });
                });
                ui.add_space(4.0);
                if orders.is_none() {
                    ui.horizontal_wrapped(|ui| {
                        ui.spacing_mut().item_spacing = vec2(4.0, 4.0);
                        ui.label(RichText::new(tr("Insérer au curseur :", "Insert at the cursor:")).font(FontId::new(14.0, FontFamily::Proportional)).color(col::GREY));
                        for (name, (tip_fr, tip_en)) in TEMPLATE_FIELDS.iter().zip(FIELD_TIPS) {
                            let b = egui::Button::new(RichText::new(format!("{{{name}}}")).font(mono(13.0)).color(col::CYAN)).fill(hex(0x161b22));
                            if ui.add(b).on_hover_text(tr(tip_fr, tip_en)).clicked() {
                                insert = Some(*name);
                            }
                        }
                    });
                }
                ui.add_space(6.0);
                ui.horizontal(|ui| {
                    let button = |ui: &mut egui::Ui, t: &str, c: Color32| ui.add(egui::Button::new(RichText::new(t).font(FontId::new(15.0, FontFamily::Proportional)).color(c)));
                    if button(ui, tr("Enregistrer (Ctrl+S)", "Save (Ctrl+S)"), col::GREEN).clicked() {
                        save = true;
                    }
                    if button(ui, tr("Annuler (Échap)", "Cancel (Esc)"), col::LIGHT).clicked() {
                        close = true;
                    }
                    if orders.is_none() && button(ui, tr("Revenir à l'original", "Back to the original"), col::YELLOW).clicked() {
                        reset = true;
                    }
                    ui.label(RichText::new(&ed.status.0).font(FontId::new(14.0, FontFamily::Proportional)).color(ed.status.1));
                });
            });
        });
        if let Some(name) = insert {
            let at = ed.cursor.unwrap_or(ed.text.chars().count());
            let byte = ed.text.char_indices().nth(at).map(|(b, _)| b).unwrap_or(ed.text.len());
            let field = format!("{{{name}}}");
            ed.text.insert_str(byte, &field);
            let after = at + field.chars().count();
            ed.cursor = Some(after);
            let id = egui::Id::new("editor-text");
            let mut state = egui::text_edit::TextEditState::load(ctx, id).unwrap_or_default();
            state.cursor.set_char_range(Some(egui::text::CCursorRange::one(egui::text::CCursor::new(after))));
            state.store(ctx, id);
            ctx.memory_mut(|m| m.request_focus(id));
        }
        if let (true, Some((game, name))) = (save, &orders) {
            // the kept orders: one "- " line each, as the worker writes them (an empty file: none left)
            let dir = sys::root().join("agent").join(game);
            let lines: Vec<&str> = ed.text.lines().map(str::trim).map(|l| l.strip_prefix("- ").unwrap_or(l)).filter(|l| !l.is_empty()).collect();
            let text: String = lines.iter().map(|l| format!("- {l}\n")).collect();
            match std::fs::create_dir_all(&dir).and_then(|_| std::fs::write(dir.join("ordres.md"), text)) {
                Ok(()) => {
                    let line = trf!("ordres gardés de {name} modifiés : {} ordre(s)", "kept orders of {name} changed: {} order(s)", lines.len());
                    self.dash.lock().unwrap().add("◘", &line, "mag");
                    // (an order removed here no longer waits in the queue either)
                    self.worker.drop_unkept(game);
                    self.editor = None;
                }
                Err(e) => ed.status = (trf!("enregistrement impossible : {e}", "could not save: {e}"), col::RED),
            }
            return;
        }
        if orders.is_some() {
            if close {
                self.editor = None;
            }
            return;
        }
        let data = sys::root().join("data");
        let (file, original) = (data.join("agent_template.md"), data.join("agent_template.default.md"));
        if reset {
            match std::fs::read_to_string(&original) {
                Ok(t) => {
                    ed.text = t;
                    ed.status = (tr("texte d'origine rechargé : Enregistrer pour le garder", "original text loaded again: Save to keep it").into(), col::YELLOW);
                }
                Err(e) => ed.status = (trf!("original introuvable : {e}", "original not found: {e}"), col::RED),
            }
        }
        if save {
            match check_template(&ed.text) {
                Err(e) => ed.status = (e, col::RED),
                Ok(()) => {
                    if !original.exists() {
                        let _ = std::fs::copy(&file, &original); // the shipped text, to come back to
                    }
                    match std::fs::write(&file, ed.text.as_bytes()) {
                        Ok(()) => {
                            let line = tr("instructions des agents enregistrées : appliquées dès la prochaine étape", "agents' instructions saved: they apply from the next step");
                            self.dash.lock().unwrap().add("◘", line, "mag");
                            close = true;
                        }
                        Err(e) => ed.status = (trf!("enregistrement impossible : {e}", "could not save: {e}"), col::RED),
                    }
                }
            }
        }
        if close {
            self.editor = None;
        }
    }

    /// The rows of a menu: (value, label, note).
    fn picker_rows(&self, p: Pick) -> Vec<(String, String, String)> {
        match p {
            Pick::Model => {
                let list = self.worker.models.lock().unwrap().clone();
                let family_note = |id: &str| {
                    let id = id.to_ascii_lowercase();
                    if id.contains("fable") || id.contains("mythos") {
                        tr("le plus capable · le plus cher et le plus lent", "the most capable · the dearest and slowest")
                    } else if id.contains("opus") {
                        tr("très capable · bon équilibre", "very capable · a good balance")
                    } else if id.contains("sonnet") {
                        tr("rapide · moins cher", "fast · cheaper")
                    } else if id.contains("haiku") {
                        tr("très rapide · le moins cher, joue moins bien", "very fast · the cheapest, plays less well")
                    } else {
                        ""
                    }
                };
                // by family (fable, opus, sonnet, haiku): first its alias (always the newest), then the account's
                // versions of it, newest first (the list's own order); then any model of another family
                let mut rows: Vec<(String, String, String)> = Vec::new();
                let family = |id: &str| MODELS.iter().position(|f| id.contains(f) || (*f == "fable" && id.contains("mythos"))).unwrap_or(MODELS.len());
                for (k, a) in MODELS.iter().enumerate() {
                    let fam = family_note(a);
                    let note = if list.is_empty() { fam.to_string() } else { trf!("{fam} · suit toujours le plus récent", "{fam} · always the newest") };
                    rows.push((a.to_string(), self.worker.model_label(a), note));
                    for (n, (id, name)) in list.iter().filter(|(id, _)| family(id) == k).enumerate() {
                        let note = if n == 0 { tr("version la plus récente", "newest version") } else { tr("version précédente", "older version") };
                        rows.push((id.clone(), format!("  {}", name.trim_start_matches("Claude ")), note.to_string()));
                    }
                }
                for (id, name) in list.iter().filter(|(id, _)| family(id) == MODELS.len()) {
                    rows.push((id.clone(), name.trim_start_matches("Claude ").to_string(), String::new()));
                }
                let cur = self.worker.st.lock().unwrap().str("model");
                if !rows.iter().any(|r| r.0 == cur) {
                    rows.insert(0, (cur.clone(), self.worker.model_label(&cur), tr("réglage actuel", "current setting").into()));
                }
                rows
            }
            Pick::Effort => EFFORTS
                .iter()
                .map(|e| {
                    let note = match *e {
                        "low" => tr("réfléchit peu : rapide et économe", "thinks little: fast and thrifty"),
                        "medium" => tr("équilibré", "balanced"),
                        "high" => tr("réfléchit plus : plus lent, plus de quota", "thinks more: slower, more quota"),
                        "xhigh" => tr("très poussé (modèles récents : Opus 4.7+, Fable, Sonnet 5+)", "very thorough (recent models: Opus 4.7+, Fable, Sonnet 5+)"),
                        _ => tr("maximum : lent et coûteux (modèles récents)", "maximum: slow and costly (recent models)"),
                    };
                    (e.to_string(), e.to_string(), note.to_string())
                })
                .collect(),
            Pick::Look => LOOKS.iter().map(|(v, l, n, le, ne)| (v.to_string(), tr(l, le).to_string(), tr(n, ne).to_string())).collect(),
            Pick::Palette => self.dash.lock().unwrap().game["palettes"]
                .as_array()
                .into_iter()
                .flatten()
                .map(|p| {
                    let (name, label) = (p[0].as_str().unwrap_or(""), p[1].as_str().unwrap_or(""));
                    let english = PALETTES_EN.iter().find(|(k, _)| *k == name).map(|(_, e)| *e).unwrap_or(label);
                    (name.to_string(), tr(label, english).to_string(), String::new())
                })
                .collect(),
            Pick::Speed => SPEEDS
                .iter()
                .map(|n| {
                    let note = if *n == 1 {
                        tr("le jeu tourne toujours à sa vraie vitesse", "the game always runs at its real speed").to_string()
                    } else {
                        trf!("les commandes de Claude vont {n} fois plus vite", "Claude's commands go {n} times faster")
                    };
                    (n.to_string(), format!("x{n}"), note)
                })
                .collect(),
        }
    }

    fn picker_current(&self, p: Pick) -> String {
        match p {
            Pick::Model => self.worker.st.lock().unwrap().str("model"),
            Pick::Effort => self.worker.st.lock().unwrap().str("effort"),
            Pick::Speed => self.worker.speed().to_string(),
            Pick::Look => self.worker.st.lock().unwrap().str("look"),
            Pick::Palette => self.dash.lock().unwrap().game["palette"].as_str().unwrap_or("").to_string(),
        }
    }

    /// A list's title and help line.
    fn picker_text(&self, p: Pick) -> (&'static str, &'static str) {
        match p {
            Pick::Model => (
                tr("Modèle (F4)", "Model (F4)"),
                if self.worker.models.lock().unwrap().is_empty() {
                    tr(
                        "Liste des modèles du compte pas encore lue (la connexion Claude Code se renouvelle au lancement de l'agent ; nouvel essai toutes les 30 s). En attendant, chaque alias prend le dernier modèle de sa famille.",
                        "The account's model list is not read yet (the Claude Code login renews when the agent starts; tried again every 30 s). Meanwhile each alias takes the newest model of its family.",
                    )
                } else {
                    tr("Les modèles de ton compte Claude. Le choix vaut à partir de la prochaine étape.", "The models of your Claude account. The choice counts from the next step.")
                },
            ),
            Pick::Effort => (
                tr("Effort de réflexion (F5)", "Thinking effort (F5)"),
                tr(
                    "Plus d'effort = Claude réfléchit plus longtemps avant d'agir. Vaut à partir de la prochaine étape.",
                    "More effort = Claude thinks longer before acting. Counts from the next step.",
                ),
            ),
            Pick::Speed => (
                tr("Vitesse du jeu (F9)", "Game speed (F9)"),
                tr(
                    "Vitesse des commandes de Claude. Quand il réfléchit, le jeu tourne à x1. Au-delà de x1, le son peut grésiller.",
                    "The speed of Claude's commands. While it thinks, the game runs at x1. Above x1, the sound may crackle.",
                ),
            ),
            Pick::Look => (
                tr("Affichage de l'écran (F6)", "Screen display (F6)"),
                tr(
                    "Filtre appliqué à l'écran du jeu dans cette fenêtre. Les captures que Claude lit restent nettes et sans filtre : c'est ce qu'il lit le mieux.",
                    "A filter on the game screen in this window. The screenshots Claude reads stay sharp and unfiltered: that is what it reads best.",
                ),
            ),
            Pick::Palette => (
                tr("Palette du jeu Game Boy", "Game Boy palette"),
                tr(
                    "Les couleurs d'un jeu en noir et blanc : celles que lui donne une Game Boy Color, ses 12 palettes au choix, ou les écrans d'origine. Claude, lui, reçoit toujours les couleurs GBC du jeu.",
                    "The colours of a black-and-white game: those a Game Boy Color gives it, its 12 palettes, or the original screens. Claude always gets the game's GBC colours.",
                ),
            ),
        }
    }

    /// Sets row `k` of a list (nothing when it is already the setting).
    fn choose(&mut self, p: Pick, k: usize) {
        let Some(value) = self.picker_rows(p).get(k).map(|r| r.0.clone()) else { return };
        if value == self.picker_current(p) {
            return;
        }
        match p {
            Pick::Model => self.worker.set_model(&value),
            Pick::Effort => self.worker.set_effort(&value),
            Pick::Speed => self.worker.set_speed(value.parse().unwrap_or(1)),
            Pick::Look => self.worker.st.lock().unwrap().set("look", json!(value)),
            Pick::Palette => {
                let label = self.picker_rows(p).get(k).map(|r| r.1.clone()).unwrap_or_default();
                self.worker.set_palette(value, label);
            }
        }
    }

    fn open_picker(&mut self, p: Pick) {
        let cur = self.picker_current(p);
        self.picker_hl = self.picker_rows(p).iter().position(|r| r.0 == cur).unwrap_or(0);
        self.picker = Some(p);
    }

    /// F4 / F5 / F9: a list to choose from (arrows + Entrée, or a click; Échap or the same key closes it).
    fn picker_view(&mut self, ctx: &egui::Context) {
        let Some(p) = self.picker else { return };
        App::shade(ctx, "picker-shade", 160);
        let rows = self.picker_rows(p);
        let n = rows.len();
        let own_key = match p {
            Pick::Model => Key::F4,
            Pick::Effort => Key::F5,
            Pick::Speed => Key::F9,
            Pick::Look => Key::F6,
            Pick::Palette => Key::Escape,
        };
        let (mut close, up, down, enter) = ctx.input(|i| {
            let any = |keys: &[Key]| keys.iter().any(|k| i.key_pressed(*k));
            (
                any(&[Key::Escape, own_key]),
                any(&[Key::ArrowUp, Key::Z, Key::W]),
                any(&[Key::ArrowDown, Key::S]),
                i.key_pressed(Key::Enter),
            )
        });
        // nothing typed may land in the order box while the menu is up
        ctx.memory_mut(|m| {
            if let Some(id) = m.focused() {
                m.surrender_focus(id);
            }
        });
        if n > 0 {
            if up {
                self.picker_hl = (self.picker_hl + n - 1) % n;
            }
            if down {
                self.picker_hl = (self.picker_hl + 1) % n;
            }
            self.picker_hl = self.picker_hl.min(n - 1);
        }
        let cur = self.picker_current(p);
        let (title, help) = self.picker_text(p);
        let mut chosen: Option<usize> = if enter && n > 0 { Some(self.picker_hl) } else { None };
        egui::Area::new(egui::Id::new("picker")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, col::MAG)).corner_radius(10).inner_margin(Margin::same(18)).show(ui, |ui| {
                ui.set_width(600.0);
                let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
                let t = ui.label(RichText::new(title).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(col::MAG)).rect;
                if close_cross(ui, t, "picker-close") {
                    close = true;
                }
                ui.label(RichText::new(help).font(prop(14.0)).color(col::GREY));
                ui.add_space(8.0);
                let max_h = (ctx.screen_rect().height() - 260.0).max(200.0);
                egui::ScrollArea::vertical().max_height(max_h).auto_shrink([false, true]).show(ui, |ui| {
                    for (k, (value, label, note)) in rows.iter().enumerate() {
                        let resp = choice_row(ui, label, note, *value == cur, k == self.picker_hl);
                        if resp.hovered() {
                            self.picker_hl = k;
                        }
                        if resp.clicked() {
                            chosen = Some(k);
                        }
                    }
                });
                ui.add_space(8.0);
                ui.label(RichText::new(tr("↑ ↓ puis Entrée, ou un clic · Échap pour fermer", "↑ ↓ then Enter, or a click · Esc to close")).font(prop(13.0)).color(col::DIM));
            });
        });
        if let Some(k) = chosen {
            self.choose(p, k);
            close = true;
        }
        if close {
            self.picker = None;
        }
    }

    /// The controller: how it maps, and how long it may be left alone before the agent takes the game back.
    fn pad_view(&mut self, ctx: &egui::Context) {
        App::shade(ctx, "pad-shade", 160);
        let mut close = ctx.input(|i| i.key_pressed(Key::Escape));
        let mut secs = self.worker.pad_resume_secs();
        let mut on = secs > 0;
        if secs == 0 {
            secs = self.worker.st.lock().unwrap().0["pad_resume_last"].as_u64().unwrap_or(30);
        }
        let pads: Vec<String> = self.pad.as_ref().map(|g| g.gamepads().map(|(_, p)| p.name().to_string()).collect()).unwrap_or_default();
        egui::Area::new(egui::Id::new("pad")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, col::YELLOW)).corner_radius(10).inner_margin(Margin::same(18)).show(ui, |ui| {
                ui.set_width(560.0);
                let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
                let t = ui.label(RichText::new(tr("Manette", "Controller")).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(col::YELLOW)).rect;
                if close_cross(ui, t, "pad-close") {
                    close = true;
                }
                ui.add_space(4.0);
                let found = if pads.is_empty() { tr("aucune manette branchée", "no controller plugged in").to_string() } else { pads.join(", ") };
                ui.label(RichText::new(trf!("Détectée : {found}", "Found: {found}")).font(prop(14.0)).color(col::GREY));
                ui.label(
                    RichText::new(tr(
                        "Un bouton (fenêtre active) met l'agent en pause et coupe sa commande : tu joues. \
                         A/B (croix/rond), Start, Select, croix directionnelle, LB/RB = L/R. X/Y, gâchettes et sticks ne font rien.",
                        "A button (window active) pauses the agent and cuts its command: you play. \
                         A/B (cross/circle), Start, Select, D-pad, LB/RB = L/R. X/Y, triggers and sticks do nothing.",
                    ))
                    .font(prop(14.0))
                    .color(col::LIGHT),
                );
                ui.add_space(10.0);
                ui.checkbox(&mut on, RichText::new(tr("L'agent reprend tout seul quand la manette n'est plus touchée", "The agent takes over again by itself once the controller is left alone")).font(prop(15.0)));
                ui.add_enabled_ui(on, |ui| {
                    ui.horizontal(|ui| {
                        ui.label(RichText::new(tr("après", "after")).font(prop(15.0)));
                        ui.spacing_mut().slider_width = 260.0;
                        ui.add(egui::Slider::new(&mut secs, 5..=600).logarithmic(true).suffix(" s"));
                    });
                });
                ui.label(
                    RichText::new(tr(
                        "F2 ou un ordre le relancent tout de suite. Il reprend dans le mode d'avant (auto ou non).",
                        "F2 or an order restarts it at once. It goes on in the mode it had (auto or not).",
                    ))
                    .font(prop(13.0))
                    .color(col::DIM),
                );
                ui.add_space(8.0);
                if ui.button(RichText::new(tr("Fermer (Échap)", "Close (Esc)")).font(prop(15.0))).clicked() {
                    close = true;
                }
            });
        });
        if on {
            self.worker.st.lock().unwrap().0["pad_resume_last"] = json!(secs);
            self.worker.set_pad_resume_secs(secs);
        } else {
            self.worker.st.lock().unwrap().0["pad_resume_last"] = json!(secs);
            self.worker.set_pad_resume_secs(0);
        }
        if close {
            self.pad_menu = false;
        }
    }

    /// F12: the text font (the program's fonts\ folder or the PC's fixed-width fonts) and its size.
    fn font_view(&mut self, ctx: &egui::Context) {
        let screen = ctx.screen_rect();
        App::shade(ctx, "font-shade", 120); // light: the window behind shows the font being tried
        let mut close = ctx.input(|i| i.key_pressed(Key::Escape));
        let (cur_path, cur_index) = {
            let st = self.worker.st.lock().unwrap();
            (st.str("font"), st.0["font_index"].as_u64().unwrap_or(0) as u32)
        };
        let mut pick: Option<Option<fonts::Choice>> = None;
        let mut size = fonts::size();
        let menu = self.font_menu.as_mut().unwrap();
        let list = menu.list.lock().unwrap().clone();
        egui::Area::new(egui::Id::new("fonts")).order(egui::Order::Tooltip).anchor(Align2::RIGHT_TOP, vec2(-30.0, 60.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, col::GOLD)).corner_radius(10).inner_margin(Margin::same(16)).show(ui, |ui| {
                ui.set_width(560.0);
                let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
                let t = ui.label(RichText::new(tr("Police du texte", "Text font")).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(col::GOLD)).rect;
                if close_cross(ui, t, "fonts-close") {
                    close = true;
                }
                ui.horizontal(|ui| {
                    ui.label(RichText::new(tr("Taille", "Size")).font(prop(15.0)).color(col::LIGHT));
                    if ui.button(RichText::new(" − ").font(prop(15.0))).clicked() {
                        size -= 1.0;
                    }
                    ui.add(egui::Slider::new(&mut size, 9.0..=32.0).step_by(1.0).show_value(true));
                    if ui.button(RichText::new(" + ").font(prop(15.0))).clicked() {
                        size += 1.0;
                    }
                });
                let sample = tr("Aperçu : Pikachu lance Éclair ! ./g goto 12 7 → (0:17) 0123456789", "Preview: Pikachu used Thunderbolt! ./g goto 12 7 → (0:17) 0123456789");
                ui.label(RichText::new(sample).font(mono(14.0)).color(col::LIGHT));
                ui.add_space(6.0);
                ui.add(egui::TextEdit::singleline(&mut menu.filter).hint_text(tr("rechercher une police", "search for a font")).font(prop(14.0)).desired_width(f32::INFINITY));
                ui.add_space(4.0);
                egui::ScrollArea::vertical().id_salt("font-list").max_height(screen.height() * 0.5).auto_shrink([false, true]).show(ui, |ui| {
                    let textures = &mut menu.textures;
                    // one line: the font's name drawn in that font (the plain name until it is drawn)
                    let mut row = |ui: &mut egui::Ui, on: bool, key: (std::path::PathBuf, u32), pic: Option<&Arc<fonts::Preview>>, name: &str| -> bool {
                        let h = 26.0;
                        let (rect, resp) = ui.allocate_exact_size(vec2(ui.available_width(), h), Sense::click());
                        let fill = if on { hex(0x3e5f8a) } else if resp.hovered() { hex(0x23324a) } else { Color32::TRANSPARENT };
                        ui.painter().rect_filled(rect, 4.0, fill);
                        let colour = if on { Color32::WHITE } else { col::LIGHT };
                        let tex = pic.map(|p| {
                            textures
                                .entry(key)
                                .or_insert_with(|| {
                                    let img = egui::ColorImage::from_rgba_unmultiplied(p.size, &p.rgba);
                                    ui.ctx().load_texture(format!("font-{name}"), img, TextureOptions::LINEAR)
                                })
                                .clone()
                        });
                        match tex {
                            Some(t) => {
                                let [w, ih] = t.size();
                                let k = (h - 2.0) / ih as f32;
                                let size = vec2((w as f32 * k).min(rect.width() - 12.0), h - 2.0);
                                let uv_w = size.x / (w as f32 * k);
                                let r = Rect::from_min_size(pos2(rect.left() + 6.0, rect.top() + 1.0), size);
                                ui.painter().image(t.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(uv_w, 1.0)), colour);
                            }
                            None => {
                                ui.painter().text(pos2(rect.left() + 6.0, rect.center().y), Align2::LEFT_CENTER, name, prop(15.0), colour);
                            }
                        }
                        resp.on_hover_text(name).clicked()
                    };
                    let default_pic = list.as_ref().and_then(|(_, d)| d.clone());
                    if row(ui, cur_path.is_empty(), (std::path::PathBuf::new(), 0), default_pic.as_ref(), tr("Par défaut (Cascadia Mono)", "Default (Cascadia Mono)")) {
                        pick = Some(None);
                    }
                    let Some((list, _)) = &list else {
                        ui.label(RichText::new(tr("recherche des polices…", "looking for fonts…")).font(prop(14.0)).color(col::DIM));
                        return;
                    };
                    let f = menu.filter.to_lowercase();
                    for (user, head) in [(true, tr("Dossier fonts du programme", "The program's fonts folder")), (false, tr("Polices à chasse fixe du PC", "The PC's fixed-width fonts"))] {
                        ui.add_space(6.0);
                        ui.label(RichText::new(head).font(FontId::new(14.0, FontFamily::Name("bold".into()))).color(col::GREY));
                        let mut any = false;
                        for c in list.iter().filter(|c| c.user == user && c.name.to_lowercase().contains(&f)) {
                            any = true;
                            let on = cur_path == c.path.display().to_string() && cur_index == c.index;
                            if row(ui, on, (c.path.clone(), c.index), c.preview.as_ref(), &c.name) {
                                pick = Some(Some(c.clone()));
                            }
                        }
                        if !any {
                            let t = if user {
                                tr("vide : mets des .ttf / .otf dans le dossier fonts, puis rouvre ce menu", "empty: put .ttf / .otf files in the fonts folder, then open this menu again")
                            } else {
                                tr("aucune", "none")
                            };
                            ui.label(RichText::new(t).font(prop(13.0)).color(col::DIM));
                        }
                    }
                });
                ui.add_space(8.0);
                ui.horizontal(|ui| {
                    if ui.button(RichText::new(tr("Ouvrir le dossier fonts", "Open the fonts folder")).font(prop(15.0))).clicked() {
                        let _ = std::process::Command::new("explorer").arg(fonts::dir()).spawn();
                    }
                    if ui.button(RichText::new(tr("Fermer (Échap)", "Close (Esc)")).font(prop(15.0))).clicked() {
                        close = true;
                    }
                });
            });
        });
        if (size - fonts::size()).abs() > 0.01 {
            self.set_font_size(size);
        }
        if let Some(choice) = pick {
            self.set_font(ctx, choice.as_ref());
        }
        if close {
            self.font_menu = None;
        }
    }
}
