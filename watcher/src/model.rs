//! What the window shows, fed by the worker threads: the live feed (finished lines + the line being
//! streamed), the running and last agent step, the last game state, and the saved settings.

use eframe::egui::Color32;
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use std::time::{Instant, SystemTime};

pub const MAX_LINES: usize = 1000;

// --- the interface's language ---------------------------------------------------------------------
// One switch for everything the window writes: the setting `lang` (F10, the "FR / EN" toggle of the Partie
// panel). English when it is "en", French otherwise ("jp", the Japanese Green's panel, keeps the French window).
// Texts are picked when drawn (or when a feed line is written: a line keeps the language it was written in).

static EN: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

thread_local! {
    /// a box with its own language (the agent / usage box's FR / EN switch) while it is drawn: `with_lang`
    static OVERRIDE: std::cell::Cell<Option<bool>> = const { std::cell::Cell::new(None) };
}

/// The window speaks English (setting `lang` = "en"), or the box being drawn does (`with_lang`).
pub fn en() -> bool {
    OVERRIDE.with(|o| o.get()).unwrap_or_else(|| EN.load(std::sync::atomic::Ordering::Relaxed))
}

/// `f` drawn in `lang` ("en" / "fr") whatever the window's language: `tr` / `trf` answer in it meanwhile (this
/// thread only: the worker's feed lines keep the window's language).
pub fn with_lang<R>(lang: &str, f: impl FnOnce() -> R) -> R {
    let old = OVERRIDE.with(|o| o.replace(Some(lang == "en")));
    let out = f();
    OVERRIDE.with(|o| o.set(old));
    out
}

fn set_ui_lang(lang: &str) {
    EN.store(lang == "en", std::sync::atomic::Ordering::Relaxed);
}

/// The French text, or its English one when the window speaks English.
pub fn tr<'a>(fr: &'a str, en: &'a str) -> &'a str {
    if self::en() {
        en
    } else {
        fr
    }
}

/// `tr` for formatted texts: `trf!("{n} étape(s)", "{n} step(s)")` (both formats take the same arguments).
#[macro_export]
macro_rules! trf {
    ($fr:literal, $en:literal $(, $arg:expr)* $(,)?) => {
        if $crate::model::en() { format!($en $(, $arg)*) } else { format!($fr $(, $arg)*) }
    };
}

/// Per-game totals of the steps played before they were counted (once, at the first start of this version):
/// each `step end` line of watch.log goes to the game whose agent folder began a Claude Code conversation when
/// the step began (~/.claude/projects/<...-agent-GAME>/<id>.jsonl, first timestamp within 2 min). A step with no
/// such conversation (deleted, older) stays in the overall total only.
fn backfill_totals() -> Value {
    // the folder name Claude Code gives a working directory: every character but a letter or digit is '-'
    let encode = |s: &str| s.chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '-' }).collect::<String>();
    let games: Vec<String> = std::fs::read_dir(crate::sys::root().join("agent"))
        .map(|r| r.flatten().filter(|e| e.path().is_dir()).map(|e| e.file_name().to_string_lossy().to_string()).collect())
        .unwrap_or_default();
    let mut starts: Vec<(i64, String)> = Vec::new(); // (unix seconds, game)
    let home = std::env::var_os("USERPROFILE").map(std::path::PathBuf::from).unwrap_or_default();
    for d in std::fs::read_dir(home.join(".claude").join("projects")).into_iter().flatten().flatten() {
        let name = d.file_name().to_string_lossy().to_string();
        // the longest match first: "emerald-en" is not "emerald"
        let Some(game) = games.iter().filter(|g| name.ends_with(&format!("-agent-{}", encode(g)))).max_by_key(|g| g.len()) else { continue };
        for f in std::fs::read_dir(d.path()).into_iter().flatten().flatten() {
            if f.path().extension().is_none_or(|x| x != "jsonl") {
                continue;
            }
            if let Some(t) = first_timestamp(&f.path()) {
                starts.push((t, game.clone()));
            }
        }
    }
    let mut out = serde_json::Map::new();
    let log = std::fs::read_to_string(crate::sys::runtime().join("watch.log")).unwrap_or_default();
    for line in log.lines() {
        // "2026-12-01 04:08:54 step end code=0 731s cost=1.51 result=..."
        let Some(rest) = line.get(20..).and_then(|r| r.strip_prefix("step end code=")) else { continue };
        let mut it = rest.split_whitespace().skip(1);
        let secs = it.next().and_then(|s| s.strip_suffix('s')).and_then(|s| s.parse::<f64>().ok()).unwrap_or(0.0);
        let cost = it.next().and_then(|s| s.strip_prefix("cost=")).and_then(|s| s.parse::<f64>().ok()).unwrap_or(0.0);
        let Some(end) = line
            .get(..19)
            .and_then(|d| chrono::NaiveDateTime::parse_from_str(d, "%Y-%m-%d %H:%M:%S").ok())
            .and_then(|n| n.and_local_timezone(chrono::Local).earliest())
        else {
            continue;
        };
        let start = end.timestamp() - secs as i64;
        let Some((at, game)) = starts.iter().min_by_key(|(t, _)| (t - start).abs()) else { continue };
        if (at - start).abs() > 120 {
            continue;
        }
        let g = out.entry(game.clone()).or_insert(json!({"cost": 0.0, "steps": 0, "seconds": 0.0}));
        *g = json!({
            "cost": g["cost"].as_f64().unwrap_or(0.0) + cost, "steps": g["steps"].as_u64().unwrap_or(0) + 1,
            "seconds": g["seconds"].as_f64().unwrap_or(0.0) + secs
        });
    }
    Value::Object(out)
}

