//! Fonts of the window: the text font (feed, panels; chosen in the F12 menu, from the program's `fonts\` folder
//! or among the fixed-width fonts installed on the PC) and its size; Segoe UI for the cards and menus.

use crate::sys;
use eframe::egui::{self, FontFamily, FontId};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Arc;

pub const BASE_SIZE: f32 = 14.0;
static SIZE_BITS: AtomicU32 = AtomicU32::new(0x4160_0000); // 14.0

/// The text size chosen by the owner (the window was designed at 14).
pub fn size() -> f32 {
    f32::from_bits(SIZE_BITS.load(Ordering::Relaxed))
}

pub fn set_size(s: f32) {
    SIZE_BITS.store(s.clamp(9.0, 32.0).to_bits(), Ordering::Relaxed);
}

/// A size of the original design, scaled to the chosen text size.
pub fn px(design: f32) -> f32 {
    (design * size() / BASE_SIZE).round()
}

/// The text font at a size of the original design.
pub fn mono(design: f32) -> FontId {
    FontId::new(px(design), FontFamily::Monospace)
}

/// A small button's word with a capital first letter ("grand" → "Grand"); a sign stays as it is.
pub fn capital(word: &str) -> String {
    let mut c = word.chars();
    c.next().map(|f| f.to_uppercase().chain(c).collect()).unwrap_or_default()
}

/// The middle of a small button's word, from the top of its line: its capitals' (`caps`, their ink) for a word in
/// letters, so that a row of buttons stands on one line whatever their letters ("perso", its p hanging, was drawn
/// higher than "normal"); a sign's or a Japanese word's own ink.
pub fn word_middle(word: &str, ink: egui::Rect, caps: egui::Rect) -> f32 {
    let letters = word.chars().any(|c| c.is_alphanumeric() && c < '\u{250}');
    if letters || !ink.is_positive() { caps.center().y } else { ink.center().y }
}

pub fn dir() -> PathBuf {
    let d = sys::root().join("fonts");
    let _ = std::fs::create_dir_all(&d);
    d
}

#[derive(Clone)]
pub struct Choice {
    pub name: String,
    pub path: PathBuf,
    pub index: u32,
    pub user: bool,
    /// the name written in this very font (F12 menu)
    pub preview: Option<Arc<Preview>>,
}

/// A line of text drawn in one font: white with coverage as alpha (tinted when shown).
pub struct Preview {
    pub rgba: Vec<u8>,
    pub size: [usize; 2],
}

/// Height in pixels of the drawn previews (shown smaller: sharp on high-DPI screens too).
pub const PREVIEW_PX: f32 = 40.0;

/// `text` drawn with the font at `path` (face `index`); None when the font cannot be read.
pub fn preview(path: &Path, index: u32, text: &str) -> Option<Arc<Preview>> {
    use ab_glyph::{point, Font, FontRef, PxScale, ScaleFont};
    let data = std::fs::read(path).ok()?;
    let font = FontRef::try_from_slice_and_index(&data, index).ok()?;
    let scale = PxScale::from(PREVIEW_PX);
    let sf = font.as_scaled(scale);
    let mut x = 1.0;
    let mut last = None;
    let mut glyphs = Vec::new();
    for c in text.chars() {
        let id = sf.glyph_id(c);
        if let Some(prev) = last {
            x += sf.kern(prev, id);
        }
        glyphs.push(id.with_scale_and_position(scale, point(x, sf.ascent() + 1.0)));
        x += sf.h_advance(id);
        last = Some(id);
    }
    let (w, h) = ((x.ceil() as usize + 2).min(2400), (sf.ascent() - sf.descent()).ceil() as usize + 3);
    let mut cov = vec![0f32; w * h];
    for g in glyphs {
        let Some(o) = font.outline_glyph(g) else { continue };
        let b = o.px_bounds();
        o.draw(|gx, gy, v| {
            let (px, py) = (gx as i32 + b.min.x as i32, gy as i32 + b.min.y as i32);
            if px >= 0 && py >= 0 && (px as usize) < w && (py as usize) < h {
                let i = py as usize * w + px as usize;
                cov[i] = (cov[i] + v).min(1.0);
            }
        });
    }
    let rgba = cov.iter().flat_map(|a| [255, 255, 255, (a * 255.0) as u8]).collect();
    Some(Arc::new(Preview { rgba, size: [w, h] }))
}

/// The default text font (Cascadia Mono, else Consolas).
pub fn default_font() -> Option<PathBuf> {
    ["CascadiaMono.ttf", "consola.ttf"].iter().map(|f| fonts_dir().join(f)).find(|p| p.is_file())
}

/// The PC's fonts folder (%WINDIR%\Fonts).
fn fonts_dir() -> PathBuf {
    std::env::var_os("WINDIR").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("C:\\Windows")).join("Fonts")
}

