//! The window: header, live feed (left), game screen + agent/usage + minimap (middle), team (right),
//! order box and key help (bottom); the game menu over everything at launch and on F8, the agent's instructions
//! (F1) and the text font (F12) the same way. A game controller takes the game over from the agent.
//! Everything the keys do is also a button (bottom bar), for the mouse.

use crate::model::{col, dollars, en, fmt_n, fmt_t, hex, money, tr, Diff, Entry, Shared, Span, MAX_LINES};
use crate::trf;
use crate::sys;
use crate::usage;
use crate::worker::{level_name, title_of, Worker, AUTO, EFFORTS, MODELS, SPEEDS};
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

mod agent_panel;
mod bag;
mod editor;
mod feed;
mod filters;
mod flow;
mod stream;
mod font_menu;
mod frame;
mod input;
mod layout;
mod lightbox;
mod looks;
mod menu;
mod panes;
mod pickers;
mod player;
mod screen;
mod snapshot;
mod widgets;

use bag::*;
use frame::FrameData;
use layout::Pane;
use lightbox::*;
use panes::{lerp_rect, Placed};
use screen::look_lines;
use widgets::*;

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

/// What a key or a bottom-bar button does.
#[derive(Clone, Copy, PartialEq)]
enum Act {
    Auto,
    Stop,
    Model,
    Effort,
    Palette,
    /// the boxes' places (Maj+F6)
    Layout,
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

/// The two lists of the game menu's "Modèle / Effort" tab, left to right.
const SET_PICKS: [Pick; 2] = [Pick::Model, Pick::Effort];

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
    /// the "Relectures" tab (the recorded games) instead of the games, its highlighted recording (place in that
    /// tab) and the one last brought into view
    replays: bool,
    rep_hl: usize,
    rep_shown: Option<usize>,
    /// the recording whose deletion is being confirmed (place in `items`), and why the last try failed
    rep_ask: Option<usize>,
    rep_err: Option<String>,
}

impl Menu {
    fn new(items: Vec<Value>, hl: usize, first: bool) -> Self {
        Menu {
            items,
            hl,
            first,
            cols: 1,
            shown: None,
            tab: false,
            col: 0,
            set_hl: None,
            set_seen: None,
            replays: false,
            rep_hl: 0,
            rep_shown: None,
            rep_ask: None,
            rep_err: None,
        }
    }

    /// The recorded games, in the menu's order: their places in `items`.
    fn recs(&self) -> Vec<usize> {
        (0..self.items.len()).filter(|&k| self.items[k]["replay"].is_object()).collect()
    }
}

pub struct App {
    dash: Shared,
    worker: Arc<Worker>,
    /// the engine's pictures, made ready on their own threads
    stream: stream::Stream,
    screen: screen::Screen,
    /// the scale each of the game's screens is shown at this frame (screen pixels per console pixel)
    shown_k: [usize; 2],
    /// the HP the game's own bars show in the picture on screen, and the last ones by Pokémon (its uid)
    bars: Vec<sys::Bar>,
    bars_seen: HashMap<String, (u16, Instant)>,
    /// the display menu's example pictures
    samples: Option<looks::Samples>,
    /// a list opened in this very frame (its own key, still pressed, must not close it)
    picker_new: bool,
    /// the boxes' places (see `panes`), and the window that sets them (Maj+F6; `layout_new`: just opened)
    panes: panes::Panes,
    layout_menu: bool,
    layout_new: bool,
    shown: [u32; 2],
    made: u32,
    paints: u32,
    /// the last paint, and the seconds between two
    painted: Instant,
    refresh: f64,
    started: Instant,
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
    /// where each of the game's screens is drawn in its box (the "seul" view grows from there and shrinks back to it)
    screen_at: Vec<(usize, Rect)>,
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
    /// a replay's slider dragged: the frame under the mouse
    seek_drag: Option<f64>,
    /// a replay's jump just asked: (frame, the engine's jump count then, when), drawn until the engine has it
    seek_hold: Option<(f64, u64, Instant)>,
    /// the pictures of the replay's keyframes (the slider's bubble), see player.rs
    thumbs: player::Thumbs,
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
    stylus_now: Option<(i64, i64)>,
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

pub(crate) type IconOf<'a> =&'a mut dyn FnMut(&str) -> Option<(TextureId, [usize; 2])>;

/// At the end of egui's pass (see `App::new`): when a right click armed `grab`, the text egui was copying is taken
/// out of the frame's output and kept there instead.
fn grab_copy(ctx: &egui::Context, grab: &std::sync::Mutex<Grab>) {
    let mut g = grab.lock().unwrap();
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
        cc.egui_ctx.on_end_pass("grab-copy", Arc::new(move |ctx| grab_copy(ctx, &g)));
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
            stream: stream::Stream::start(),
            screen: Default::default(),
            shown_k: [0; 2],
            bars: vec![],
            bars_seen: HashMap::new(),
            samples: None,
            picker_new: false,
            panes: Default::default(),
            layout_menu: false,
            layout_new: false,
            shown: [0; 2],
            made: 0,
            paints: 0,
            painted: Instant::now(),
            refresh: 1.0 / 60.0,
            started: Instant::now(),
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
            screen_at: Vec::new(),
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
            seek_drag: None,
            seek_hold: None,
            thumbs: Default::default(),
            party_tab: PartyTab::Team,
            dex: Default::default(),
            boxes: Default::default(),
            opts: Default::default(),
            shots: HashMap::new(),
            bubble: None,
            picked: false,
            win_title: TITLE.to_string(),
            stylus: None,
            stylus_now: None,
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

    fn set_explain(&mut self, lang: &str) {
        self.worker.st.lock().unwrap().set("explain", json!(lang));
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
        self.menu.is_some() || self.editor.is_some() || self.font_menu.is_some() || self.pad_menu || self.picker.is_some() || self.layout_menu
    }

    fn shade(ctx: &egui::Context, id: &str, alpha: u8) {
        let screen = ctx.screen_rect();
        egui::Area::new(egui::Id::new(id)).order(egui::Order::Foreground).fixed_pos(screen.min).show(ctx, |ui| {
            let (r, _) = ui.allocate_exact_size(screen.size(), Sense::click());
            ui.painter().rect_filled(r, 0.0, Color32::from_black_alpha(alpha));
        });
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
    if rgb.len() > 256 * 192 * 3 {
        // a DS's 3D in high resolution: 6 bits a channel, each colour worked out once
        static MAP: OnceLock<Vec<[u8; 3]>> = OnceLock::new();
        let map = MAP.get_or_init(|| {
            let full = |v: usize| (v << 2 | v >> 4) as u8;
            let mut all: Vec<u8> = (0..1 << 18).flat_map(|i: usize| [full(i >> 12), full(i >> 6 & 63), full(i & 63)]).collect();
            all.chunks_mut(256 * 3).for_each(|c| lcd_colours(c, true));
            all.chunks_exact(3).map(|c| [c[0], c[1], c[2]]).collect()
        });
        for px in rgb.chunks_exact_mut(3) {
            px.copy_from_slice(&map[(px[0] as usize >> 2) << 12 | (px[1] as usize >> 2) << 6 | px[2] as usize >> 2]);
        }
        return;
    }
    for px in rgb.chunks_exact_mut(3) {
        let (r, g, b) = (lin[px[0] as usize], lin[px[1] as usize], lin[px[2] as usize]);
        for (c, row) in m.iter().enumerate() {
            let v = ((row[0] * r + row[1] * g + row[2] * b) * lum).clamp(0.0, 1.0);
            px[c] = out[(v * 1023.0) as usize];
        }
    }
}
