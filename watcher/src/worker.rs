//! Background work: agent steps (`claude -p`, orders typed by the owner first, then auto steps), polling
//! the game, and the dashboard's own requests to the emulator (sound, colours, speed, game switch).

use crate::model::{col, colour, dollars, en, epoch, hex, span, tr, Dash, Diff, Last, Run, Settings, Shared, Span};
use crate::trf;
use crate::sys;
use crate::usage::{self, Usage};
use base64::Engine as _;
use regex::Regex;
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Read};
use std::os::windows::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::mpsc::Sender;
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

/// model aliases (always the newest of the family): the F4 menu when the account's list cannot be read
pub const MODELS: [&str; 4] = ["fable", "opus", "sonnet", "haiku"];
pub const EFFORTS: [&str; 5] = ["low", "medium", "high", "xhigh", "max"];
/// The "auto" model / effort (the default since 1.2.7): each step's from its difficulty level (`LEVELS`), as the
/// agent judged it in the last line of the step before (`LEVEL_ASK`, `LEVEL_LINE`), one level up after a failed
/// step, at least "normale" for an owner's order. Never Fable (its price) nor Haiku (plays less well).
pub const AUTO: &str = "auto";
/// difficulty levels: (name, English name, model, effort)
pub const LEVELS: [(&str, &str, &str, &str); 4] = [
    ("routine", "routine", "sonnet", "medium"),
    ("normale", "normal", "opus", "medium"),
    ("difficile", "hard", "opus", "high"),
    ("bloqué", "stuck", "opus", "xhigh"),
];
/// the level of a game with none recorded yet, and the least for an owner's order
const LEVEL_DEFAULT: usize = 1;
/// asked at the end of a step's first message while the model or the effort is "auto"
const LEVEL_ASK: &str = "\n\nDERNIÈRE LIGNE de ton message final, obligatoire : `Niveau prochaine étape : routine`, \
`normale`, `difficile` ou `bloqué` (un seul mot). routine = trajets connus, boucles de recherche, achats, soins, combats \
faciles ; normale = progression ordinaire ; difficile = énigme, labyrinthe, chemin pas encore trouvé, combat important \
(champion, légendaire, Ligue, rival fort) ; bloqué = tu as déjà échoué plusieurs fois sur la même chose. Le modèle et \
l'effort de réflexion de la prochaine étape en dépendent.";
/// the built-in tools the agent gets (`--tools`): the others (Task with the PC's agent list, Artifact, Cron,
/// Workflow, PowerShell, Monitor, SendMessage...) were ~36 000 tokens of every call's ~43 600, never used
const AGENT_TOOLS: &str = "Bash,Read,Edit";
/// speeds of Claude's commands (F9 menu); idle, the game always runs at x1
pub const SPEEDS: [i64; 5] = [1, 2, 3, 4, 5];
const AUTO_PAUSE: Duration = Duration::from_secs(5);
/// auto steps in a row in which no `./g` command got through, after which auto mode stops (a broken tool or a
/// game that refuses every command: 1.2.0's `./g` crashed on every call and auto mode kept starting a step every 20 s)
const AUTO_FAIL_LIMIT: u64 = 3;
/// memoire.md's size (characters) past which a step starts by condensing it, and the size it is asked to get under
const MEMORY_LIMIT: usize = 15_000;
const MEMORY_TARGET: usize = 10_000;
/// In front of a waiting order: the step that was interrupted by a new model or effort, to go on with in its own
/// conversation (followed by the owner's order that step was doing; nothing for an auto step).
const CONTINUE: &str = "\u{1}";
const CONTINUE_PROMPT: &str = "Le propriétaire vient de changer ton modèle ou ton effort de réflexion : tu reprends la même \
conversation avec ce nouveau réglage. Ta commande en cours a pu être interrompue : vérifie l'état avec `./g state`, puis \
continue exactement ce que tu faisais (même objectif, mêmes consignes de fin d'étape).";

const AUTO_PROMPT: &str = "MODE AUTO : continue la partie vers l'objectif de CLAUDE.md. \
Vérifie l'état (`./g state`), choisis l'étape suivante d'après memoire.md, joue environ 40 commandes \
ou jusqu'à atteindre un jalon, mets memoire.md à jour, puis termine par une phrase de résumé.";

/// How many of the owner's past orders a step's first message says again (the latest ones).
const ORDERS_SAID: usize = 15;

/// The owner's orders so far for `game` (agent/<game>/ordres.md, "- [date] text" lines), oldest first.
pub fn kept_orders(game: &str) -> Vec<String> {
    std::fs::read_to_string(sys::root().join("agent").join(game).join("ordres.md"))
        .map(|t| t.lines().filter_map(|l| l.strip_prefix("- ")).map(|l| l.trim().to_string()).filter(|l| !l.is_empty()).collect())
        .unwrap_or_default()
}

/// Whether `text` is still one of the kept orders of `game` (ordres.md, "[date] text"; spaces folded): an order the
/// owner removed there is not done any more, even one waiting or left undone by the last session.
pub fn is_kept(game: &str, text: &str) -> bool {
    let fold = |t: &str| t.split_whitespace().collect::<Vec<_>>().join(" ");
    let want = fold(text);
    kept_orders(game).iter().any(|l| {
        let body = if l.starts_with('[') { l.find("] ").map_or(l.as_str(), |i| &l[i + 2..]) } else { l.as_str() };
        fold(body) == want
    })
}

/// The end of a new conversation's first message: the orders given before (`now`: the one this step is for, not
/// said twice). Every step is a new Claude, and the owner may have changed the model since: an order that sets a
/// rule was only followed by the step that received it when it stood at the end of the instructions alone.
fn orders_reminder(game: &str, now: &str) -> String {
    let now = now.split_whitespace().collect::<Vec<_>>().join(" ");
    let list: Vec<String> = kept_orders(game).into_iter().filter(|l| l.split_once("] ").map_or(l.as_str(), |x| x.1) != now).collect();
    if list.is_empty() {
        return String::new();
    }
    format!(
        "\n\nRappel des ordres que le propriétaire a donnés pendant cette partie, du plus ancien au plus récent (d'autres \
         étapes les ont reçus, parfois avec un autre modèle : tu ne les connais que par cette liste). Un ordre qui fixe une règle \
         ou un but (« ne fais plus… », « toujours… », « garde… », « pense à… ») reste valable tant qu'il ne l'a pas annulé : \
         applique-le pendant cette étape. Un ordre ponctuel déjà fait (vérifie dans memoire.md) n'est pas à refaire. En cas de \
         contradiction, le plus récent l'emporte.\n{}",
        list[list.len().saturating_sub(ORDERS_SAID)..].iter().map(|l| format!("- {l}")).collect::<Vec<_>>().join("\n")
    )
}

pub struct Worker {
    pub dash: Shared,
    pub st: Mutex<Settings>,
    pub usage: Arc<Usage>,
    /// orders typed by the owner: (text, session to resume = an immediate order that interrupted a step)
    orders: Mutex<VecDeque<(String, Option<String>)>>,
    /// session id of the running step (an immediate order continues it: Claude keeps its context)
    session: Mutex<Option<String>>,
    child: Mutex<Option<Child>>,
    stopped: AtomicBool,
    /// auto steps in a row that played nothing (AUTO_FAIL_LIMIT)
    auto_fails: AtomicU64,
    switching: AtomicBool,
    quota_until: Mutex<f64>,
    wake: (Mutex<bool>, Condvar),
    started: AtomicBool,
    /// the owner took the controller: no agent step until F2 / an order
    pad_mode: AtomicBool,
    /// the emulator refuses agent commands (its pad lock): released before the next step
    pad_locked: AtomicBool,
    /// last change of the controller's buttons, and whether a button is held
    pad_last: Mutex<Instant>,
    pad_holding: AtomicBool,
    pad_tx: Mutex<Option<Sender<Vec<&'static str>>>>,
    /// the owner's mouse on a DS's touch screen, sent in order
    stylus_tx: Mutex<Option<Sender<Option<(i64, i64)>>>>,
    /// how many times the console's size a DS's 3D graphics are wanted (the window's display)
    hd: AtomicUsize,
    /// the models of this Claude login (id, display name), newest first; empty until read (or unreadable)
    pub models: Mutex<Vec<(String, String)>>,
    /// the game whose recording is being played again: no agent step, the feed comes from the recording
    replay: Mutex<Option<String>>,
    /// notes of the replay already put in the feed
    replay_seq: AtomicU64,
    /// the replay's jumps seen (the engine's `cut`): at each, the feed starts again from the notes before
    replay_cut: AtomicU64,
    /// no agent step until a game is picked in the menu (a replay watched before any game was chosen)
    hold: AtomicBool,
    /// Hall of Fame entries already announced, by game
    league: Mutex<std::collections::HashMap<String, u64>>,
    /// the order being run: kept with the waiting ones in the settings until its step ends
    running_order: Mutex<Option<String>>,
    /// one-off orders (the Réglages tab's "change the options"): never in ordres.md, never taken up again
    once: Mutex<std::collections::HashSet<String>>,
    /// counts the model / effort changes made during a step (the last one of a quick series restarts the step)
    retunes: AtomicU64,
}

fn titles() -> Vec<(String, String)> {
    let list: Vec<(String, String)> = sys::games_menu()
        .iter()
        .map(|g| (g["name"].as_str().unwrap_or("").to_string(), g["title"].as_str().unwrap_or("").to_string()))
        .collect();
    TITLES.lock().unwrap().extend(list.iter().cloned());
    list
}

/// Game id -> title (the engine's game list), filled the first time a title is asked (in the background).
static TITLES: std::sync::LazyLock<Mutex<std::collections::HashMap<String, String>>> = std::sync::LazyLock::new(|| {
    std::thread::spawn(|| {
        titles();
    });
    Mutex::new(std::collections::HashMap::new())
});

/// The game list's titles, when the window reads that list anyway (game menu).
pub fn remember_titles(items: &[Value]) {
    let mut m = TITLES.lock().unwrap();
    for g in items {
        if let (Some(k), Some(t)) = (g["name"].as_str(), g["title"].as_str()) {
            m.insert(k.to_string(), t.to_string());
        }
    }
}

pub fn title_of(name: &str) -> String {
    TITLES.lock().unwrap().get(name).cloned().unwrap_or_else(|| name.to_string())
}

impl Worker {
    pub fn new(dash: Shared) -> Arc<Worker> {
        let w = Arc::new(Worker {
            dash,
            st: Mutex::new(Settings::load()),
            usage: Arc::new(Usage::default()),
            orders: Mutex::new(VecDeque::new()),
            session: Mutex::new(None),
            child: Mutex::new(None),
            stopped: AtomicBool::new(false),
            auto_fails: AtomicU64::new(0),
            switching: AtomicBool::new(false),
            quota_until: Mutex::new(0.0),
            wake: (Mutex::new(false), Condvar::new()),
            started: AtomicBool::new(false),
            pad_mode: AtomicBool::new(false),
            pad_locked: AtomicBool::new(false),
            pad_last: Mutex::new(Instant::now()),
            pad_holding: AtomicBool::new(false),
            pad_tx: Mutex::new(None),
            stylus_tx: Mutex::new(None),
            hd: AtomicUsize::new(1),
            models: Mutex::new(Vec::new()),
            replay: Mutex::new(None),
            replay_seq: AtomicU64::new(0),
            replay_cut: AtomicU64::new(0),
            hold: AtomicBool::new(false),
            league: Mutex::new(std::collections::HashMap::new()),
            retunes: AtomicU64::new(0),
            running_order: Mutex::new(None),
            once: Mutex::new(std::collections::HashSet::new()),
        });
        // the feed, line by line, into the game's recording (the emulator stamps each with its frame)
        let (tx, rx) = std::sync::mpsc::channel::<Value>();
        {
            let mut d = w.dash.lock().unwrap();
            d.tap = Some(tx);
            d.tap_on = true;
        }
        let rec = w.clone();
        std::thread::spawn(move || {
            for note in rx {
                if rec.started.load(Ordering::SeqCst) && !rec.replaying() && !rec.switching.load(Ordering::SeqCst) {
                    let _ = sys::send(&json!({"op": "note", "n": note}), Duration::from_secs(5));
                }
            }
        });
        let me = w.clone();
        // the account's models (F4): the Claude Code login may be expired at start (Claude Code renews it when the
        // agent runs, HTTP 401 until then), so tried again every 30 s until it answers
        std::thread::spawn(move || me.fetch_models());
        w
    }