/// When a Claude Code conversation (a .jsonl file) began: the first timestamp of its first 20 lines, in unix seconds.
fn first_timestamp(path: &std::path::Path) -> Option<i64> {
    use std::io::BufRead;
    let Ok(file) = std::fs::File::open(path) else { return None };
    for line in std::io::BufReader::new(file).lines().take(20).map_while(Result::ok) {
        let ts = serde_json::from_str::<Value>(&line).ok().and_then(|v| v["timestamp"].as_str().map(str::to_string));
        if let Some(t) = ts.and_then(|t| chrono::DateTime::parse_from_rfc3339(&t).ok()) {
            return Some(t.timestamp());
        }
    }
    None
}

/// The language of Windows' display (first start, no `lang` saved yet): "fr" for French, else "en".
fn windows_lang() -> &'static str {
    #[link(name = "kernel32")]
    extern "system" {
        fn GetUserDefaultUILanguage() -> u16;
    }
    // test: CLAUDE_POKEMON_SNAPSHOT_UILANG=0x0409 (a LANGID) stands for Windows' own
    let id = std::env::var("CLAUDE_POKEMON_SNAPSHOT_UILANG")
        .ok()
        .filter(|_| std::env::var_os("CLAUDE_POKEMON_SNAPSHOT").is_some())
        .and_then(|v| u16::from_str_radix(v.trim_start_matches("0x"), 16).ok())
        // Safety: a plain Win32 call without arguments
        .unwrap_or_else(|| unsafe { GetUserDefaultUILanguage() });
    // primary language (low 10 bits): LANG_FRENCH = 0x0C
    if id & 0x3ff == 0x0c {
        "fr"
    } else {
        "en"
    }
}

pub const fn hex(c: u32) -> Color32 {
    Color32::from_rgb((c >> 16) as u8, (c >> 8) as u8, c as u8)
}

pub mod col {
    use super::hex;
    use eframe::egui::Color32;
    pub const BG: Color32 = hex(0x0c0c0c);
    pub const DIM: Color32 = hex(0x5c6370);
    pub const GREY: Color32 = hex(0x7f8ea3);
    pub const TIME: Color32 = hex(0x595959);
    /// the feed's hours (white: the grey `TIME` was too dim to read; lines of older recordings carry `TIME`, the
    /// feed draws them in this colour too)
    pub const HOUR: Color32 = hex(0xffffff);
    pub const TEXT: Color32 = hex(0xf0f0f0);
    pub const LIGHT: Color32 = hex(0xd7dae0);
    pub const CYAN: Color32 = hex(0x56b6c2);
    pub const GREEN: Color32 = hex(0x98c379);
    pub const YELLOW: Color32 = hex(0xe5c07b);
    pub const RED: Color32 = hex(0xe06c75);
    pub const MAG: Color32 = hex(0xc678dd);
    pub const BLUE: Color32 = hex(0x61afef);
    pub const THINK: Color32 = hex(0xb39ddb);
    pub const RESULT: Color32 = hex(0x8fa3b8);
    pub const GOLD: Color32 = hex(0xffcb05);
    pub const CLAUDE: Color32 = hex(0xff5555);
}