fn name_of(face: &ttf_parser::Face) -> Option<String> {
    let mut best: Option<(u8, String)> = None;
    for n in face.names() {
        let rank = match n.name_id {
            ttf_parser::name_id::TYPOGRAPHIC_FAMILY => 2,
            ttf_parser::name_id::FAMILY => 1,
            _ => continue,
        } * 2
            + u8::from(n.language_id == 0x409);
        if let Some(s) = n.to_string().filter(|s| !s.trim().is_empty()) {
            if best.as_ref().is_none_or(|(r, _)| rank > *r) {
                best = Some((rank, s));
            }
        }
    }
    best.map(|(_, s)| s)
}

/// Every character the same width (the terminal kind): the flag in the font, or measured.
fn fixed_width(face: &ttf_parser::Face) -> bool {
    if face.is_monospaced() {
        return true;
    }
    let w: Vec<Option<u16>> = ['i', 'm', 'W', '0', '.', 'é'].iter().map(|c| face.glyph_index(*c).and_then(|g| face.glyph_hor_advance(g))).collect();
    w.iter().all(|x| x.is_some() && *x == w[0])
}

fn faces(path: &Path, user: bool, out: &mut Vec<Choice>) {
    let Ok(data) = std::fs::read(path) else { return };
    let n = ttf_parser::fonts_in_collection(&data).unwrap_or(1);
    for index in 0..n {
        let Ok(face) = ttf_parser::Face::parse(&data, index) else { continue };
        // French text needs these; one regular face per family
        if face.glyph_index('é').is_none() || face.glyph_index('a').is_none() || face.is_italic() || face.is_bold() {
            continue;
        }
        let weight = face.weight().to_number();
        if !(350..=450).contains(&weight) || (!user && !fixed_width(&face)) {
            continue;
        }
        let Some(name) = name_of(&face) else { continue };
        if out.iter().any(|c| c.name == name && c.user == user) {
            continue;
        }
        out.push(Choice { name, path: path.to_path_buf(), index, user, preview: None });
    }
}

/// The program's fonts folder (any font), then the PC's fixed-width fonts, by name.
pub fn scan() -> Vec<Choice> {
    let font_file = |p: &Path| p.extension().and_then(|e| e.to_str()).is_some_and(|e| ["ttf", "otf", "ttc", "otc"].contains(&e.to_lowercase().as_str()));
    let list = |d: &Path| -> Vec<PathBuf> {
        std::fs::read_dir(d).map(|r| r.flatten().map(|e| e.path()).filter(|p| font_file(p)).collect()).unwrap_or_default()
    };
    let mut user = Vec::new();
    for p in list(&dir()) {
        faces(&p, true, &mut user);
    }
    let mut system = Vec::new();
    let mut dirs = vec![fonts_dir()];
    if let Some(local) = std::env::var_os("LOCALAPPDATA") {
        dirs.push(Path::new(&local).join("Microsoft\\Windows\\Fonts"));
    }
    for d in dirs {
        for p in list(&d) {
            faces(&p, false, &mut system);
        }
    }
    user.sort_by_key(|c| c.name.to_lowercase());
    system.sort_by_key(|c| c.name.to_lowercase());
    user.extend(system);
    for c in user.iter_mut() {
        c.preview = preview(&c.path, c.index, &c.name);
    }
    user
}

/// How far down (in em) to move a text font's glyphs so the words sit in the middle of their line box. egui
/// puts the whole line gap under the text, and fonts leave little room above the capitals (Consolas: 0.10 em
/// above, 0.43 em under the baseline), so a selection or a highlighted row looked shifted down. Centres the
/// span from the capitals' top to half the descenders.
fn centre_shift(data: &[u8], index: u32) -> f32 {
    let Ok(face) = ttf_parser::Face::parse(data, index) else { return 0.0 };
    let (asc, desc, gap) = (face.ascender() as f32, face.descender() as f32, face.line_gap() as f32);
    let em = face.units_per_em() as f32;
    if asc - desc <= 0.0 || em <= 0.0 {
        return 0.0;
    }
    let ink_bottom = |c: char| face.glyph_index(c).and_then(|g| face.glyph_bounding_box(g)).map(|b| b.y_min as f32);
    let cap = face.capital_height().map(|c| c as f32).filter(|c| *c > 0.0)
        .or_else(|| face.glyph_index('H').and_then(|g| face.glyph_bounding_box(g)).map(|b| b.y_max as f32))
        .unwrap_or(asc * 0.7);
    let deep = ['g', 'p', 'y'].into_iter().filter_map(ink_bottom).fold(0.0_f32, f32::min).max(desc);
    let above = asc - cap; // row top to the capitals
    let below = gap - desc + deep * 0.5; // half the descenders to the row bottom (deep <= 0)
    ((below - above) / 2.0 / em).clamp(0.0, 0.25)
}