    /// The account's models, asked every 30 s until the list comes (background thread of `new`).
    fn fetch_models(&self) {
        let mut last = String::new();
        loop {
            let e = match usage::models() {
                Ok(list) => {
                    *self.models.lock().unwrap() = list;
                    return;
                }
                Err(e) => e,
            };
            if e != last {
                sys::log(&format!("models list: {e} (tried again every 30 s)"));
                last = e;
            }
            std::thread::sleep(std::time::Duration::from_secs(30));
        }
    }

    /// "Fable 5.1" for claude-fable-5-1 (from the account's list), "fable (dernier)" / "fable (latest)" for an alias.
    pub fn model_label(&self, id: &str) -> String {
        if id == AUTO {
            return "auto".to_string();
        }
        if MODELS.contains(&id) {
            return trf!("{id} (dernier)", "{id} (latest)");
        }
        let list = self.models.lock().unwrap();
        match list.iter().find(|(m, _)| m == id) {
            Some((_, name)) => name.trim_start_matches("Claude ").to_string(),
            None => id.to_string(),
        }
    }

    /// "Opus" for the alias opus, "Opus 5.5" for claude-opus-5-5: the model's name in a sentence.
    pub fn model_name(&self, id: &str) -> String {
        if MODELS.contains(&id) {
            let mut c = id.chars();
            return c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default();
        }
        self.model_label(id)
    }

    pub fn set_model(self: &Arc<Self>, id: &str) {
        self.st.lock().unwrap().set("model", json!(id));
        self.add("◘", &trf!("modèle : {} ({})", "model: {} ({})", self.model_label(id), self.retune()), "mag");
    }

    pub fn set_effort(self: &Arc<Self>, e: &str) {
        self.st.lock().unwrap().set("effort", json!(e));
        self.add("◘", &trf!("effort : {e} ({})", "effort: {e} ({})", self.retune()), "mag");
    }

