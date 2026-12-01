//! Translation of what Claude writes (hover bubble of the feed): Opus-MT "tc-big" models (Helsinki-NLP, the
//! best of that family for French and English), run here on the CPU by candle, a machine-learning library in
//! plain Rust: no Python, no service, nothing leaves the PC.
//!
//! models\opus-mt-tc-big-en-fr\ and models\opus-mt-tc-big-fr-en\ each hold model.safetensors, source.spm,
//! target.spm and vocab.json (as downloaded from huggingface.co/Helsinki-NLP). A model is loaded the first time
//! its direction is needed (about 1 GB of memory each) by one background thread, which translates the texts
//! asked for one after the other; `lookup` answers at once from what is already translated.

use crate::spm;
use crate::sys;
use candle_core::{DType, Device, Tensor};
use candle_nn::VarBuilder;
use candle_transformers::models::marian;
use eframe::egui;
use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::{Condvar, Mutex, OnceLock};
use tokenizers::Tokenizer;

pub enum Lookup {
    /// the text in the other language
    Ready(String),
    /// being translated (the window is repainted when it is)
    Pending,
    /// no translation: why (models missing...)
    Unavailable(String),
}

struct Engine {
    model: marian::MTModel,
    config: marian::Config,
    enc: Tokenizer,
    dec: Tokenizer,
    /// the language it writes ("fr" / "en"): the game's own names are put back in that language
    to: &'static str,
}

// --- the game's own words ---------------------------------------------------------------------------------
//
// A translation model renders "Mach Punch" as "poinçon de Mach" and loses the accents of a French name left in
// an English sentence. So each Pokémon, move, item, ability and type named in a sentence is swapped for a mark
// the model carries over untouched ("T3T": checked on both models), and the mark for the official name in the
// other language (data\gen3\*.json, the names of the games themselves) once the sentence is translated.

struct Term {
    /// lower case, as searched in the text
    from: String,
    /// the official name in the other language, in capitals as the tables give it
    to: String,
    /// a Pokémon's name: not an everyday word, so it is taken at the start of a sentence too
    species: bool,
}

/// first word (lower case) -> the terms starting with it, longest first
type Glossary = HashMap<String, Vec<Term>>;

fn glossary(to: &str) -> &'static Glossary {
    static G: OnceLock<[Glossary; 2]> = OnceLock::new();
    let both = G.get_or_init(|| {
        let mut out = [Glossary::new(), Glossary::new()]; // [English -> French, French -> English]
        for kind in ["species", "moves", "items", "abilities", "types"] {
            add_terms(&mut out, kind);
        }
        for g in out.iter_mut() {
            for list in g.values_mut() {
                list.sort_by_key(|t| std::cmp::Reverse(t.from.len()));
            }
        }
        out
    });
    &both[if to == "fr" { 0 } else { 1 }]
}

/// The names of one table (data\gen3\<kind>.json) put in both glossaries ([English -> French, French -> English]).
fn add_terms(out: &mut [Glossary; 2], kind: &str) {
    let Ok(text) = std::fs::read_to_string(sys::root().join("data").join("gen3").join(format!("{kind}.json"))) else { return };
    let Ok(list) = serde_json::from_str::<serde_json::Value>(&text) else { return };
    for e in list.as_array().into_iter().flatten() {
        let (Some(en), Some(fr)) = (e["localised_names"]["E"].as_str(), e["localised_names"]["F"].as_str()) else { continue };
        let ok = |s: &str| s.chars().filter(|c| c.is_alphabetic()).count() >= 3 && !s.contains('?');
        if !ok(en) || !ok(fr) {
            continue;
        }
        for (k, (a, b)) in [(en, fr), (fr, en)].into_iter().enumerate() {
            let from: String = a.chars().map(fold).collect();
            let first = from.split(' ').next().unwrap_or("").to_string();
            let list = out[k].entry(first).or_default();
            if !list.iter().any(|t| t.from == from) {
                list.push(Term { from, to: b.to_string(), species: kind == "species" });
            }
        }
    }
}