/// egui's `y_offset_factor` (a share of ascender - descender) moving a font's glyphs `em` em down.
fn offset_factor(data: &[u8], index: u32, em: f32) -> f32 {
    let Ok(face) = ttf_parser::Face::parse(data, index) else { return 0.0 };
    let height = face.ascender() as f32 - face.descender() as f32;
    if height <= 0.0 { 0.0 } else { em * face.units_per_em() as f32 / height }
}

/// Installs the fonts: `text` = the chosen text font (path, face index), or Cascadia Mono / Consolas.
pub fn install(ctx: &egui::Context, text: Option<(&Path, u32)>) -> String {
    let win = fonts_dir();
    let load = |files: &[&str]| files.iter().find_map(|f| std::fs::read(win.join(f)).ok());
    let mut fonts = egui::FontDefinitions::default();
    let chosen = text.and_then(|(p, i)| {
        let d = std::fs::read(p).ok()?;
        ttf_parser::Face::parse(&d, i).ok()?;
        Some((d, i))
    });
    let used = if chosen.is_some() { text.map(|(p, _)| p.display().to_string()).unwrap_or_default() } else { String::new() };
    let mono = chosen.or_else(|| load(&["CascadiaMono.ttf", "consola.ttf"]).map(|d| (d, 0)));
    // the text font's words centred in their rows; its fallback font moved as much, to stay on its baseline
    let shift_em = mono.as_ref().map(|(d, i)| centre_shift(d, *i)).unwrap_or(0.0);
    let mut add = |name: &str, data: Option<(Vec<u8>, u32)>| {
        if let Some((d, index)) = data {
            let factor = if name.starts_with("mono") { offset_factor(&d, index, shift_em) } else { 0.0 };
            let mut fd = egui::FontData::from_owned(d);
            fd.index = index;
            fd.tweak.y_offset_factor = factor;
            fonts.font_data.insert(name.into(), Arc::new(fd));
            true
        } else {
            false
        }
    };
    let has_mono = add("mono", mono);
    let has_ui = add("ui", load(&["segoeui.ttf"]).map(|d| (d, 0)));
    let has_bold = add("ui-bold", load(&["segoeuib.ttf"]).map(|d| (d, 0)));
    let has_sym = add("symbols", load(&["seguisym.ttf"]).map(|d| (d, 0)));
    // the default text font after the chosen one: characters it lacks (box drawing, accents) still show
    let has_mono2 = text.is_some() && add("mono-default", load(&["CascadiaMono.ttf", "consola.ttf"]).map(|d| (d, 0)));
    // Japanese (the Green ROM's names, the JP panel): last in every chain
    let has_cjk = add("cjk", load(&["YuGothM.ttc", "meiryo.ttc", "msgothic.ttc"]).map(|d| (d, 0)));
    let fam = fonts.families.clone();
    let chain = |first: &[&str], base: &[String]| {
        let mut v: Vec<String> = first.iter().map(|s| s.to_string()).collect();
        if has_sym {
            v.push("symbols".into());
        }
        v.extend(base.iter().cloned());
        if has_cjk {
            v.push("cjk".into());
        }
        v
    };
    let mono_base = fam.get(&FontFamily::Monospace).cloned().unwrap_or_default();
    let prop_base = fam.get(&FontFamily::Proportional).cloned().unwrap_or_default();
    let mut mono_first = vec![];
    if has_mono {
        mono_first.push("mono");
    }
    if has_mono2 {
        mono_first.push("mono-default");
    }
    fonts.families.insert(FontFamily::Monospace, chain(&mono_first, &mono_base));
    fonts.families.insert(FontFamily::Proportional, chain(if has_ui { &["ui"] } else { &[] }, &prop_base));
    fonts.families.insert(FontFamily::Name("bold".into()), chain(&[if has_bold { "ui-bold" } else { "ui" }], &prop_base));
    ctx.set_fonts(fonts);
    used
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn capitals() {
        assert_eq!(["normal", "écran", "EN", "×", ""].map(capital), ["Normal", "Écran", "EN", "×", ""]);
    }

    #[test]
    fn words_of_a_row_stand_on_one_line() {
        let ink = |top: f32, bottom: f32| egui::Rect::from_min_max(egui::pos2(0.0, top), egui::pos2(20.0, bottom));
        let caps = ink(4.0, 14.0);
        // ("perso" hangs lower, "normal" does not, "É" is higher: the same line for all)
        for (word, i) in [("perso", ink(7.0, 17.0)), ("normal", ink(4.0, 14.0)), ("Équipe", ink(1.0, 17.0)), ("x2", ink(5.0, 14.0))] {
            assert_eq!(word_middle(word, i, caps), 9.0, "{word}");
        }
        assert_eq!(word_middle("▶", ink(6.0, 16.0), caps), 11.0);
        assert_eq!(word_middle("にほんご", ink(3.0, 17.0), caps), 10.0);
        assert_eq!(word_middle(" ", egui::Rect::NOTHING, caps), 9.0);
    }
}