    /// A model or an effort picked while a step runs: that step is interrupted and its conversation goes on with
    /// the new setting, 2 s after the last change (the picker sets both in a row). Returns when the setting
    /// starts to count, for the feed.
    fn retune(self: &Arc<Self>) -> &'static str {
        if !self.running() || self.replaying() {
            return tr("prochaine étape", "next step");
        }
        let n = self.retunes.fetch_add(1, Ordering::SeqCst) + 1;
        let me = self.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_secs(2));
            if me.retunes.load(Ordering::SeqCst) != n {
                return;
            }
            let Some(run) = me.dash.lock().unwrap().run.clone() else { return };
            let (model, effort, _) = me.tuned(&sys::current_game(), run.order == "auto");
            // (back to the running step's own settings: nothing to do)
            if run.model == model && run.effort == effort {
                return;
            }
            let Some(session) = me.session.lock().unwrap().clone() else { return };
            {
                let mut orders = me.orders.lock().unwrap();
                if orders.front().is_some_and(|(t, _)| t.starts_with(CONTINUE)) {
                    return;
                }
                let doing = me.running_order.lock().unwrap().clone().unwrap_or_default();
                orders.push_front((format!("{CONTINUE}{doing}"), Some(session)));
            }
            me.kill_step();
            std::thread::spawn(|| {
                let _ = sys::send(&json!({"op": "abort"}), Duration::from_secs(5));
            });
            me.wake();
        });
        tr("l'étape en cours reprend avec, Claude garde son contexte", "the running step goes on with it, Claude keeps its context")
    }

    /// Speed of Claude's commands, 1..5 (1 = real speed).
    pub fn speed(&self) -> i64 {
        self.st.lock().unwrap().0["speed"].as_i64().unwrap_or(1).clamp(1, 5)
    }

    pub fn set_speed(self: &Arc<Self>, n: i64) {
        let n = n.clamp(1, 5);
        self.st.lock().unwrap().set("speed", json!(n));
        self.add(
            "◘",
            &if n == 1 {
                tr("vitesse : x1, le jeu tourne toujours à sa vraie vitesse", "speed: x1, the game always runs at its real speed").to_string()
            } else {
                trf!("vitesse : x{n} pendant les commandes de Claude (x1 quand il réfléchit)", "speed: x{n} during Claude's commands (x1 while it thinks)")
            },
            "mag",
        );
        let me = self.clone();
        std::thread::spawn(move || {
            me.dash_op(json!({"op": "speed", "n": n}));
        });
    }

    fn add(&self, mark: &str, text: &str, c: &str) {
        self.dash.lock().unwrap().add(mark, text, c);
    }

    fn wake(&self) {
        *self.wake.0.lock().unwrap() = true;
        self.wake.1.notify_all();
    }

    pub fn running(&self) -> bool {
        self.dash.lock().unwrap().run.is_some()
    }

    /// The game picked in the menu at launch: an emulator still running another game is stopped first.
    pub fn first_game(self: &Arc<Self>, name: String) {
        let me = self.clone();
        std::thread::spawn(move || {
            if let Ok(g) = sys::send(&json!({"op": "peek"}), Duration::from_secs(5)) {
                if g["game"].as_str().is_some_and(|cur| cur != name) {
                    let _ = sys::send(&json!({"op": "quit"}), Duration::from_secs(120));
                    std::thread::sleep(Duration::from_millis(1500));
                }
            }
            sys::set_current_game(&name);
            me.hold.store(false, Ordering::SeqCst);
            // orders the last session left undone (the window was closed before their step ended)
            let left: Vec<String> = {
                let st = me.st.lock().unwrap();
                st.0["orders"].as_array().into_iter().flatten().filter(|o| o[0].as_str() == Some(name.as_str())).filter_map(|o| o[1].as_str().map(String::from)).collect()
            };
            for text in left {
                if !is_kept(&name, &text) {
                    // removed from the kept orders (or a one-off order: the options): not done again
                    me.add("◘", &trf!("ordre de la dernière session non repris (plus dans les ordres gardés) : {text}", "order of the last session not taken up (no longer kept): {text}"), "dim");
                    continue;
                }
                // (not one typed since this start: it is in the settings already)
                let mut queue = me.orders.lock().unwrap();
                if queue.iter().any(|(t, _)| *t == text) {
                    continue;
                }
                queue.push_back((text.clone(), None));
                drop(queue);
                me.add("♦", &trf!("ordre repris de la dernière session : {text}", "order taken up again from the last session: {text}"), "user");
            }
            me.show_kept_orders(&name);
            me.save_orders();
            me.ensure_started();
        });
    }

    fn ensure_started(self: &Arc<Self>) {
        if !self.started.swap(true, Ordering::SeqCst) {
            self.usage.start();
            let a = self.clone();
            std::thread::spawn(move || a.agent_loop());
            let b = self.clone();
            std::thread::spawn(move || b.poll_game());
        }
    }

    // --- recordings played again ---------------------------------------------------------------------

    pub fn replaying(&self) -> bool {
        self.replay.lock().unwrap().is_some()
    }

    /// The game whose recording plays, if one does.
    pub fn replay_name(&self) -> Option<String> {
        self.replay.lock().unwrap().clone()
    }

    /// Plays the recording of `name` from its first frame: the running step and the emulator stop (the game is
    /// saved), an emulator starts in replay mode. `hold`: no game was chosen yet, so no agent afterwards either.
    pub fn start_replay(self: &Arc<Self>, name: String, hold: bool) {
        let me = self.clone();
        std::thread::spawn(move || {
            me.switching.store(true, Ordering::SeqCst);
            if hold {
                me.hold.store(true, Ordering::SeqCst);
            }
            me.kill_step();
            let _ = sys::send(&json!({"op": "quit"}), Duration::from_secs(120));
            std::thread::sleep(Duration::from_millis(1500));
            me.replay_seq.store(0, Ordering::SeqCst);
            me.replay_cut.store(0, Ordering::SeqCst);
            *me.replay.lock().unwrap() = Some(name.clone());
            {
                let mut d = me.dash.lock().unwrap();
                d.tap_on = false;
                d.game = Value::Null;
                d.add(
                    "★",
                    &trf!("relecture de {} depuis son début · F2 pause / lecture · F9 vitesse · F3 quitter", "replay of {} from its start · F2 pause / play · F9 speed · F3 leave", title_of(&name)),
                    "user",
                );
            }
            if let Err(e) = sys::ensure_server(std::process::id(), Some(&name)) {
                me.add("×", &e, "red");
            }
            me.switching.store(false, Ordering::SeqCst);
            me.ensure_started();
        });
    }

    /// Leaves the replay: its emulator stops; the game (`next`, else the current one) comes back.
    pub fn stop_replay(self: &Arc<Self>, next: Option<String>) {
        let me = self.clone();
        std::thread::spawn(move || {
            if !me.replaying() {
                return;
            }
            me.switching.store(true, Ordering::SeqCst);
            let _ = sys::send(&json!({"op": "quit"}), Duration::from_secs(30));
            std::thread::sleep(Duration::from_millis(1500));
            *me.replay.lock().unwrap() = None;
            if let Some(name) = next {
                sys::set_current_game(&name);
                me.hold.store(false, Ordering::SeqCst);
            }
            {
                let mut d = me.dash.lock().unwrap();
                d.game = Value::Null;
                d.add("★", tr("fin de la relecture", "end of the replay"), "user");
                d.tap_on = true;
            }
            me.switching.store(false, Ordering::SeqCst);
            me.wake();
        });
    }

    /// Pause / speed of the replay ({"pause": bool} or {"speed": n}).
    pub fn replay_ctl(self: &Arc<Self>, mut cmd: Value) {
        cmd["op"] = json!("replay");
        let me = self.clone();
        std::thread::spawn(move || {
            if let Ok(r) = sys::send(&cmd, Duration::from_secs(5)) {
                if r["replay"].is_object() {
                    me.dash.lock().unwrap().game["replay"] = r["replay"].clone();
                }
            }
        });
    }

    /// The recording's notes that came with a peek: feed lines at their own hour, pictures Claude read.
    pub(crate) fn replay_notes(&self, g: &Value) {
        // a jump (the engine's count changed): the feed is emptied, then filled with the last notes before it
        let cut = g["replay"]["cut"].as_u64().unwrap_or(0);
        if cut != self.replay_cut.load(Ordering::SeqCst) {
            self.replay_cut.store(cut, Ordering::SeqCst);
            self.replay_seq.store(g["replay"]["last"].as_u64().unwrap_or(0).saturating_sub(400), Ordering::SeqCst);
            self.dash.lock().unwrap().clear_feed();
            return;
        }
        for n in g["replay"]["notes"].as_array().into_iter().flatten() {
            self.replay_seq.fetch_max(n[0].as_u64().unwrap_or(0), Ordering::SeqCst);
            let (t, note) = (n[1].as_i64().unwrap_or(0), &n[2]);
            if note["k"] == "img" {
                if let Some((rgba, w, h)) = decode_image(note["webp"].as_str().unwrap_or("")) {
                    self.dash.lock().unwrap().add_image(rgba, w, h);
                }
                continue;
            }
            let mut spans: Vec<Span> = note["s"]
                .as_array()
                .into_iter()
                .flatten()
                .map(|s| Span { text: s[0].as_str().unwrap_or("").to_string(), color: hex(s[1].as_u64().unwrap_or(0xf0f0f0) as u32), italic: s[2].as_u64() == Some(1) })
                .collect();
            if spans.is_empty() {
                // the short form: mark, colour name, text (the engine's own line at the end, in the window's language)
                let c = colour(note["c"].as_str().unwrap_or(""));
                let text = match note["t"].as_str().unwrap_or("") {
                    "Fin de l'enregistrement" => tr("Fin de l'enregistrement", "End of the recording"),
                    t => t,
                };
                spans = vec![span(format!("{} ", note["m"].as_str().unwrap_or("·")), c), span(text, c)];
            }
            // (an edit's lines, from a recording made since they are kept; older notes have none)
            self.dash.lock().unwrap().add_replayed(t, spans, crate::model::diff_of_note(note));
        }
    }

    // --- the owner's orders, kept from one session to the next -----------------------------------------

    /// agent/<game>/ordres.md: every order with its date. The engine puts them at the end of the agent's
    /// instructions (each step is a new Claude: it only remembers what is written).
    fn log_order(&self, text: &str) {
        let dir = sys::root().join("agent").join(sys::current_game());
        let _ = std::fs::create_dir_all(&dir);
        let line = format!("- [{}] {}\n", chrono::Local::now().format("%d/%m/%Y %H:%M"), text.split_whitespace().collect::<Vec<_>>().join(" "));
        use std::io::Write;
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(dir.join("ordres.md")) {
            let _ = f.write_all(line.as_bytes());
        }
    }

    /// The feed says which orders are kept for this game (at its start: the owner sees that a new window, or
    /// another model, still has them).
    fn show_kept_orders(&self, game: &str) {
        let list = kept_orders(game);
        if list.is_empty() {
            return;
        }
        let n = list.len();
        let text = match (en(), n) {
            (false, 1) => "1 ordre gardé en mémoire pour ce jeu, rappelé(s) à Claude à chaque étape quel que soit le modèle · /ordres : la liste · /oublie n : en retirer un".to_string(),
            (false, _) => format!("{n} ordres gardés en mémoire pour ce jeu, rappelé(s) à Claude à chaque étape quel que soit le modèle · /ordres : la liste · /oublie n : en retirer un"),
            (true, 1) => "1 order kept for this game, said again to Claude at every step whatever the model · /orders: the list · /forget n: remove one".to_string(),
            (true, _) => format!("{n} orders kept for this game, said again to Claude at every step whatever the model · /orders: the list · /forget n: remove one"),
        };
        self.add("♦", &text, "user");
        for (i, line) in list.iter().enumerate().skip(n.saturating_sub(3)) {
            self.add("·", &format!("{}. {line}", i + 1), "user");
        }
    }

    /// `/ordres`: every kept order with its number.
    fn list_orders(&self) {
        let list = kept_orders(&sys::current_game());
        if list.is_empty() {
            return self.add("?", tr("aucun ordre gardé pour ce jeu", "no order kept for this game"), "yellow");
        }
        self.add(
            "?",
            tr(
                "ordres gardés (rappelés à Claude à chaque étape) · /oublie n pour en retirer un, /oublie tout pour les retirer tous :",
                "orders kept (said again to Claude at every step) · /forget n to remove one, /forget all to remove them all:",
            ),
            "yellow",
        );
        for (i, line) in list.iter().enumerate() {
            self.add("·", &format!("{}. {line}", i + 1), "user");
        }
    }

    /// `/oublie n` (the number `/ordres` shows) or `/oublie tout`: the order leaves agent/<game>/ordres.md, so the
    /// next steps no longer hear of it.
    fn forget_order(&self, which: &str) {
        let path = sys::root().join("agent").join(sys::current_game()).join("ordres.md");
        let mut list = kept_orders(&sys::current_game());
        let gone = if which == "tout" || which == "all" {
            let n = list.len();
            list.clear();
            trf!("{n} ordre(s) oublié(s)", "{n} order(s) forgotten")
        } else {
            match which.parse::<usize>().ok().filter(|n| (1..=list.len()).contains(n)) {
                Some(n) => trf!("ordre oublié : {}", "order forgotten: {}", list.remove(n - 1)),
                None => {
                    let n = list.len();
                    return self.add("?", &trf!("/oublie n (de 1 à {n}) ou /oublie tout · /ordres montre la liste", "/forget n (1 to {n}) or /forget all · /orders shows the list"), "yellow");
                }
            }
        };
        let text: String = list.iter().map(|l| format!("- {l}\n")).collect();
        match std::fs::write(&path, text) {
            Ok(()) => self.add("♦", &gone, "user"),
            Err(e) => self.add("×", &format!("ordres.md{} {e}", tr(" :", ":")), "red"),
        }
    }

    /// The orders not done yet (the running one, then the waiting ones) in the settings: a window closed in the
    /// middle finds them again at its next start.
    fn save_orders(&self) {
        let game = sys::current_game();
        let mut list: Vec<Value> = self.running_order.lock().unwrap().iter().map(|t| json!([game, t])).collect();
        list.extend(self.orders.lock().unwrap().iter().filter(|(t, _)| !t.starts_with(CONTINUE)).map(|(t, _)| json!([game, t])));
        let mut st = self.st.lock().unwrap();
        if st.0["orders"] != json!(list) {
            st.set("orders", json!(list));
        }
    }


    fn poll_game(self: Arc<Self>) {
        let mut last_resume = Instant::now() - Duration::from_secs(60);
        loop {
            if !self.switching.load(Ordering::SeqCst) {
                self.poll_once(&mut last_resume);
            }
            std::thread::sleep(Duration::from_millis(250)); // the minimap follows the player closely
        }
    }

    /// One look at the game (poll_game's loop, when no game switch is going on).
    fn poll_once(&self, last_resume: &mut Instant) {
        let replay = self.replay.lock().unwrap().clone();
        let r = sys::ensure_server(std::process::id(), replay.as_deref()).and_then(|_| {
            let (since, cut) = (self.replay_seq.load(Ordering::SeqCst), self.replay_cut.load(Ordering::SeqCst));
            sys::send(&json!({"op": "peek", "owner": std::process::id(), "map": true, "since": since, "cut": cut}), Duration::from_secs(60))
        });
        match r {
            // (a replay only takes the answers of a replaying emulator, a game those of a playing one)
            Ok(g) if g.get("map").is_some() && g["replay"].is_object() != replay.is_some() => {}
            Ok(g) if g.get("map").is_some() => self.on_peek(g, replay.is_some(), last_resume),
            Ok(g) => self.dash.lock().unwrap().game_err = g["error"].as_str().unwrap_or("").to_string(),
            Err(e) => self.dash.lock().unwrap().game_err = e,
        }
    }

    /// The game's state as the emulator answered it (`replaying`: a replay is shown): speed and volume brought in
    /// line, the controller's timer, the League, resume.json, then the dashboard.
    fn on_peek(&self, g: Value, replaying: bool, last_resume: &mut Instant) {
        if replaying {
            self.replay_notes(&g);
        }
        let want = self.speed();
        if !replaying && g["speed"].as_i64().is_some_and(|s| s != want) {
            let _ = sys::send(&json!({"op": "speed", "n": want}), Duration::from_secs(10));
        }
        // the 3D graphics' size, for where the window shows them (a new server starts at the console's)
        let hd = self.hd.load(Ordering::Relaxed) as i64;
        if g["hd"].as_i64().is_some_and(|n| n != hd) {
            let _ = sys::send(&json!({"op": "hd", "scale": hd}), Duration::from_secs(10));
        }
        // the volume of the header's slider (a new server starts silent)
        let vol = self.volume();
        if g["volume"].as_i64().is_some_and(|v| v != vol) {
            if let Ok(r) = sys::send(&json!({"op": "sound", "volume": vol}), Duration::from_secs(10)) {
                if let Some(err) = r["sound_error"].as_str().filter(|e| !e.is_empty()) {
                    self.add("×", &trf!("son indisponible : {err}", "sound unavailable: {err}"), "red");
                }
            }
        }
        if !replaying {
            self.pad_timer();
            let beaten = self.league_news(&g);
            if beaten || last_resume.elapsed() > Duration::from_secs(10) {
                *last_resume = Instant::now();
                save_resume(&g);
            }
        }
        let mut d = self.dash.lock().unwrap();
        d.game = g;
        d.game_err.clear();
    }

    /// The League beaten since the last look (Hall of Fame entries, read in the game's memory): said once, in
    /// gold, in the feed. True when it was just announced.
    fn league_news(&self, g: &Value) -> bool {
        let (Some(name), Some(now)) = (g["game"].as_str(), g["league"].as_u64()) else { return false };
        let mut seen = self.league.lock().unwrap();
        // first look at this game: what its menu card already knows (an older save without the figure: nothing new)
        let known = *seen.entry(name.to_string()).or_insert_with(|| {
            std::fs::read_to_string(sys::root().join("states").join(name).join("resume.json"))
                .ok()
                .and_then(|s| serde_json::from_str::<Value>(&s).ok())
                .and_then(|v| v["league"].as_u64())
                .unwrap_or(now)
        });
        if now <= known {
            return false;
        }
        seen.insert(name.to_string(), now);
        drop(seen);
        let mut d = self.dash.lock().unwrap();
        let line = match (en(), now > 1) {
            (false, true) => format!("LIGUE POKÉMON BATTUE · {} : Claude entre au Panthéon pour la {now}e fois", title_of(name)),
            (false, false) => format!("LIGUE POKÉMON BATTUE · {} : Claude entre au Panthéon", title_of(name)),
            (true, true) => format!("POKÉMON LEAGUE BEATEN · {}: Claude enters the Hall of Fame for the {} time", title_of(name), ordinal(now)),
            (true, false) => format!("POKÉMON LEAGUE BEATEN · {}: Claude enters the Hall of Fame", title_of(name)),
        };
        d.add("★", &line, "user");
        if now == 1 {
            d.add(
                "★",
                tr(
                    "objectif principal atteint. Claude continue avec les objectifs d'après-ligue (F1 pour les lire, F2 pour l'arrêter)",
                    "main goal reached. Claude goes on with the post-League goals (F1 to read them, F2 to stop it)",
                ),
                "user",
            );
        }
        true
    }

    /// A dashboard op (sound, palette, speed): answered by the server even in the middle of a command.
    fn dash_op(&self, cmd: Value) -> Option<Value> {
        match sys::send(&cmd, Duration::from_secs(10)) {
            Ok(g) if g.get("error").is_some() => {
                self.add("×", &trf!("émulateur : {}", "emulator: {}", g["error"].as_str().unwrap_or("")), "red");
                None
            }
            Ok(g) => {
                if g.get("map").is_some() {
                    self.dash.lock().unwrap().game = g.clone();
                }
                Some(g)
            }
            Err(e) => {
                self.add("×", &trf!("émulateur : {e}", "emulator: {e}"), "red");
                None
            }
        }
    }

    /// The game's volume, 0..100 (0 = no sound, the default): the header's slider.
    pub fn volume(&self) -> i64 {
        self.st.lock().unwrap().0["volume"].as_i64().unwrap_or(0).clamp(0, 100)
    }

    /// How many times the console's size a DS's 3D graphics are wanted (the game follows, see on_peek).
    pub fn want_hd(&self, n: usize) {
        self.hd.store(n, Ordering::Relaxed);
    }

    /// Sets the volume (the game follows within a quarter of a second, see poll_game).
    pub fn set_volume(&self, v: i64) {
        let v = v.clamp(0, 100);
        let mut st = self.st.lock().unwrap();
        if st.0["volume"].as_i64() != Some(v) {
            if v > 0 {
                st.0["volume_last"] = json!(v);
            }
            st.set("volume", json!(v));
        }
    }

    /// F7: mute, or back to the last volume.
    pub fn toggle_sound(self: &Arc<Self>) {
        let v = self.volume();
        let back = self.st.lock().unwrap().0["volume_last"].as_i64().unwrap_or(50).clamp(1, 100);
        self.set_volume(if v > 0 { 0 } else { back });
        self.add("◘", &if v > 0 { tr("son coupé", "sound off").to_string() } else { trf!("son : {back} %", "sound: {back}%") }, "mag");
    }

    /// F10: French -> English (-> Japanese for the Japanese Green) -> French.
    pub fn toggle_lang(&self) {
        let green = self.dash.lock().unwrap().game["game"].as_str() == Some("green");
        let cur = self.st.lock().unwrap().str("lang");
        let next = match cur.as_str() {
            "fr" => "en",
            "en" if green => "jp",
            _ => "fr",
        };
        self.set_lang(next);
    }

    /// The window's language and the Partie panel's (the line is written in the new one).
    pub fn set_lang(&self, lang: &str) {
        self.st.lock().unwrap().set("lang", json!(lang));
        let line = match lang {
            "en" => "language: English (F10)",
            "jp" => "panneau Partie : japonais (F10)",
            _ => "langue : français (F10)",
        };
        self.add("◘", line, "mag");
    }

    /// The colours of a monochrome Game Boy game (the emulator's palettes, see the "palette" menu).
    pub fn set_palette(self: &Arc<Self>, name: String, label: String) {
        let me = self.clone();
        std::thread::spawn(move || {
            if me.dash_op(json!({"op": "palette", "name": name})).is_some() {
                me.add("◘", &trf!("palette : {label}", "palette: {label}"), "mag");
            }
        });
    }

    /// A button of the owner's controller: the agent stops at once (its command in the emulator too) and
    /// waits (F2, an order, or the controller left alone for a while); the owner plays meanwhile.
    /// Only pad_mode holds the pause: the saved auto mode is left as it is, so a restart never starts paused.
    pub fn pad_takeover(&self, held: &[&str]) {
        self.pad_locked.store(true, Ordering::SeqCst);
        if self.pad_mode.swap(true, Ordering::SeqCst) {
            return;
        }
        *self.pad_last.lock().unwrap() = Instant::now();
        sys::log(&format!("controller takeover (buttons {held:?})"));
        self.kill_step();
        let stylus = held == ["stylet"];
        let who = match (stylus, en()) {
            (true, false) => "stylet",
            (true, true) => "stylus",
            (false, false) => "manette",
            (false, true) => "controller",
        };
        let after = match self.pad_resume_secs() {
            0 => tr("F2 ou un ordre pour le relancer", "F2 or an order to restart it").to_string(),
            s => trf!("il reprend après {s} s sans y toucher, ou tout de suite avec F2 ou un ordre", "it takes over again after {s} s untouched, or at once with F2 or an order"),
        };
        self.add("◘", &trf!("{who} : tu as la main, l'agent est en pause ({after})", "{who}: you have the game, the agent is paused ({after})"), "yellow");
    }

    /// Seconds without touching the controller before the agent takes the game back (0 = never; 30 by default).
    pub fn pad_resume_secs(&self) -> u64 {
        self.st.lock().unwrap().0["pad_resume_s"].as_u64().unwrap_or(30)
    }

    pub fn set_pad_resume_secs(&self, s: u64) {
        let mut st = self.st.lock().unwrap();
        if st.0["pad_resume_s"].as_u64() != Some(s) {
            st.set("pad_resume_s", json!(s));
        }
    }

    /// Seconds left before the agent takes the game back (None: not in controller mode, or no timer).
    pub fn pad_countdown(&self) -> Option<u64> {
        let secs = self.pad_resume_secs();
        if !self.pad_mode() || secs == 0 {
            return None;
        }
        if self.pad_holding.load(Ordering::SeqCst) {
            return Some(secs);
        }
        Some(secs.saturating_sub(self.pad_last.lock().unwrap().elapsed().as_secs()))
    }

    /// The controller left alone long enough: the agent takes the game back (in the auto mode it had).
    fn pad_timer(&self) {
        if self.pad_countdown() != Some(0) {
            return;
        }
        let secs = self.pad_resume_secs();
        let auto = self.st.lock().unwrap().flag("auto");
        sys::log(&format!("controller left alone {secs} s: agent resumes"));
        let wait = if auto { "" } else { tr(" (mode auto off : il attend un ordre ou F2)", " (auto mode off: it waits for an order or F2)") };
        self.add("◘", &trf!("manette inactive depuis {secs} s : la main revient à l'agent{wait}", "controller untouched for {secs} s: the agent takes the game back{wait}"), "yellow");
        self.pad_resume();
        self.wake();
    }

    pub fn pad_mode(&self) -> bool {
        self.pad_mode.load(Ordering::SeqCst)
    }

    /// Buttons held on the controller, sent in order (each state lasts at least one frame in the game).
    pub fn pad(&self, held: Vec<&'static str>) {
        *self.pad_last.lock().unwrap() = Instant::now();
        self.pad_holding.store(!held.is_empty(), Ordering::SeqCst);
        let mut tx = self.pad_tx.lock().unwrap();
        if tx.is_none() {
            let (s, r) = std::sync::mpsc::channel::<Vec<&'static str>>();
            std::thread::spawn(move || {
                for held in r {
                    let _ = sys::send(&json!({"op": "pad", "held": held}), Duration::from_secs(3));
                }
            });
            *tx = Some(s);
        }
        let _ = tx.as_ref().unwrap().send(held);
    }

    /// The owner's mouse on a DS's bottom screen: the stylus, down at that pixel (0..255, 0..191) or lifted. Like
    /// a controller button, the first touch gives the game to the owner (the agent waits, then takes it back).
    pub fn stylus(&self, at: Option<(i64, i64)>) {
        if self.replaying() {
            return;
        }
        if at.is_some() {
            self.pad_takeover(&["stylet"]);
        }
        *self.pad_last.lock().unwrap() = Instant::now();
        self.pad_holding.store(at.is_some(), Ordering::SeqCst);
        let mut tx = self.stylus_tx.lock().unwrap();
        if tx.is_none() {
            let (s, r) = std::sync::mpsc::channel::<Option<(i64, i64)>>();
            std::thread::spawn(move || {
                for at in r {
                    let _ = sys::send(&stylus_cmd(at), Duration::from_secs(3));
                }
            });
            *tx = Some(s);
        }
        let _ = tx.as_ref().unwrap().send(at);
    }

    fn pad_resume(&self) {
        if self.pad_mode.swap(false, Ordering::SeqCst) {
            self.add("►", tr("l'agent reprend la main", "the agent takes the game back"), "green");
        }
    }

    /// Ends the running step: claude and everything it started (bash, a ./g still running), so no command of
    /// the old step reaches the game afterwards.
    fn kill_step(&self) -> bool {
        self.stopped.store(true, Ordering::SeqCst);
        let mut child = self.child.lock().unwrap();
        let Some(c) = child.as_mut() else { return false };
        let _ = Command::new("taskkill")
            .args(["/F", "/T", "/PID", &c.id().to_string()])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(sys::CREATE_NO_WINDOW)
            .status();
        let _ = c.kill();
        true
    }

    pub fn stop(&self) {
        self.st.lock().unwrap().set("auto", json!(false));
        if self.kill_step() {
            self.add("■", tr("étape arrêtée, mode auto off", "step stopped, auto mode off"), "red");
        }
    }

    /// An order to do right now: the running step is interrupted (its command in the game too) and Claude
    /// continues the same conversation with the order, so it keeps what it was doing in mind.
    pub fn order_now(self: &Arc<Self>, text: &str) {
        self.order_now_with(text, true);
    }

    /// A one-off order to do right now (the Réglages tab's options): not kept in ordres.md (it would be said
    /// again at every step), not taken up again by the next session.
    pub fn order_once(self: &Arc<Self>, text: &str) {
        self.once.lock().unwrap().insert(text.trim().to_string());
        self.order_now_with(text, false);
    }

    /// A one-off order for after the running step (the Boîte tab's orders about Pokémon picked): not kept in
    /// ordres.md either.
    pub fn order_once_later(self: &Arc<Self>, text: &str) {
        let text = text.trim();
        if text.is_empty() {
            return;
        }
        if self.replaying() {
            self.add("◘", tr("relecture en cours : pas d'ordre ni de commande (F3 pour la quitter)", "replay running: no order nor command (F3 to leave it)"), "yellow");
            return;
        }
        self.once.lock().unwrap().insert(text.to_string());
        self.pad_resume();
        self.orders.lock().unwrap().push_back((text.to_string(), None));
        self.save_orders();
        let after = if self.running() { tr(" (après l'étape en cours)", " (after the running step)") } else { "" };
        self.add("♦", &trf!("ordre : {text}{after}", "order: {text}{after}"), "user");
        self.wake();
    }

    /// The orders waiting that the owner removed from ordres.md (its editor): dropped (one-off ones stay).
    pub fn drop_unkept(&self, game: &str) {
        if game != sys::current_game() {
            return;
        }
        let once = self.once.lock().unwrap().clone();
        let mut gone = Vec::new();
        self.orders.lock().unwrap().retain(|(t, _)| {
            let keep = t.starts_with(CONTINUE) || once.contains(t.trim()) || is_kept(game, t);
            if !keep {
                gone.push(t.clone());
            }
            keep
        });
        for t in gone {
            self.add("◘", &trf!("ordre retiré de la file : {t}", "order removed from the queue: {t}"), "dim");
        }
        self.save_orders();
    }

    fn order_now_with(self: &Arc<Self>, text: &str, keep: bool) {
        let text = text.trim();
        if text.is_empty() {
            return;
        }
        if !keep && !self.running() {
            // (nothing to interrupt: waits for the next step, still not kept)
            self.pad_resume();
            self.orders.lock().unwrap().push_back((text.to_string(), None));
            self.save_orders();
            self.add("♦", &trf!("ordre : {text}", "order: {text}"), "user");
            self.wake();
            return;
        }
        if text.starts_with('/') || !self.running() {
            return self.command(text);
        }
        if keep {
            self.log_order(text);
        }
        self.pad_resume();
        let session = self.session.lock().unwrap().clone();
        self.orders.lock().unwrap().push_front((text.to_string(), session));
        self.save_orders();
        self.add("♦", &trf!("ordre immédiat : {text} (l'étape en cours s'arrête, Claude garde son contexte)", "immediate order: {text} (the running step stops, Claude keeps its context)"), "user");
        self.kill_step();
        std::thread::spawn(|| {
            let _ = sys::send(&json!({"op": "abort"}), Duration::from_secs(5));
        });
        self.wake();
    }

    /// A line typed in the order box.
    pub fn command(self: &Arc<Self>, text: &str) {
        let text = text.trim();
        if text.is_empty() {
            return;
        }
        if self.replaying() {
            self.add("◘", tr("relecture en cours : pas d'ordre ni de commande (F3 pour la quitter)", "replay running: no order nor command (F3 to leave it)"), "yellow");
            return;
        }
        let low = text.to_lowercase();
        let words: Vec<&str> = low.split_whitespace().collect();
        match words.as_slice() {
            // F2 while the controller has the game: give it back to the agent in auto mode
            ["/auto"] if self.pad_mode() => {
                self.st.lock().unwrap().set("auto", json!(true));
                self.pad_resume();
                self.add("◘", tr("mode auto ON", "auto mode ON"), "mag");
                self.wake();
            }
            ["/auto"] | ["/auto", "on"] | ["/auto", "off"] => {
                let on = if words.len() == 1 { !self.st.lock().unwrap().flag("auto") } else { words[1] == "on" };
                self.st.lock().unwrap().set("auto", json!(on));
                if on {
                    self.pad_resume();
                }
                let state = if on { "ON" } else { "off" };
                self.add("◘", &trf!("mode auto {state}", "auto mode {state}"), "mag");
                self.wake();
            }
            ["/game", name] => self.switch_game(name.to_string()),
            ["/game", ..] => {
                let list: Vec<String> = titles().iter().map(|(k, t)| format!("/game {k} ({t})")).collect();
                self.add("?", &trf!("jeux : {} · actuel : {}", "games: {} · current: {}", list.join(" · "), sys::current_game()), "yellow");
            }
            ["/stop"] => self.stop(),
            // (French and English names of the same commands)
            ["/ordres"] | ["/orders"] => self.list_orders(),
            ["/oublie", which] | ["/forget", which] => self.forget_order(which),
            ["/now", ..] => self.order_now(text[4..].trim()),
            ["/model", m] if *m == AUTO || MODELS.contains(m) || m.starts_with("claude-") => self.set_model(m),
            ["/effort", e] if *e == AUTO || EFFORTS.contains(e) => self.set_effort(e),
            [w, ..] if w.starts_with('/') => self.add(
                "?",
                tr(
                    "commandes : /auto [on|off] · /stop · /now ordre (tout de suite) · /model fable|opus|sonnet|haiku|claude-… · /effort low|medium|high|xhigh|max · \
                     /game nom · /ordres (les ordres gardés) · /oublie n|tout · tout autre texte = ordre pour Claude",
                    "commands: /auto [on|off] · /stop · /now order (at once) · /model fable|opus|sonnet|haiku|claude-… · /effort low|medium|high|xhigh|max · \
                     /game name · /orders (the kept orders) · /forget n|all · any other text = an order for Claude",
                ),
                "yellow",
            ),
            _ => {
                self.pad_resume();
                self.log_order(text);
                self.orders.lock().unwrap().push_back((text.to_string(), None));
                self.save_orders();
                let after = if self.running() { tr(" (après l'étape en cours)", " (after the running step)") } else { "" };
                self.add("♦", &trf!("ordre : {text}{after}", "order: {text}{after}"), "user");
                self.wake();
            }
        }
    }

    /// Stop the step, save and quit the emulator, start it on the other game (own saves, memory).
    pub fn switch_game(self: &Arc<Self>, name: String) {
        let me = self.clone();
        std::thread::spawn(move || {
            if name == sys::current_game() {
                me.add("◘", &trf!("déjà sur {}", "already on {}", title_of(&name)), "mag");
                return;
            }
            if !titles().iter().any(|(k, _)| *k == name) {
                me.add("?", &trf!("jeu inconnu : {name}", "unknown game: {name}"), "yellow");
                return;
            }
            me.switching.store(true, Ordering::SeqCst);
            me.kill_step();
            me.add("◘", &trf!("changement de jeu : {}…", "switching game: {}…", title_of(&name)), "mag");
            let _ = sys::send(&json!({"op": "quit"}), Duration::from_secs(120));
            std::thread::sleep(Duration::from_millis(1500));
            sys::set_current_game(&name);
            me.dash.lock().unwrap().game = Value::Null;
            match sys::ensure_server(std::process::id(), None) {
                Ok(()) => me.add(
                    "◘",
                    &trf!("{} lancé (sauvegardes states/{name}, mémoire agent/{name})", "{} started (saves states/{name}, memory agent/{name})", title_of(&name)),
                    "mag",
                ),
                Err(e) => me.add("×", &e, "red"),
            }
            me.show_kept_orders(&name);
            me.switching.store(false, Ordering::SeqCst);
            me.wake();
        });
    }

    fn agent_loop(self: Arc<Self>) {
        loop {
            self.wait_wake();
            if self.quota_paused() {
                continue;
            }
            if self.switching.load(Ordering::SeqCst) || self.pad_mode() || self.replaying() || self.hold.load(Ordering::SeqCst) {
                continue;
            }
            let order = self.orders.lock().unwrap().pop_front();
            if let Some((order, resume)) = order {
                self.run_order(order, resume);
            } else if self.st.lock().unwrap().flag("auto") {
                self.run_step(AUTO_PROMPT, true, None, false);
                // a short pause between auto steps, cut short by an order
                let t0 = Instant::now();
                while t0.elapsed() < AUTO_PAUSE && self.orders.lock().unwrap().is_empty() {
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
        }
    }

    /// Waits for wake() (or a second at most), then clears it: the agent loop's beat.
    fn wait_wake(&self) {
        let (lock, cv) = &self.wake;
        let mut woken = lock.lock().unwrap();
        if !*woken {
            woken = cv.wait_timeout(woken, Duration::from_secs(1)).unwrap().0;
        }
        *woken = false;
    }

    /// True while the usage limit pauses the agent (the dashboard says until when); the pause over, it is cleared.
    fn quota_paused(&self) -> bool {
        let until = *self.quota_until.lock().unwrap();
        if until > 0.0 {
            if until > epoch() {
                let at = chrono::DateTime::from_timestamp(until as i64, 0)
                    .map(|d| d.with_timezone(&chrono::Local).format("%H:%M").to_string())
                    .unwrap_or_default();
                self.dash.lock().unwrap().note = trf!("limite d'usage : reprise à {at}", "usage limit: back at {at}");
                return true;
            }
            *self.quota_until.lock().unwrap() = 0.0;
            self.dash.lock().unwrap().note.clear();
        }
        false
    }

    /// An order taken from the queue (`resume`: the conversation it goes on in), run as a step.
    fn run_order(&self, order: String, resume: Option<String>) {
        // a step interrupted by a new model or effort goes on in its conversation
        let (order, cont) = match order.strip_prefix(CONTINUE) {
            Some(o) => (o.to_string(), resume.is_some()),
            None => (order, false),
        };
        if order.is_empty() {
            if cont {
                self.run_step("", true, resume, true); // (it was an auto step)
            }
            return;
        }
        *self.running_order.lock().unwrap() = Some(order.clone());
        self.save_orders(); // (kept while it runs: a window closed in the middle runs it again)
        self.run_step(&order, false, resume, cont);
        *self.running_order.lock().unwrap() = None;
        self.save_orders();
    }

    /// `cont`: the step goes on after a change of model or effort (`resume` is its conversation, `order` the
    /// owner's order it was doing, empty for an auto step).
    fn run_step(&self, order: &str, auto: bool, resume: Option<String>, cont: bool) {
        let (model, effort, level) = self.tuned(&sys::current_game(), auto);
        if self.pad_locked.swap(false, Ordering::SeqCst) {
            // the emulator gives the game back to the agent (the owner's buttons are let go)
            let _ = sys::send(&json!({"op": "pad", "release": true}), Duration::from_secs(10));
        }
        let game = sys::current_game();
        let dir = match sys::engine_output(&["--prepare", &game]) {
            Ok(out) => std::path::PathBuf::from(out.trim()),
            Err(e) => {
                self.add("×", &trf!("dossier de l'agent : {e}", "agent folder: {e}"), "red");
                std::thread::sleep(Duration::from_secs(30));
                return;
            }
        };
        let prompt = if cont && order.is_empty() {
            CONTINUE_PROMPT.to_string()
        } else if cont {
            format!("{CONTINUE_PROMPT}\n\nRappel de l'ordre du propriétaire que tu exécutais :\n{order}")
        } else if auto {
            order.to_string()
        } else if resume.is_some() {
            format!(
                "ORDRE IMMÉDIAT du propriétaire (ta commande en cours a été interrompue : vérifie l'état avec ./g state) :\n{order}\n\n\
                 Fais-le maintenant avec ./g, mets memoire.md à jour si utile, termine par une phrase."
            )
        } else {
            format!(
                "Ordre du propriétaire (prioritaire, à faire maintenant) :\n{order}\n\n\
                 Fais-le avec ./g, mets memoire.md à jour si utile, termine par une phrase."
            )
        };
        // a new conversation knows nothing of the orders given before (to another step, maybe another model): they
        // are said again in its first message, where they weigh more than at the end of the instructions
        let prompt = if resume.is_none() { format!("{prompt}{}", orders_reminder(&game, order)) } else { prompt };
        // (auto model / effort: the agent rates the next step; a continued conversation was asked already)
        let prompt = if level.is_some() && !cont { format!("{prompt}{LEVEL_ASK}") } else { prompt };
        // memoire.md is imported into every call of the step (its CLAUDE.md's @memoire.md): past the limit, the
        // step starts by condensing it (Emerald's had grown to 235 000 characters, a third of each call)
        let memory = std::fs::read_to_string(dir.join("memoire.md")).map(|t| t.chars().count()).unwrap_or(0);
        let prompt = if resume.is_none() && memory > MEMORY_LIMIT {
            format!(
                "{prompt}\n\nAVANT DE JOUER : memoire.md fait {memory} caractères (limite {MEMORY_LIMIT}) et il est relu à \
                 chaque commande. Condense-le d'abord sous {MEMORY_TARGET} caractères : garde l'état actuel, les ordres du \
                 propriétaire, les objectifs et les pièges ; supprime les étapes finies et ce qui est périmé (Read \
                 memoire.md, puis Edit)."
            )
        } else {
            prompt
        };
        if let Some(file) = std::env::var_os("CLAUDE_POKEMON_SNAPSHOT_PROMPT") {
            // test: the step's first message written to that file, and no Claude started
            let _ = std::fs::write(file, &prompt);
            return;
        }
        let root = sys::root();
        let excludes = json!([
            root.join("CLAUDE.md").to_string_lossy(),
            root.join("CLAUDE.md").to_string_lossy().replace('\\', "/"),
            // whatever the project folder is called
            format!("**/{}/CLAUDE.md", root.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default()),
            "**/.claude/CLAUDE.md",
            "**/.claude/RTK.md"
        ]);
        let settings = json!({"disableAllHooks": true, "claudeMdExcludes": excludes}).to_string();
        let session = resume.clone().unwrap_or_else(|| uuid::Uuid::new_v4().to_string());
        *self.session.lock().unwrap() = Some(session.clone());
        let mut cmd = Command::new(sys::claude_exe());
        cmd.args(["-p", &prompt, "--model", &model, "--effort", &effort])
            .args(["--tools", AGENT_TOOLS])
            .args(["--output-format", "stream-json", "--verbose", "--include-partial-messages"])
            // Opus thinking is streamed empty unless asked for: summaries are the feed's "~" lines
            .args(["--thinking-display", "summarized"])
            .args(["--permission-mode", "dontAsk", "--strict-mcp-config"])
            // no skills / slash commands: the PC's skill list (~35 000 characters) was sent with every call of the
            // step, and the agent plays with ./g only
            .arg("--disable-slash-commands")
            // the PC's hooks must not touch game commands; the developer notes are not for the agent
            .args(["--settings", &settings])
            .args(if resume.is_some() { ["--resume", session.as_str()] } else { ["--session-id", session.as_str()] })
            .args(["--allowedTools", "Bash(./g *)", "Read(./shots/*)", "Read(./memoire.md)", "Edit(./memoire.md)"])
            .args(["Read(./guide.md)", "Read(./guide/*)", "Read(./archive.md)"])
            .args(["--disallowedTools", "Read(../*.py)", "Read(../states/**)", "Grep", "Glob", "Write"])
            .args(["WebFetch", "WebSearch"])
            // a command at real speed can take a while (goto across a map, a whole battle)
            .env("BASH_DEFAULT_TIMEOUT_MS", "600000")
            .env("BASH_MAX_TIMEOUT_MS", "600000")
            .current_dir(&dir)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .creation_flags(sys::CREATE_NO_WINDOW);
        {
            let mut d = self.dash.lock().unwrap();
            d.run = Some(Run {
                model: model.clone(),
                effort: effort.clone(),
                order: if auto { "auto".into() } else { order.split_whitespace().collect::<Vec<_>>().join(" ") },
                t0: Some(Instant::now()),
                ..Default::default()
            });
            let kind = if cont {
                tr("même conversation, nouveau réglage", "same conversation, new setting")
            } else if auto {
                tr("étape auto", "auto step")
            } else if resume.is_some() {
                tr("ordre immédiat (même conversation)", "immediate order (same conversation)")
            } else {
                tr("ordre", "order")
            };
            let why = level.map(|l| trf!(" · auto : {}", " · auto: {}", level_name(l))).unwrap_or_default();
            d.add("►", &format!("{model} · effort {effort}{why} · {kind}"), "green");
        }
        let lv = level.map(|l| LEVELS[l].0).unwrap_or("-");
        sys::log(&format!("step start model={model} effort={effort} level={lv} auto={auto} order={:?}", &order.chars().take(200).collect::<String>()));
        let t0 = Instant::now();
        self.stopped.store(false, Ordering::SeqCst);
        let mut child = match cmd.spawn() {
            Ok(c) => c,
            Err(e) => {
                self.add("×", &trf!("claude introuvable : {e}", "claude not found: {e}"), "red");
                self.dash.lock().unwrap().run = None;
                std::thread::sleep(Duration::from_secs(30));
                return;
            }
        };
        let stdout = child.stdout.take().unwrap();
        let mut stderr = child.stderr.take().unwrap();
        let err_thread = std::thread::spawn(move || {
            let mut s = String::new();
            let _ = stderr.read_to_string(&mut s);
            s
        });
        *self.child.lock().unwrap() = Some(child);
        let mut fin = Value::Null;
        for line in BufReader::new(stdout).lines() {
            let Ok(line) = line else { break };
            let Ok(ev) = serde_json::from_str::<Value>(&line) else { continue };
            match ev["type"].as_str() {
                Some("result") => fin = ev,
                Some("rate_limit_event") => self.usage.on_rate_event(&ev["rate_limit_info"]),
                Some("stream_event") => self.on_stream_event(&ev["event"]),
                Some("assistant") => self.on_tool_uses(&ev, &model, &effort),
                Some("user") => self.on_tool_results(&ev),
                _ => {}
            }
        }
        let code = self.child.lock().unwrap().take().and_then(|mut c| c.wait().ok()).and_then(|s| s.code()).unwrap_or(-1);
        *self.session.lock().unwrap() = None;
        let err = err_thread.join().unwrap_or_default();
        let secs = t0.elapsed().as_secs_f64();
        let result = fin["result"]
            .as_str()
            .or(fin["subtype"].as_str())
            .map(str::to_string)
            .unwrap_or_else(|| err.chars().rev().take(300).collect::<Vec<_>>().into_iter().rev().collect());
        let cost = fin["total_cost_usd"].as_f64().unwrap_or(0.0);
        let ok = code == 0 && !fin["is_error"].as_bool().unwrap_or(false);
        // the agent's rating of the next step (asked while auto): out of the summary, kept for the game
        let (result, rated) = take_level(&result);
        // the model's context window, for the panel's gauge (Claude Code's result: modelUsage.<id>.contextWindow)
        if let Some(w) = fin["modelUsage"].as_object().and_then(|m| m.values().filter_map(|u| u["contextWindow"].as_u64()).max()) {
            self.st.lock().unwrap().0["ctx_window"][&model] = json!(w);
        }
        sys::log(&format!("step end code={code} {secs:.0}s cost={cost} result={:?}", result.chars().take(300).collect::<String>()));
        let run = self.dash.lock().unwrap().run.clone().unwrap_or_default();
        {
            let mut st = self.st.lock().unwrap();
            let (_, weighted) = usage::step_cost(&run, None);
            if cost > 0.0 && weighted > 0.0 {
                st.0["price_k"][&model] = json!(cost / weighted);
            }
            let day = chrono::Local::now().format("%Y-%m-%d").to_string();
            let d = &mut st.0["spend"][&day];
            *d = json!({"cost": d["cost"].as_f64().unwrap_or(0.0) + cost, "steps": d["steps"].as_u64().unwrap_or(0) + 1});
            add_step(&mut st.0["total"], cost, secs);
            // and the game's own (Statistiques: "total partie"; "total" above is every game's)
            add_step(&mut st.0["totals"][&game], cost, secs);
            st.save();
        }
        {
            let mut d = self.dash.lock().unwrap();
            d.close_partial();
            d.last = Some(Last {
                ok,
                cost,
                seconds: secs,
                result: result.split_whitespace().collect::<Vec<_>>().join(" "),
                ctx_max: run.ctx_max,
                new: run.input + run.cache_w,
                out: run.out,
                tools: run.tools,
            });
            d.run = None;
        }
        let quota = Regex::new(r"(?i)usage limit|limit reached|hit your .{0,20}limit|out of (extra )?usage|resets? (at )?\d").unwrap();
        let limited = quota.is_match(&result) || quota.is_match(&err);
        // (stopped on purpose to go on with a new model or effort: its conversation continues, no failure line)
        let retuned = self.orders.lock().unwrap().front().is_some_and(|(t, _)| t.starts_with(CONTINUE));
        if !limited && !retuned {
            // (a step stopped by the usage limit only gets the limit line below: Claude Code's sentence is English)
            self.add(if ok { "■" } else { "×" }, &format!("{secs:.0} s · {} · {result}", dollars(cost)), if ok { "green" } else { "red" });
        }
        self.usage.refresh();
        if result.contains("OBJECTIFS TERMINÉS") {
            // the agent says every goal of the game is reached (see the instructions): nothing left to play for
            self.st.lock().unwrap().set("auto", json!(false));
            self.add(
                "★",
                tr(
                    "OBJECTIFS TERMINÉS · Claude a fini tout ce qui était demandé dans ce jeu : mode auto arrêté (F2 pour le relancer, ou donne un ordre)",
                    "GOALS DONE · Claude finished everything asked in this game: auto mode stopped (F2 to restart it, or give an order)",
                ),
                "user",
            );
        }
        let refused = !ok && (account_refused(&result) || account_refused(&err));
        self.count_auto_failure(auto, run.g_ok > 0, limited || retuned || refused);
        self.rate_next(&game, rated, ok || limited || retuned || refused || self.stopped.load(Ordering::SeqCst));
        if refused {
            // (retrying cannot help, and it is not the game's fault: no level up, auto mode stops at once)
            self.st.lock().unwrap().set("auto", json!(false));
            self.add(
                "×",
                tr(
                    "MODE AUTO ARRÊTÉ · Claude Code ne peut pas utiliser ton compte Claude (abonnement à régler ou connexion perdue) : règle-le sur claude.ai, puis F2",
                    "AUTO MODE STOPPED · Claude Code cannot use your Claude account (subscription to settle or signed out): fix it on claude.ai, then F2",
                ),
                "red",
            );
            return;
        }
        if resume.is_some() && !ok && secs < 15.0 && !self.stopped.load(Ordering::SeqCst) {
            // the interrupted conversation could not be resumed: the order runs in a fresh step instead
            if order.is_empty() {
                self.add("◘", tr("reprise de la conversation impossible : une nouvelle étape part", "the conversation could not be resumed: a new step starts"), "yellow");
            } else {
                self.add("◘", tr("reprise de la conversation impossible : l'ordre part dans une nouvelle étape", "the conversation could not be resumed: the order goes in a new step"), "yellow");
                self.orders.lock().unwrap().push_front((order.to_string(), None));
            }
            return;
        }
        if limited {
            let said = format!("{result} {err}");
            // the reset of the limit that is full (the plan's own figures: a weekly reset can be days away), else
            // the hour Claude Code gives, else half an hour
            let until = self.usage.full_until(&model).or(parse_reset(&said)).unwrap_or(epoch() + 1800.0);
            *self.quota_until.lock().unwrap() = until;
            let en = en();
            let at = reset_text(until, en);
            let weekly = said.to_lowercase().contains("week");
            self.add(
                "×",
                &match (en, weekly) {
                    (true, true) => format!("Weekly Claude usage limit reached: paused until {at}"),
                    (true, false) => format!("Claude usage limit reached: paused until {at}"),
                    (false, true) => format!("Limite d'usage hebdomadaire de Claude atteinte : pause jusqu'à {at}"),
                    (false, false) => format!("Limite d'usage Claude atteinte : pause jusqu'à {at}"),
                },
                "yellow",
            );
        } else if !ok && auto && !self.stopped.load(Ordering::SeqCst) {
            std::thread::sleep(Duration::from_secs(30)); // don't hammer on repeated failures
        }
    }

    /// The (model, effort) a step gets, and its difficulty level when the model or the effort is "auto" (`LEVELS`):
    /// the game's recorded level, at least "normale" for an owner's order (`auto` false).
    pub fn tuned(&self, game: &str, auto: bool) -> (String, String, Option<usize>) {
        let st = self.st.lock().unwrap();
        let (model, effort) = (st.str("model"), st.str("effort"));
        if model != AUTO && effort != AUTO {
            return (model, effort, None);
        }
        let saved = st.0["level"][game].as_str().and_then(|n| LEVELS.iter().position(|l| l.0 == n)).unwrap_or(LEVEL_DEFAULT);
        let level = if auto { saved } else { saved.max(LEVEL_DEFAULT) };
        let (_, _, m, e) = LEVELS[level];
        let model = if model == AUTO { m.to_string() } else { model };
        let effort = if effort == AUTO { e.to_string() } else { effort };
        (model, effort, Some(level))
    }

    /// After a step: the game's level for the next one: the agent's rating, else one level up after a failed step
    /// (`fine`: it ended well, or was stopped on purpose / by the usage limit), else unchanged. Said in the feed when it
    /// changes, while auto.
    fn rate_next(&self, game: &str, rated: Option<usize>, fine: bool) {
        let mut st = self.st.lock().unwrap();
        let auto = st.str("model") == AUTO || st.str("effort") == AUTO;
        let old = st.0["level"][game].as_str().and_then(|n| LEVELS.iter().position(|l| l.0 == n)).unwrap_or(LEVEL_DEFAULT);
        let new = match rated {
            Some(l) => l,
            None if !fine => (old + 1).min(LEVELS.len() - 1),
            None => return,
        };
        st.0["level"][game] = json!(LEVELS[new].0);
        st.save();
        drop(st);
        if auto && new != old {
            let (model, effort, _) = self.tuned(game, true);
            let name = level_name(new);
            self.add("◘", &trf!("prochaine étape : {name} → {model} · effort {effort}", "next step: {name} → {model} · effort {effort}"), "mag");
        }
    }

    /// After a step: a step in which a `./g` command got through clears the count; an auto step in which none did
    /// adds one, and AUTO_FAIL_LIMIT of them in a row stop auto mode (said in the feed). `skip`: a step cut by the
    /// usage limit or by a change of model or effort, which says nothing about the game (a step the owner stopped
    /// neither).
    fn count_auto_failure(&self, auto: bool, played: bool, skip: bool) {
        if skip || self.stopped.load(Ordering::SeqCst) {
            return;
        }
        let (n, stop) = next_fail_count(self.auto_fails.load(Ordering::SeqCst), auto, played);
        self.auto_fails.store(if stop { 0 } else { n }, Ordering::SeqCst);
        if !stop {
            return;
        }
        self.st.lock().unwrap().set("auto", json!(false));
        self.add(
            "×",
            &trf!(
                "MODE AUTO ARRÊTÉ · {n} étapes de suite sans aucune commande ./g réussie : regarde les dernières erreurs du fil, puis F2 pour relancer",
                "AUTO MODE STOPPED · {n} steps in a row without a single ./g command getting through: look at the last errors in the feed, then F2 to restart",
            ),
            "red",
        );
    }

    /// A `./g` command the agent runs: its tool id, to know its result (count_auto_failure).
    fn note_g_call(&self, item: &Value) {
        let cmd = item["input"]["command"].as_str().unwrap_or("");
        if !cmd.contains("./g") {
            return;
        }
        if let Some(r) = self.dash.lock().unwrap().run.as_mut() {
            r.g_calls.push(item["id"].as_str().unwrap_or("").to_string());
        }
    }

    /// The result of a tool call: one of the step's `./g` commands that got through (no error, no ERROR line, no
    /// Python crash) is counted.
    fn note_g_result(&self, item: &Value, text: &str) {
        if g_result_failed(item["is_error"].as_bool().unwrap_or(false), text) {
            return;
        }
        let id = item["tool_use_id"].as_str().unwrap_or("");
        if let Some(r) = self.dash.lock().unwrap().run.as_mut() {
            if r.g_calls.iter().any(|c| c == id) {
                r.g_ok += 1;
            }
        }
    }

    fn on_stream_event(&self, ev: &Value) {
        let mut d = self.dash.lock().unwrap();
        let Dash { run, .. } = &mut *d;
        let Some(r) = run.as_mut() else { return };
        match ev["type"].as_str() {
            Some("message_start") => {
                let u = &ev["message"]["usage"];
                let g = |k: &str| u[k].as_u64().unwrap_or(0);
                r.turns += 1;
                r.input += g("input_tokens");
                r.cache_r += g("cache_read_input_tokens");
                r.cache_w += g("cache_creation_input_tokens");
                r.ctx = g("input_tokens") + g("cache_read_input_tokens") + g("cache_creation_input_tokens");
                r.ctx_max = r.ctx_max.max(r.ctx);
                r.out_msg = 0;
            }
            Some("message_delta") => {
                let out = ev["usage"]["output_tokens"].as_u64().unwrap_or(0);
                r.out += out.saturating_sub(r.out_msg);
                r.out_msg = out;
            }
            Some("content_block_start") if ev["content_block"]["type"] == "tool_use" => r.tools += 1,
            Some("content_block_delta") => {
                let delta = &ev["delta"];
                match delta["type"].as_str() {
                    Some("text_delta") => d.stream(delta["text"].as_str().unwrap_or(""), "text"),
                    Some("thinking_delta") => d.stream(delta["thinking"].as_str().unwrap_or(""), "think"),
                    _ => {}
                }
            }
            _ => {}
        }
    }

    /// The agent edits its memory (Edit: old_string -> new_string, replace_all; MultiEdit: a list of those): the
    /// feed line says how many lines went and came, the lines themselves are kept with it (folded under the line,
    /// and in the recording's note, so a replay shows the same).
    fn on_edit(&self, inp: &Value) {
        let file = inp["file_path"]
            .as_str()
            .and_then(|p| p.replace('\\', "/").rsplit('/').next().map(str::to_string))
            .filter(|f| !f.is_empty())
            .unwrap_or_else(|| "memoire.md".to_string());
        let edits: Vec<&Value> = match inp["edits"].as_array() {
            Some(list) => list.iter().collect(),
            None => vec![inp],
        };
        let mut diff: Diff = Vec::new();
        let mut everywhere = false;
        for e in edits {
            let d = crate::model::line_diff(e["old_string"].as_str().unwrap_or(""), e["new_string"].as_str().unwrap_or(""));
            if !d.is_empty() && !diff.is_empty() {
                diff.push(('…', String::new()));
            }
            diff.extend(d);
            everywhere |= e["replace_all"].as_bool().unwrap_or(false);
        }
        let (plus, minus) = (diff.iter().filter(|d| d.0 == '+').count(), diff.iter().filter(|d| d.0 == '-').count());
        let mut spans = vec![span(trf!("Met à jour {file}", "Updates {file}"), col::BLUE)];
        if diff.is_empty() {
            spans.push(span(tr("  (aucun changement)", "  (no change)"), col::DIM));
        } else {
            spans.push(span(format!("  +{plus}"), col::GREEN));
            spans.push(span(format!(" −{minus}"), col::RED));
        }
        if everywhere {
            spans.push(span(tr(" (partout)", " (every occurrence)"), col::DIM));
        }
        self.dash.lock().unwrap().add_edit("»", "blue", spans, diff);
    }

    pub(crate) fn on_tool_uses(&self, ev: &Value, model: &str, effort: &str) {
        for item in ev["message"]["content"].as_array().into_iter().flatten() {
            if item["type"] != "tool_use" {
                continue;
            }
            let inp = &item["input"];
            match item["name"].as_str().unwrap_or("") {
                "Bash" => {
                    self.note_g_call(item);
                    self.add("♦", inp["command"].as_str().unwrap_or(""), "cyan")
                }
                "Read" => self.on_read(inp, model, effort),
                "Edit" | "MultiEdit" => self.on_edit(inp),
                other => self.add("♦", &format!("{other} {}", inp.to_string().chars().take(200).collect::<String>()), "cyan"),
            }
        }
    }

    /// The agent reads a file: a screenshot it looks at (with the model and effort), or a text file.
    fn on_read(&self, inp: &Value, model: &str, effort: &str) {
        let path = shown_path(inp["file_path"].as_str().unwrap_or(""));
        let low = path.to_lowercase();
        if [".webp", ".png", ".jpg", ".jpeg", ".gif"].iter().any(|e| low.ends_with(e)) {
            self.add("◘", &trf!("Claude {} effort {effort} analyse {path}", "Claude {} effort {effort} looks at {path}", self.model_name(model)), "mag");
        } else {
            self.add("»", &trf!("lit {path}", "reads {path}"), "blue");
        }
    }

    /// A tool result's text (its parts' texts joined); its images go to the feed on the way.
    fn result_text(&self, c: &Value) -> String {
        let Some(parts) = c.as_array() else { return c.as_str().unwrap_or("").to_string() };
        for x in parts {
            if x["type"] != "image" {
                continue;
            }
            if let Some((rgba, w, h)) = decode_image(x["source"]["data"].as_str().unwrap_or("")) {
                self.dash.lock().unwrap().add_image(rgba, w, h);
            }
        }
        parts.iter().filter_map(|x| x["text"].as_str()).collect::<Vec<_>>().join(" ")
    }

    fn on_tool_results(&self, ev: &Value) {
        for item in ev["message"]["content"].as_array().into_iter().flatten() {
            if item["type"] != "tool_result" {
                continue;
            }
            let text = self.result_text(&item["content"]);
            self.note_g_result(item, &text);
            if text.trim().is_empty() {
                continue;
            }
            if item["is_error"].as_bool().unwrap_or(false) {
                self.add("←", &text.chars().take(1200).collect::<String>(), "red");
                continue;
            }
            let lang = self.st.lock().unwrap().str("lang");
            let spans = short_result(&text, &lang);
            if !spans.is_empty() {
                self.dash.lock().unwrap().add_spans("←", "result", spans);
            }
        }
    }
}

/// A level's name in the window's language.
pub fn level_name(l: usize) -> &'static str {
    tr(LEVELS[l].0, LEVELS[l].1)
}