/// "CHAPIGNON" -> "Chapignon", "VIVE-ATTAQUE" -> "Vive-Attaque", "POKé BALL" -> "Poké Ball"; a name with a figure
/// (CT01) or asked in capitals stays as it is.
fn written(name: &str, capitals: bool) -> String {
    if capitals || name.chars().any(|c| c.is_ascii_digit()) {
        return name.to_string();
    }
    let mut out = String::new();
    let mut start = true;
    for c in name.chars() {
        if start {
            out.extend(c.to_uppercase());
        } else {
            out.extend(c.to_lowercase());
        }
        start = !c.is_alphabetic() && c != '\'' && c != '’';
    }
    out
}

/// A letter as the tables are searched: lower case, without its accent (the Gen 3 tables write HELEDELLE, Claude
/// writes Hélédelle).
fn fold(c: char) -> char {
    match c.to_lowercase().next().unwrap_or(c) {
        'é' | 'è' | 'ê' | 'ë' => 'e',
        'à' | 'â' | 'ä' => 'a',
        'î' | 'ï' => 'i',
        'ô' | 'ö' => 'o',
        'ù' | 'û' | 'ü' => 'u',
        'ç' => 'c',
        '’' => '\'',
        l => l,
    }
}

/// The sentence with its game terms swapped for marks (T1T, T2T…), and the names the marks stand for.
fn protect(sentence: &str, to: &str) -> (String, Vec<String>) {
    let g = glossary(to);
    let chars: Vec<char> = sentence.chars().collect();
    let folded: Vec<char> = chars.iter().map(|c| fold(*c)).collect();
    let (mut out, mut names) = (String::new(), Vec::new());
    let mut i = 0;
    while i < chars.len() {
        let hit = if chars[i].is_uppercase() && (i == 0 || !chars[i - 1].is_alphanumeric()) {
            term_at(g, &chars, &folded, i)
        } else {
            None
        };
        match hit {
            Some((end, name)) => {
                names.push(name);
                out += &format!("T{}T", names.len());
                i = end;
            }
            None => {
                out.push(chars[i]);
                i += 1;
            }
        }
    }
    (out, names)
}

/// The game term starting at `i` (a capital after no letter or figure): where it ends and the name to put back for
/// it, or None.
fn term_at(g: &Glossary, chars: &[char], folded: &[char], i: usize) -> Option<(usize, String)> {
    // the first word, as the tables cut it (up to a space), with and without what may follow it
    let word: String = folded[i..].iter().take_while(|c| !c.is_whitespace()).collect();
    let bare = word.trim_end_matches(|c: char| !c.is_alphanumeric());
    let keys = [word.as_str(), bare, bare.trim_end_matches("'s"), bare.split(['\'', '-', ',', ';', ':']).next().unwrap_or("")];
    for (n, key) in keys.iter().enumerate() {
        if keys[..n].contains(key) {
            continue;
        }
        for t in g.get(*key).into_iter().flatten() {
            let len = t.from.chars().count();
            let end = i + len;
            if end > chars.len() || !t.from.chars().eq(folded[i..end].iter().copied()) || chars.get(end).is_some_and(|c| c.is_alphanumeric()) {
                continue;
            }
            let letters = || chars[i..end].iter().filter(|c| c.is_alphabetic());
            let capitals = letters().count() > 1 && letters().all(|c| c.is_uppercase());
            // an everyday word that only starts the sentence ("Cut the tree", "Rest now") is left alone
            if i == 0 && !t.species && !capitals && !t.from.contains(' ') {
                continue;
            }
            return Some((end, written(&t.to, capitals)));
        }
    }
    None
}

/// The translated sentence with its marks turned back into names; None when the model lost or changed a mark.
fn restore(translated: &str, names: &[String]) -> Option<String> {
    let mut out = translated.to_string();
    for (k, name) in names.iter().enumerate().rev() {
        let mark = format!("T{}T", k + 1);
        if !out.contains(&mark) {
            return None;
        }
        out = out.replace(&mark, name);
    }
    Some(out)
}