#[derive(Clone)]
pub struct Span {
    pub text: String,
    pub color: Color32,
    pub italic: bool,
}

pub fn span(text: impl Into<String>, color: Color32) -> Span {
    Span { text: text.into(), color, italic: false }
}

pub enum Entry {
    Line(Vec<Span>),
    /// a line saying the agent edited one of its files (memoire.md), with what changed (`Diff`, shown folded
    /// under the line)
    Edit(Vec<Span>, Arc<Diff>),
    /// a screenshot the agent read: RGBA, width, height
    Image(Arc<Vec<u8>>, usize, usize),
}

/// What an edit changed, line by line: ('-', a line removed), ('+', a line added), ('…', unchanged lines left
/// out between two changes). Removed lines come before the added ones of the same place.
pub type Diff = Vec<(char, String)>;

/// Above that many cells (old lines × new lines) the diff gives up looking for common lines in the middle: all
/// old lines removed, all new ones added (an edit of memoire.md is a few dozen lines).
const DIFF_CELLS: usize = 4_000_000;

/// The lines that really changed from `old` to `new` (an Edit's old_string / new_string): common lines at both
/// ends and in the middle (longest common subsequence) are left out, a '…' marks unchanged lines between changes.
pub fn line_diff(old: &str, new: &str) -> Diff {
    let split = |s: &str| -> Vec<String> {
        if s.is_empty() {
            return Vec::new();
        }
        s.split('\n').map(|l| l.strip_suffix('\r').unwrap_or(l).to_string()).collect()
    };
    let (a, b) = (split(old), split(new));
    let mut lo = 0;
    while lo < a.len() && lo < b.len() && a[lo] == b[lo] {
        lo += 1;
    }
    let mut hi = 0;
    while hi < a.len() - lo && hi < b.len() - lo && a[a.len() - 1 - hi] == b[b.len() - 1 - hi] {
        hi += 1;
    }
    let (a, b) = (&a[lo..a.len() - hi], &b[lo..b.len() - hi]);
    // each line of the middle: kept (both sides), removed or added
    #[derive(PartialEq)]
    enum Op {
        Same,
        Del(usize),
        Ins(usize),
    }
    let mut ops: Vec<Op> = Vec::new();
    if (a.len() + 1) * (b.len() + 1) <= DIFF_CELLS {
        // lcs[i][j]: common lines of a[i..] and b[j..]
        let w = b.len() + 1;
        let mut lcs = vec![0u32; (a.len() + 1) * w];
        for i in (0..a.len()).rev() {
            for j in (0..b.len()).rev() {
                lcs[i * w + j] = if a[i] == b[j] { lcs[(i + 1) * w + j + 1] + 1 } else { lcs[(i + 1) * w + j].max(lcs[i * w + j + 1]) };
            }
        }
        let (mut i, mut j) = (0, 0);
        while i < a.len() || j < b.len() {
            if i < a.len() && j < b.len() && a[i] == b[j] {
                ops.push(Op::Same);
                (i, j) = (i + 1, j + 1);
            } else if j < b.len() && (i == a.len() || lcs[i * w + j + 1] >= lcs[(i + 1) * w + j]) {
                ops.push(Op::Ins(j));
                j += 1;
            } else {
                ops.push(Op::Del(i));
                i += 1;
            }
        }
    } else {
        ops.extend((0..a.len()).map(Op::Del));
        ops.extend((0..b.len()).map(Op::Ins));
    }
    // hunk by hunk: its removed lines, then its added ones; a '…' between two hunks
    let mut out: Diff = Vec::new();
    let (mut del, mut ins): (Vec<&String>, Vec<&String>) = (Vec::new(), Vec::new());
    let mut gap = false;
    for op in ops.iter().chain([Op::Same].iter()) {
        match op {
            Op::Del(i) => del.push(&a[*i]),
            Op::Ins(j) => ins.push(&b[*j]),
            Op::Same => {
                flush_hunk(&mut out, &mut del, &mut ins, gap);
                // (this line is unchanged: a next hunk is apart from this one)
                gap = true;
            }
        }
    }
    out
}

/// A hunk of line_diff (if any) into `out`: its removed lines, then its added ones; a '…' before it when `gap`
/// parts it from the one before.
fn flush_hunk(out: &mut Diff, del: &mut Vec<&String>, ins: &mut Vec<&String>, gap: bool) {
    if del.is_empty() && ins.is_empty() {
        return;
    }
    if gap && !out.is_empty() {
        out.push(('…', String::new()));
    }
    out.extend(del.drain(..).map(|l| ('-', l.clone())));
    out.extend(ins.drain(..).map(|l| ('+', l.clone())));
}