/// The agent's last line "Niveau prochaine étape : difficile" taken out of a step's summary: (the summary without
/// it, the level). Markdown around it, accents and case do not matter; only a line near the end counts.
pub fn take_level(result: &str) -> (String, Option<usize>) {
    let re = Regex::new(r"(?im)^[\s*_`>-]*niveau(?: de la)? prochaine [ée]tape[\s*_`]*:[\s*_`]*([a-zéèê]+)[\s*_`.]*$").unwrap();
    let tail_from = result.char_indices().rev().nth(400).map(|(i, _)| i).unwrap_or(0);
    let Some(c) = re.captures_iter(result).filter(|c| c.get(0).unwrap().start() >= tail_from).last() else {
        return (result.to_string(), None);
    };
    let word = c[1].to_lowercase().replace(['é', 'è', 'ê'], "e");
    let level = LEVELS.iter().position(|l| l.0.replace('é', "e") == word || l.1 == word);
    let m = c.get(0).unwrap();
    let rest = format!("{}{}", &result[..m.start()], &result[m.end()..]);
    (rest.trim_end().to_string(), level)
}

/// The emulator's command for the stylus: down at that pixel, or lifted.
fn stylus_cmd(at: Option<(i64, i64)>) -> Value {
    match at {
        Some((x, y)) => json!({"op": "stylus", "down": true, "x": x, "y": y}),
        None => json!({"op": "stylus", "down": false}),
    }
}