#[derive(Default)]
struct State {
    done: HashMap<(String, &'static str), String>,
    asked: HashSet<(String, &'static str)>,
    queue: VecDeque<(String, &'static str)>,
    error: Option<String>,
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
    ctx: Mutex<Option<egui::Context>>,
}

fn shared() -> &'static Shared {
    static S: OnceLock<Shared> = OnceLock::new();
    S.get_or_init(|| {
        std::thread::spawn(worker);
        // what was translated before (runtime\traductions\): never computed twice
        let mut state = State::default();
        for to in ["fr", "en"] {
            read_kept(&mut state, to);
        }
        Shared { state: Mutex::new(state), wake: Condvar::new(), ctx: Mutex::new(None) }
    })
}

/// What was translated into `to` before (kept(to)), put back in the state.
fn read_kept(state: &mut State, to: &'static str) {
    let Ok(text) = std::fs::read_to_string(kept(to)) else { return };
    for line in text.lines() {
        if let Ok(serde_json::Value::Array(pair)) = serde_json::from_str(line) {
            if let (Some(from), Some(done)) = (pair.first().and_then(|v| v.as_str()), pair.get(1).and_then(|v| v.as_str())) {
                state.done.insert((from.to_string(), to), done.to_string());
            }
        }
    }
}

/// runtime\traductions\vers-fr.jsonl / vers-en.jsonl: one line per text, ["original", "translation"]. The
/// number in the name changes with the way of translating (what an older way gave is not read again).
fn kept(to: &str) -> std::path::PathBuf {
    let dir = sys::runtime().join("traductions");
    let _ = std::fs::create_dir_all(&dir);
    dir.join(format!("vers-{to}-2.jsonl"))
}

fn keep(text: &str, to: &str, done: &str) {
    use std::io::Write;
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(kept(to)) {
        let _ = writeln!(f, "{}", serde_json::json!([text, done]));
    }
}

/// The models' folder of one direction ("en-fr", "fr-en").
fn folder(pair: &str) -> std::path::PathBuf {
    sys::root().join("models").join(format!("opus-mt-tc-big-{pair}"))
}

/// Both directions are there (the "traduction" toggle is only shown then); looked at again every 5 s.
pub fn available() -> bool {
    static SEEN: Mutex<Option<(std::time::Instant, bool)>> = Mutex::new(None);
    let mut seen = SEEN.lock().unwrap();
    match *seen {
        Some((t, yes)) if t.elapsed().as_secs() < 5 => yes,
        _ => {
            let yes = ["en-fr", "fr-en"].iter().all(|p| folder(p).join("model.safetensors").is_file());
            *seen = Some((std::time::Instant::now(), yes));
            yes
        }
    }
}

/// "fr", "en" or "" (too short, or neither): by the small words each language uses all the time.
pub fn language(text: &str) -> &'static str {
    const FR: [&str; 34] = [
        "le", "la", "les", "des", "un", "une", "je", "est", "et", "pour", "dans", "que", "qui", "pas", "sur", "au", "du", "vers", "avec", "mais", "ce", "cette", "il",
        "vais", "suis", "mon", "ma", "ne", "en", "puis", "donc", "aux", "ou", "plus",
    ];
    const EN: [&str; 34] = [
        "the", "is", "and", "to", "of", "in", "that", "it", "for", "with", "on", "this", "be", "at", "my", "now", "so", "let", "i", "i'm", "need", "then", "have", "should",
        "will", "from", "not", "me", "first", "can", "a", "which", "are", "was",
    ];
    let (mut fr, mut en, mut n) = (0, 0, 0);
    for w in text.split(|c: char| !(c.is_alphabetic() || c == '\'' || c == '’')).filter(|w| !w.is_empty()) {
        let w = w.to_lowercase();
        n += 1;
        fr += FR.contains(&w.as_str()) as u32 + w.chars().any(|c| "éèêàùçîôû".contains(c)) as u32;
        en += EN.contains(&w.as_str()) as u32;
    }
    if n < 3 || fr == en {
        ""
    } else if fr > en {
        "fr"
    } else {
        "en"
    }
}

/// The text in `to` ("fr" / "en") when it is written in the other of the two; None when there is nothing to
/// translate (already in that language, too short, another language).
pub fn lookup(ctx: &egui::Context, text: &str, to: &str) -> Option<Lookup> {
    let to: &'static str = match (language(text), to) {
        ("en", "fr") => "fr",
        ("fr", "en") => "en",
        _ => return None,
    };
    let s = shared();
    let mut st = s.state.lock().unwrap();
    let key = (text.to_string(), to);
    if let Some(t) = st.done.get(&key) {
        return Some(Lookup::Ready(t.clone()));
    }
    if let Some(e) = &st.error {
        return Some(Lookup::Unavailable(e.clone()));
    }
    if st.asked.insert(key.clone()) {
        st.queue.push_back(key);
        *s.ctx.lock().unwrap() = Some(ctx.clone());
        s.wake.notify_all();
    }
    Some(Lookup::Pending)
}