/// The note of a feed entry for the game's recording (`Dash.tap` -> the engine's journal, `N` events): a line's
/// spans after the hour (text, colour, italic), an edit's diff as well; a picture: only that there was one (the
/// recording knows which frame it was).
pub fn note_of(e: &Entry) -> Value {
    let spans = |v: &[Span]| -> Vec<Value> {
        v.iter()
            .skip(1)
            .map(|s| {
                let c = s.color;
                json!([s.text, (c.r() as u32) << 16 | (c.g() as u32) << 8 | c.b() as u32, s.italic as u8])
            })
            .collect()
    };
    match e {
        Entry::Line(v) => json!({"k": "l", "s": spans(v)}),
        Entry::Edit(v, d) => json!({"k": "l", "s": spans(v), "d": d.iter().map(|(k, t)| json!([k.to_string(), t])).collect::<Vec<_>>()}),
        Entry::Image(..) => json!({"k": "img"}),
    }
}

/// The diff a recording's note carries ("d": [["-", line], ["+", line], ["…", ""]...]); None for an older note.
pub fn diff_of_note(note: &Value) -> Option<Diff> {
    let d = note["d"].as_array()?;
    Some(d.iter().filter_map(|x| Some((x[0].as_str()?.chars().next()?, x[1].as_str().unwrap_or("").to_string()))).collect())
}

/// Colour names used by the feed (as in the old dashboard).
pub fn colour(name: &str) -> Color32 {
    match name {
        "dim" => hex(0x808080),
        "cyan" => col::CYAN,
        "green" => col::GREEN,
        "yellow" => col::YELLOW,
        "red" => col::RED,
        "mag" => col::MAG,
        "blue" => col::BLUE,
        "think" => col::THINK,
        "result" => col::RESULT,
        "user" => col::GOLD,
        _ => col::TEXT,
    }
}

#[derive(Default, Clone)]
pub struct Run {
    pub model: String,
    pub effort: String,
    pub order: String,
    pub t0: Option<Instant>,
    pub input: u64,
    pub cache_r: u64,
    pub cache_w: u64,
    pub out: u64,
    pub out_msg: u64,
    pub turns: u64,
    pub tools: u64,
    pub ctx: u64,
    pub ctx_max: u64,
    /// the step's `./g` calls (their tool ids) and how many came back without an error: an auto step where none
    /// did played nothing (see worker `count_auto_failure`)
    pub g_calls: Vec<String>,
    pub g_ok: u64,
}

#[derive(Clone)]
pub struct Last {
    pub ok: bool,
    pub cost: f64,
    pub seconds: f64,
    pub result: String,
    pub ctx_max: u64,
    pub new: u64,
    pub out: u64,
    pub tools: u64,
}

#[derive(Default)]
pub struct Dash {
    pub seq: u64,
    pub lines: VecDeque<(u64, Entry)>,
    pub partial: Option<(Vec<Span>, &'static str)>,
    pub run: Option<Run>,
    pub last: Option<Last>,
    pub game: Value,
    pub game_err: String,
    pub note: String,
    pub fps_text: String,
    /// every finished feed entry also goes there (the game's recording), unless `tap_on` is false (a replay)
    pub tap: Option<std::sync::mpsc::Sender<Value>>,
    pub tap_on: bool,
}

pub type Shared = Arc<Mutex<Dash>>;

/// The text with its first letter in upper case.
pub fn capital(s: &str) -> String {
    let mut c = s.chars();
    match c.next() {
        Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
        None => String::new(),
    }
}

fn now_hms() -> String {
    chrono::Local::now().format("%H:%M:%S ").to_string()
}

fn prefix(mark: &str, c: &str) -> Vec<Span> {
    vec![span(now_hms(), col::HOUR), span(format!("{mark} "), colour(c))]
}

impl Dash {
    fn push(&mut self, e: Entry) {
        if let (true, Some(tx)) = (self.tap_on, &self.tap) {
            let _ = tx.send(note_of(&e));
        }
        self.seq += 1;
        self.lines.push_back((self.seq, e));
        while self.lines.len() > MAX_LINES {
            self.lines.pop_front();
        }
    }