/// A `./g` result that did not get through: the tool's error (non-zero exit), the command's own ERROR line (busy,
/// usage), a Python crash.
fn g_result_failed(is_error: bool, text: &str) -> bool {
    is_error || text.trim_start().starts_with("ERROR") || text.contains("Traceback (most recent call last)")
}

/// The count of auto steps in a row that played nothing, after a step (`played`: one of its `./g` commands got
/// through), and whether auto mode stops now. An owner's order that played nothing leaves the count as it is.
fn next_fail_count(n: u64, auto: bool, played: bool) -> (u64, bool) {
    if played {
        return (0, false);
    }
    if !auto {
        return (n, false);
    }
    (n + 1, n + 1 >= AUTO_FAIL_LIMIT)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_unusable_account_is_told_apart() {
        // (Claude Code's sentence of 8 December 2026, the Crystal run that stopped)
        assert!(account_refused("Claude Code can't use your Claude subscription, usually because a payment is past due · Pay or renew at https://claude.ai/settings/billing (if you just paid, try again shortly), or use an Anthropic API key instead"));
        assert!(account_refused("Invalid API key · Please run /login"));
        assert!(!account_refused("Claude usage limit reached|1765200000"));
        assert!(!account_refused("Soporifik est passé du niveau 19 au niveau 20."));
    }

    #[test]
    fn a_ds_answer_quotes_what_was_read() {
        let text = "Route 203 (0:52) x=1 y=2 facing up | $600 badges=1 dex=5 battle=0\n\
                    >> 3 appui(s) sur A, le dialogue est fini\n  OUISTICRAM (Feu) L9 28/28 | Griffe 35/35\n\
                    screen:\n  |Salut ! Je m'appelle Ren-|\n  |né. Tu viens de Littorella ?|\ngrid (@=me N=npc #=block):\n  ..@..";
        let shown: String = short_result(text, "fr").iter().map(|s| s.text.as_str()).collect();
        assert!(shown.contains(">> 3 appui(s) sur A, le dialogue est fini | lu : Salut ! Je m'appelle Renné. Tu viens de Littorella ?"), "{shown}");
        // (a Game Boy box, drawn: not a quote; a message that quotes already: not twice)
        let gb = ">> pressed A 5 times | lu : Bonjour\nscreen:\n  |┌────┐|\n  |│Bonjour│|";
        let shown: String = short_result(gb, "fr").iter().map(|s| s.text.as_str()).collect();
        assert_eq!(shown.matches("lu :").count(), 1, "{shown}");
        let gb = ">> walked 3\nscreen:\n  |┌────┐|\n  |│Bonjour│|";
        let shown: String = short_result(gb, "fr").iter().map(|s| s.text.as_str()).collect();
        assert!(!shown.contains("lu :"), "{shown}");
    }

    #[test]
    fn auto_stops_after_the_limit_of_steps_that_played_nothing() {
        let mut n = 0;
        for i in 1..=AUTO_FAIL_LIMIT {
            let (m, stop) = next_fail_count(n, true, false);
            assert_eq!((m, stop), (i, i == AUTO_FAIL_LIMIT));
            n = m;
        }
    }

    #[test]
    fn a_step_that_played_clears_the_count() {
        assert_eq!(next_fail_count(AUTO_FAIL_LIMIT - 1, true, true), (0, false));
        assert_eq!(next_fail_count(AUTO_FAIL_LIMIT - 1, false, true), (0, false));
        // an owner's order that played nothing neither counts nor clears
        assert_eq!(next_fail_count(AUTO_FAIL_LIMIT - 1, false, false), (AUTO_FAIL_LIMIT - 1, false));
    }

    #[test]
    fn g_results() {
        // what 1.2.0's ./g printed on every call, and the busy answer of 29 November
        assert!(g_result_failed(true, "Traceback (most recent call last):\n  File \"play.py\", line 264, in main\nNameError: name 'op' is not defined"));
        assert!(g_result_failed(false, "Traceback (most recent call last):\nNameError"));
        assert!(g_result_failed(false, "ERROR busy: another command is running"));
        assert!(!g_result_failed(false, "Pallet Town (0) x=0 y=0 facing down | $0 badges=0"));
        assert!(!g_result_failed(false, "ok"));
    }

    #[test]
    fn a_map_answer_shows_its_size_not_its_column_numbers() {
        let state = "Route 1 (12) x=5 y=7 facing down | $300 badges=0 dex=2 battle=0";
        let map = ">>     0         1\n    0123456789012\n  0 ....#########\n  1 ..@..........\n  2 .............\n\" = hautes herbes";
        let got: String = short_result(&format!("{state}\n{map}"), "fr").iter().map(|s| s.text.as_str()).collect();
        assert_eq!(got, format!("{state}\n>> carte de la zone : 13 × 3 cases"));
        assert_eq!(map_summary(&[">>     0         1", "    0123456789012"], 0, "en").as_deref(), Some(">> area map: 13 × 0 tiles"));
        // (a message of numbers that is not a map stays as it is)
        assert_eq!(map_summary(&[">> 12 34", "fin"], 0, "fr"), None);
    }

    #[test]
    fn the_next_steps_level_is_read_from_the_last_line() {
        let (rest, l) = take_level("Lugia est capturé.\n\n**Niveau prochaine étape : difficile**");
        assert_eq!((rest.as_str(), l), ("Lugia est capturé.", Some(2)));
        assert_eq!(take_level("Rien.\nNiveau prochaine etape: Bloque.").1, Some(3));
        assert_eq!(take_level("Rien.\n`Niveau de la prochaine étape : routine`").1, Some(0));
        assert_eq!(take_level("ok\nNiveau prochaine étape : normale").1, Some(1));
        // (none, an unknown word, or a line far from the end: no level, the text unchanged)
        assert_eq!(take_level("Pas d'Entei cette étape."), ("Pas d'Entei cette étape.".to_string(), None));
        assert_eq!(take_level("x\nNiveau prochaine étape : facile").1, None);
        let far = format!("Niveau prochaine étape : difficile\n{}", "a".repeat(600));
        assert_eq!(take_level(&far).1, None);
    }
}