fn load(pair: &'static str) -> Result<Engine, String> {
    let dir = folder(pair);
    let file = dir.join("model.safetensors");
    if !file.is_file() {
        return Err(crate::trf!("modèle absent : {}", "model missing: {}", file.display()));
    }
    let e = |x: anyhow::Error| x.to_string();
    // both "tc-big" models share this layout (the same numbers in their config.json)
    let config = marian::Config::opus_mt_tc_big_fr_en();
    let enc = spm::tokenizer(dir.join("source.spm"), dir.join("vocab.json")).map_err(e)?;
    let dec = spm::tokenizer(dir.join("target.spm"), dir.join("vocab.json")).map_err(e)?;
    // (the file is in half precision: read as f32, what the CPU computes in)
    let vb = unsafe { VarBuilder::from_mmaped_safetensors(&[file], DType::F32, &Device::Cpu) }.map_err(|x| x.to_string())?;
    let model = marian::MTModel::new(&config, vb).map_err(|x| x.to_string())?;
    Ok(Engine { model, config, enc, dec, to: if pair == "en-fr" { "fr" } else { "en" } })
}

impl Engine {
    /// One sentence with the game's own names kept (see `protect`); translated as it is when the model did not
    /// carry the marks over.
    fn sentence(&mut self, text: &str) -> Result<String, String> {
        let (marked, names) = protect(text, self.to);
        if !names.is_empty() {
            if let Some(done) = restore(&self.raw(&marked)?, &names) {
                return Ok(done);
            }
        }
        self.raw(text)
    }

    /// One sentence (or a few), greedy decoding.
    fn raw(&mut self, text: &str) -> Result<String, String> {
        let e = |x: candle_core::Error| x.to_string();
        let mut ids = self.enc.encode(text, true).map_err(|x| x.to_string())?.get_ids().to_vec();
        ids.truncate(380);
        ids.push(self.config.eos_token_id);
        let max = ids.len() * 2 + 24;
        let tokens = Tensor::new(ids.as_slice(), &Device::Cpu).map_err(e)?.unsqueeze(0).map_err(e)?;
        self.model.reset_kv_cache();
        let encoder_xs = self.model.encoder().forward(&tokens, 0).map_err(e)?;
        let mut out = vec![self.config.decoder_start_token_id];
        for index in 0..max {
            let context = if index >= 1 { 1 } else { out.len() };
            let start = out.len().saturating_sub(context);
            let input = Tensor::new(&out[start..], &Device::Cpu).map_err(e)?.unsqueeze(0).map_err(e)?;
            let logits = self.model.decode(&input, &encoder_xs, start).map_err(e)?.squeeze(0).map_err(e)?;
            let last = logits.get(logits.dim(0).map_err(e)? - 1).map_err(e)?;
            let token = last.argmax(0).map_err(e)?.to_scalar::<u32>().map_err(e)?;
            if token == self.config.eos_token_id || token == self.config.forced_eos_token_id {
                break;
            }
            out.push(token);
        }
        self.dec.decode(&out[1..], true).map_err(|x| x.to_string())
    }

    /// A whole text: sentence by sentence (the models were trained on sentences), lines kept.
    fn text(&mut self, text: &str) -> Result<String, String> {
        let mut lines = Vec::new();
        for line in text.lines() {
            let mut parts = Vec::new();
            for s in sentences(line) {
                parts.push(if s.chars().any(char::is_alphabetic) { self.sentence(s)? } else { s.to_string() });
            }
            lines.push(parts.join(" "));
        }
        Ok(lines.join("\n"))
    }
}