    /// The feed emptied (a replay's jump: it is filled again with the notes before the new moment).
    pub fn clear_feed(&mut self) {
        self.lines.clear();
        self.partial = None;
    }

    pub fn add(&mut self, mark: &str, text: &str, c: &str) {
        self.close_partial();
        let mut v = prefix(mark, c);
        // the program's own lines start with a capital (not the agent's commands, nor what the game answers)
        let own = matches!(mark, "◘" | "×" | "►" | "■" | "?" | "»" | "★") || (mark == "♦" && c == "user");
        let text = text.trim();
        let text = if own { capital(text) } else { text.to_string() };
        v.push(Span { text, color: colour(c), italic: c == "think" });
        self.push(Entry::Line(v));
    }

    pub fn add_spans(&mut self, mark: &str, c: &str, spans: Vec<Span>) {
        self.close_partial();
        let mut v = prefix(mark, c);
        v.extend(spans);
        self.push(Entry::Line(v));
    }

    /// A line about an edit of the agent's file, with what changed (folded under the line in the feed).
    pub fn add_edit(&mut self, mark: &str, c: &str, spans: Vec<Span>, diff: Diff) {
        self.close_partial();
        let mut v = prefix(mark, c);
        v.extend(spans);
        self.push(Entry::Edit(v, Arc::new(diff)));
    }

    /// A line of a recording played again: its own hour, its spans as they were (and an edit's diff).
    pub fn add_replayed(&mut self, epoch_ms: i64, spans: Vec<Span>, diff: Option<Diff>) {
        self.close_partial();
        let hour = chrono::DateTime::from_timestamp_millis(epoch_ms)
            .map(|d| d.with_timezone(&chrono::Local).format("%H:%M:%S ").to_string())
            .unwrap_or_else(now_hms);
        let mut v = vec![span(hour, col::HOUR)];
        v.extend(spans);
        self.push(match diff {
            Some(d) => Entry::Edit(v, Arc::new(d)),
            None => Entry::Line(v),
        });
    }

    pub fn add_image(&mut self, rgba: Vec<u8>, w: usize, h: usize) {
        self.close_partial();
        self.push(Entry::Image(Arc::new(rgba), w, h));
    }

    /// Text streamed token by token (the agent's text or thinking summary).
    pub fn stream(&mut self, text: &str, c: &'static str) {
        if matches!(&self.partial, Some((_, pc)) if *pc != c) {
            self.close_partial();
        }
        for (i, piece) in text.split('\n').enumerate() {
            if i > 0 {
                self.close_partial();
            }
            if self.partial.is_none() {
                self.partial = Some((prefix(if c == "think" { "~" } else { "»" }, c), c));
            }
            if let Some((v, _)) = &mut self.partial {
                v.push(Span { text: piece.to_string(), color: colour(c), italic: c == "think" });
            }
        }
    }