/// Adds a step's cost, its seconds and one step to a running total of the settings ("total", "totals").
fn add_step(t: &mut Value, cost: f64, secs: f64) {
    *t = json!({"cost": t["cost"].as_f64().unwrap_or(0.0) + cost, "steps": t["steps"].as_u64().unwrap_or(0) + 1,
                "seconds": t["seconds"].as_f64().unwrap_or(0.0) + secs});
}

fn decode_image(b64: &str) -> Option<(Vec<u8>, usize, usize)> {
    let bytes = base64::engine::general_purpose::STANDARD.decode(b64).ok()?;
    let img = image::load_from_memory(&bytes).ok()?.to_rgba8();
    let (w, h) = (img.width() as usize, img.height() as usize);
    Some((img.into_raw(), w, h))
}

/// A file the agent reads, as the feed shows it: from the project folder, with forward slashes
/// (agent/rouge/shots/screenshot-20261116-213455.webp).
fn shown_path(file: &str) -> String {
    let p = file.replace('\\', "/");
    let root = sys::root().to_string_lossy().replace('\\', "/");
    if let Some(rest) = p.strip_prefix(&format!("{root}/")) {
        return rest.to_string();
    }
    if p.contains(":/") || p.starts_with('/') {
        return p;
    }
    format!("agent/{}/{}", sys::current_game(), p.trim_start_matches("./"))
}