/// A line cut after `. ` `! ` `? ` `: ` (each piece keeps its punctuation).
fn sentences(line: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let b = line.as_bytes();
    for i in 0..b.len().saturating_sub(1) {
        if matches!(b[i], b'.' | b'!' | b'?' | b':') && b[i + 1] == b' ' && i + 1 - start > 12 {
            out.push(line[start..=i].trim());
            start = i + 1;
        }
    }
    let rest = line[start..].trim();
    if !rest.is_empty() {
        out.push(rest);
    }
    out
}

/// The worker's model writing `to`, loaded the first time it is needed (a failure is kept as the state's error);
/// None when it could not be loaded.
fn worker_engine<'a>(engines: &'a mut HashMap<&'static str, Engine>, to: &'static str, s: &Shared) -> Option<&'a mut Engine> {
    let pair: &'static str = if to == "fr" { "en-fr" } else { "fr-en" };
    if !engines.contains_key(to) {
        match load(pair) {
            Ok(e) => {
                sys::log(&format!("translation model {pair} loaded"));
                engines.insert(to, e);
            }
            Err(e) => {
                sys::log(&format!("translation model {pair}: {e}"));
                s.state.lock().unwrap().error = Some(e);
                return None;
            }
        }
    }
    engines.get_mut(to)
}

fn worker() {
    let s = shared();
    let mut engines: HashMap<&'static str, Engine> = HashMap::new();
    loop {
        let (text, to) = next_job(s);
        let Some(engine) = worker_engine(&mut engines, to, s) else { continue };
        let result = match engine.text(&text) {
            Ok(done) => {
                keep(&text, to, &done);
                done
            }
            Err(e) => crate::trf!("(traduction impossible : {e})", "(translation failed: {e})"),
        };
        s.state.lock().unwrap().done.insert((text, to), result);
        if let Some(ctx) = s.ctx.lock().unwrap().as_ref() {
            ctx.request_repaint();
        }
    }
}

/// The translation worker's next text (and the language it goes into), waited for.
fn next_job(s: &Shared) -> (String, &'static str) {
    let mut st = s.state.lock().unwrap();
    loop {
        // the text asked for last first: it is the one under the mouse
        if let Some(job) = st.queue.pop_back() {
            break job;
        }
        st = s.wake.wait(st).unwrap();
    }
}

/// self_test's model of one direction, loaded the first time it is needed (its loading time, or its error, written
/// in `out`); None when it could not be loaded.
fn test_engine<'a>(engines: &'a mut HashMap<String, Engine>, pair: &'static str, out: &mut String) -> Option<&'a mut Engine> {
    let t0 = std::time::Instant::now();
    if !engines.contains_key(pair) {
        match load(pair) {
            Ok(e) => {
                engines.insert(pair.to_string(), e);
            }
            Err(e) => {
                *out += &format!("{pair}: ERROR {e}\n");
                return None;
            }
        }
        *out += &format!("{pair}: loaded in {:.1} s\n", t0.elapsed().as_secs_f32());
    }
    engines.get_mut(pair)
}

/// Test without a window: CLAUDE_POKEMON_TRANSLATE_TEST="to|text" (several separated by ||) writes each
/// translation and its time to runtime\translate-test.txt.
pub fn self_test(spec: &str) {
    let mut out = String::new();
    let mut engines: HashMap<String, Engine> = HashMap::new();
    for item in spec.split("||") {
        let Some((to, text)) = item.split_once('|') else { continue };
        let pair: &'static str = if to == "fr" { "en-fr" } else { "fr-en" };
        let Some(engine) = test_engine(&mut engines, pair, &mut out) else { continue };
        let t1 = std::time::Instant::now();
        let r = engine.text(text);
        out += &format!("[{}] {:.2} s | {text}\n  -> {}\n", language(text), t1.elapsed().as_secs_f32(), r.unwrap_or_else(|e| format!("ERROR {e}")));
    }
    let _ = std::fs::write(sys::runtime().join("translate-test.txt"), out);
}