    pub fn close_partial(&mut self) {
        if let Some((v, _)) = self.partial.take() {
            let body: String = v.iter().skip(2).map(|s| s.text.as_str()).collect();
            if !body.trim().is_empty() {
                self.push(Entry::Line(v));
            }
        }
    }
}

// --- settings (runtime\watch-state.json, same file as the old dashboard) ---------------------------

pub struct Settings(pub Value);

impl Settings {
    pub fn load() -> Settings {
        let path = crate::sys::runtime().join("watch-state.json");
        let mut v: Value = std::fs::read_to_string(path).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(json!({}));
        if !v.is_object() {
            v = json!({});
        }
        let o = v.as_object_mut().unwrap();
        o.entry("model").or_insert(json!("auto"));
        o.entry("effort").or_insert(json!("auto"));
        // 1.2.7: "auto" model and effort became the default; once, a setting left at the old default takes it
        if !o.contains_key("auto_tune") {
            if o.get("model").and_then(|m| m.as_str()) == Some("opus") && o.get("effort").and_then(|e| e.as_str()) == Some("medium") {
                o.insert("model".into(), json!("auto"));
                o.insert("effort".into(), json!("auto"));
            }
            o.insert("auto_tune".into(), json!(true));
        }
        o.entry("auto").or_insert(json!(false));
        // speed of Claude's commands, 1..5 (1 = real speed all the time); the old on/off "turbo" meant x3
        if !o.contains_key("speed") {
            let fast = o.get("turbo").and_then(|t| t.as_bool()).unwrap_or(false);
            o.insert("speed".into(), json!(if fast { 3 } else { 1 }));
        }
        o.remove("turbo");
        // the window's language and the Partie panel's (names, places, moves): Windows' own at the first start
        let first = !o.contains_key("lang");
        o.entry("lang").or_insert_with(|| json!(windows_lang()));
        set_ui_lang(o["lang"].as_str().unwrap_or("fr"));
        o.entry("font").or_insert(json!("")); // text font file ("" = Cascadia Mono), F12
        o.entry("font_index").or_insert(json!(0));
        o.entry("font_size").or_insert(json!(14.0));
        o.entry("explain").or_insert(json!("off")); // explanations under the feed lines: off, fr, en
        o.entry("map_raw").or_insert(json!(false));
        o.entry("screen_size").or_insert(json!("normal")); // the boxes' places: normal, grand, perso (`layout`)
        o.entry("translate").or_insert(json!(true)); // hover bubble: Claude's lines in the panel's language (models\)
        o.entry("look").or_insert(json!("net")); // the screen's display filter (F6): ui/looks.rs LOOKS
        o.entry("hd3d").or_insert(json!(true)); // a DS's 3D graphics in high resolution
        o.entry("smooth").or_insert(json!(0)); // pictures a second made between the game's own: 0 (none), 60, 120
        o.entry("layout").or_insert(Value::Null); // the owner's own layout (ui/layout.rs), null = none
        o.entry("hidden").or_insert(json!([])); // the boxes hidden
        o.entry("ds_screens").or_insert(json!("both")); // a DS's screens: both (one box), split, top, bottom
        o.entry("volume").or_insert(json!(0)); // game sound 0..100, 0 = silent (header slider, F7)
        o.entry("pad_resume_s").or_insert(json!(30)); // controller left alone that long: the agent resumes (0 = never) // map panel: the ./g map text instead of the drawing
        o.entry("spend").or_insert(json!({}));
        o.entry("total").or_insert(json!({"cost": 0.0, "steps": 0, "seconds": 0}));
        // per game ("total partie"); the steps before this version are found once from watch.log
        let backfilled = !o.contains_key("totals");
        if backfilled {
            o.insert("totals".into(), backfill_totals());
        }
        o.entry("price_k").or_insert(json!({}));
        let s = Settings(v);
        if first || backfilled {
            s.save(); // (the language found at the first start stays, whatever Windows says later)
        }
        s
    }

    pub fn save(&self) {
        let path = crate::sys::runtime().join("watch-state.json");
        let _ = std::fs::write(path, serde_json::to_string_pretty(&self.0).unwrap_or_default());
    }

    pub fn str(&self, k: &str) -> String {
        self.0[k].as_str().unwrap_or_default().to_string()
    }

    pub fn flag(&self, k: &str) -> bool {
        self.0[k].as_bool().unwrap_or(false)
    }

    pub fn set(&mut self, k: &str, v: Value) {
        if k == "lang" {
            set_ui_lang(v.as_str().unwrap_or("fr"));
        }
        self.0[k] = v;
        self.save();
    }
}

// --- formatting ----------------------------------------------------------------------------------

pub fn fmt_n(n: u64) -> String {
    if n >= 10000 {
        format!("{:.1} k", n as f64 / 1000.0)
    } else {
        let s = n.to_string();
        let mut out = String::new();
        for (i, ch) in s.chars().enumerate() {
            if i > 0 && (s.len() - i) % 3 == 0 {
                out.push(if en() { ',' } else { ' ' });
            }
            out.push(ch);
        }
        out
    }
}

pub fn fmt_t(s: f64) -> String {
    let s = s.max(0.0) as u64;
    if s >= 3600 {
        format!("{}:{:02}:{:02}", s / 3600, s % 3600 / 60, s % 60)
    } else {
        format!("{}:{:02}", s / 60, s % 60)
    }
}

pub fn money(x: f64, currency: &str) -> String {
    let sign = match currency {
        "EUR" => "€",
        "USD" => "$",
        c => c,
    };
    if en() {
        return if sign.chars().count() == 1 { format!("{sign}{x:.2}") } else { format!("{x:.2} {sign}") };
    }
    format!("{x:.2}").replace('.', ",") + " " + sign
}

/// A price in dollars: "0.42 $", "$0.42" in English.
pub fn dollars(x: f64) -> String {
    if en() {
        format!("${x:.2}")
    } else {
        format!("{x:.2} $")
    }
}

pub fn epoch() -> f64 {
    SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}