/// 2nd, 3rd, 4th, 11th, 21st...
fn ordinal(n: u64) -> String {
    let end = match (n % 10, n % 100) {
        (_, 11..=13) => "th",
        (1, _) => "st",
        (2, _) => "nd",
        (3, _) => "rd",
        _ => "th",
    };
    format!("{n}{end}")
}

/// The hour a pause ends, for the feed: 21:00, or 9:00 PM in English (with the day when it is not today).
fn reset_text(until: f64, en: bool) -> String {
    let Some(d) = chrono::DateTime::from_timestamp(until as i64, 0).map(|d| d.with_timezone(&chrono::Local)) else { return String::new() };
    let today = d.date_naive() == chrono::Local::now().date_naive();
    match (en, today) {
        (true, true) => d.format("%-I:%M %p").to_string(),
        (true, false) => d.format("%a %-I:%M %p").to_string(),
        (false, true) => d.format("%H:%M").to_string(),
        (false, false) => {
            use chrono::Datelike;
            let days = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
            format!("{} {}", days[d.weekday().num_days_from_monday() as usize], d.format("%H:%M"))
        }
    }
}

/// Useful lines of a ./g answer (status line, >> message, enemy; no team, screen or grid), coloured.
fn short_result(text: &str, lang: &str) -> Vec<Span> {
    let grid = Regex::new(r"^[.#@N]{10}$").unwrap();
    let mut out: Vec<Span> = Vec::new();
    let mut n = 0;
    // (the ENEMY lines already shown in this answer: chained `./g a && ./g b` each print theirs; the same line
    // again says nothing, a change of HP is kept)
    let mut enemies: Vec<&str> = Vec::new();
    let raw: Vec<&str> = text.lines().collect();
    let lines: Vec<String> = (0..raw.len()).map(|i| map_summary(&raw, i, lang).unwrap_or_else(|| raw[i].trim().to_string())).collect();
    let said = screen_said(&lines);
    for (i, s) in lines.iter().map(String::as_str).enumerate() {
        if s.is_empty() || s.starts_with("screen:") || s.starts_with("grid") || s.starts_with('|') || grid.is_match(s) {
            continue;
        }
        if n > 0 && !(s.starts_with(">>") || s.starts_with("ENEMY") || s.starts_with("ERROR")) {
            continue; // team lines: shown in the Partie panel
        }
        if s.starts_with("ENEMY") {
            if enemies.contains(&s) {
                continue;
            }
            enemies.push(s);
        }
        if n == 4 {
            break;
        }
        let c = if s.starts_with(">>") {
            col::YELLOW
        } else if s.starts_with("ENEMY") || s.starts_with("ERROR") {
            col::RED
        } else {
            col::RESULT
        };
        if n > 0 {
            out.push(span("\n", c));
        }
        match &said {
            Some((at, lu)) if *at == i => out.push(span(&format!("{s} | lu : {lu}"), c)),
            _ => out.push(span(s, c)),
        }
        n += 1;
    }
    out
}

/// The dialogue a DS game's answer read (its `screen:` block: the texts the game wrote during the command, read in
/// memory), as one line for the feed's "lu :" (Gen 1-3 put it in the message themselves; the DS answers keep it in
/// that block only, the agent reads it once): (the index of the ">>" line it goes with, the text). None for a Game
/// Boy box (its frame drawn: ┌ │ └), or when that message already quotes what was read.
fn screen_said(lines: &[String]) -> Option<(usize, String)> {
    let at = lines.iter().position(|s| s == "screen:")?;
    let msg = lines[..at].iter().rposition(|s| s.starts_with(">>"))?;
    if lines[msg].contains("| lu :") {
        return None;
    }
    let block: Vec<&str> = lines[at + 1..].iter().map(String::as_str).take_while(|s| s.starts_with('|')).map(|s| s.trim_matches('|').trim()).collect();
    if block.is_empty() || block.iter().any(|s| s.contains(['┌', '│', '└', '─'])) {
        return None;
    }
    let mut out = String::new();
    for s in block.iter().filter(|s| s.chars().filter(|c| c.is_alphanumeric()).count() >= 2) {
        // (a word cut by a hyphen at a line's end joined back, as the engine's quote_lines does)
        if out.ends_with('-') && out[..out.len() - 1].chars().last().is_some_and(char::is_alphabetic) {
            out.pop();
        } else if !out.is_empty() {
            out.push(' ');
        }
        out.push_str(s);
    }
    (!out.is_empty()).then_some((msg, out))
}

/// A map answer (`./g map`): its message starts with the column numbers, the tens' line (">>     0         1  ...")
/// then the units' ("    0123456789..."), over the numbered rows. Alone in the feed the tens' line says nothing: at
/// line `i`, such a tens' line gives instead ">> carte de la zone : W × H cases" (the rows counted after it).
fn map_summary(lines: &[&str], i: usize, lang: &str) -> Option<String> {
    let tens = lines[i].trim().strip_prefix(">>")?;
    if tens.trim().is_empty() || !tens.chars().all(|c| c.is_ascii_digit() || c == ' ') {
        return None;
    }
    let units = lines.get(i + 1)?.trim();
    if units.len() < 2 || !units.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    let row = Regex::new(r"^\s*\d{1,3} \S").unwrap();
    let h = lines[i + 2..].iter().take_while(|l| row.is_match(l)).count();
    let w = units.len();
    Some(match lang {
        "en" => format!(">> area map: {w} × {h} tiles"),
        _ => format!(">> carte de la zone : {w} × {h} cases"),
    })
}

/// A failed step's text saying Claude Code cannot use the account (subscription unpaid or ended, signed out, API key
/// refused): no step can run until the owner fixes it, and it says nothing about the game.
fn account_refused(text: &str) -> bool {
    Regex::new(r"(?i)can.t use your claude subscription|payment is past due|claude\.ai/settings/billing|credit balance is too low|invalid api key|not logged in|please run /login|authentication_error|oauth token (has )?expired")
        .unwrap()
        .is_match(text)
}

/// Usage-limit reset time from Claude Code's message, as an epoch.
fn parse_reset(text: &str) -> Option<f64> {
    if let Some(m) = Regex::new(r"\|(\d{10})\b").unwrap().captures(text) {
        return m[1].parse().ok();
    }
    let re = Regex::new(r"(?i)resets?\s+(?:at\s+)?(?:[A-Za-z]{3}[a-z]*\.?\s+\d{1,2},?\s+(?:at\s+)?)?(\d{1,2})(?::(\d\d))?\s*(am|pm)?").unwrap();
    let m = re.captures(text)?;
    let mut hour: u32 = m[1].parse::<u32>().ok()? % 24;
    let minute: u32 = m.get(2).and_then(|x| x.as_str().parse().ok()).unwrap_or(0);
    if let Some(ap) = m.get(3) {
        hour = hour % 12 + if ap.as_str().eq_ignore_ascii_case("pm") { 12 } else { 0 };
    }
    let now = chrono::Local::now();
    let mut when = now.date_naive().and_hms_opt(hour, minute, 0)?.and_local_timezone(chrono::Local).single()?;
    if when <= now {
        when += chrono::Duration::days(1);
    }
    Some(when.timestamp() as f64)
}

/// states/<game>/resume.json: what the game menu shows about this game (where, badges, team).
fn save_resume(g: &Value) {
    let Some(name) = g["game"].as_str() else { return };
    let party: Vec<Value> = g["party"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|m| json!([m["nick"].as_str().filter(|s| !s.is_empty()).or(m["species"].as_str()), m["level"]]))
        .collect();
    let badges = g["badges"].as_array().map(|b| b.len()).unwrap_or(0);
    let time = chrono::Local::now().format("%d/%m/%Y %H:%M").to_string();
    let resume = json!({
        "map": g["map"], "badges": badges, "league": g["league"], "dex": g["dex_owned"], "player": g["player"],
        "party": party, "playtime": g["playtime"], "time": time
    });
    let _ = std::fs::write(sys::root().join("states").join(name).join("resume.json"), resume.to_string());
}
