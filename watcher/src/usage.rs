//! Claude subscription usage: session (5 h) and weekly limits, extra usage credits.
//!
//! Source: the endpoint Claude Code's /usage reads, with the Claude Code login of this PC
//! (~/.claude/.credentials.json). The token stays in memory and only goes to that endpoint (and to the
//! models list, read once at start for the F4 menu); it is never
//! refreshed here (Claude Code does that when the agent runs). Between two reads, the agent's
//! `rate_limit_event`s update the figures; the running step's cost is estimated from its tokens.

use crate::model::Run;
use chrono::{DateTime, Local, TimeZone};
use serde_json::Value;
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

const URL: &str = "https://api.anthropic.com/api/oauth/usage";
const MODELS_URL: &str = "https://api.anthropic.com/v1/models?limit=100";
// (every 2 min: the endpoint answers HTTP 429 when read too often; seen 2026-11-26 with a read a minute, the session
// row gone; the agent's rate_limit_events fill in between)
const EVERY: Duration = Duration::from_secs(120);

#[derive(Clone)]
pub struct Window {
    pub pct: f64,
    pub resets: Option<DateTime<Local>>,
}

#[derive(Clone)]
pub struct Credits {
    pub used: f64,
    pub limit: Option<f64>,
    pub currency: String,
}

#[derive(Default, Clone)]
pub struct Figures {
    pub session: Option<Window>,
    pub week: Option<Window>,
    /// weekly limits of one model family (name as the plan gives it: "Fable"), shown while that model plays
    pub scoped: Vec<(String, Window)>,
    pub credits: Option<Credits>,
    pub overage: bool,
    pub error: String,
    pub read_at: Option<std::time::Instant>,
    /// reads that failed in a row (0 once one answered)
    pub tries: u32,
    /// the endpoint's Retry-After of its last refusal (seconds)
    pub retry_after: Option<u64>,
}

#[derive(Default)]
pub struct Usage {
    pub figures: Mutex<Figures>,
    wake: (Mutex<bool>, Condvar),
}

impl Usage {
    pub fn start(self: &Arc<Self>) {
        if std::env::var_os("CLAUDE_POKEMON_SNAPSHOT").is_some() {
            // a test window never reads the endpoint (its reads add to the live window's and bring HTTP 429);
            // CLAUDE_POKEMON_SNAPSHOT_USAGE="51,93" shows those figures (session ends in 2 h, week in 4 days)
            if let Ok(v) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_USAGE") {
                let p: Vec<f64> = v.split(',').filter_map(|n| n.trim().parse().ok()).collect();
                let now = Local::now();
                let mut f = self.figures.lock().unwrap();
                f.session = p.first().map(|&pct| Window { pct, resets: Some(now + chrono::Duration::hours(2)) });
                f.week = p.get(1).map(|&pct| Window { pct, resets: Some(now + chrono::Duration::days(4)) });
                f.read_at = Some(std::time::Instant::now());
            }
            return;
        }
        let me = self.clone();
        std::thread::spawn(move || loop {
            me.read();
            // a read that failed is tried again a little later each time: 4 s, 8 s, 16 s, 32 s, then every 2 min;
            // a refusal for asking too often (HTTP 429) waits longer: what the endpoint says (Retry-After), else
            // 1, 2, 4, 8 then 15 min (retrying every few seconds kept it refusing)
            let (tries, busy, after) = {
                let f = me.figures.lock().unwrap();
                (f.tries, f.error == "HTTP 429", f.retry_after)
            };
            let wait = if tries == 0 {
                EVERY
            } else if busy {
                Duration::from_secs(after.unwrap_or(0).max((60u64 << (tries - 1).min(4)).min(900)))
            } else {
                EVERY.min(Duration::from_secs(2u64 << tries.min(5)))
            };
            let (lock, cv) = &me.wake;
            let mut woken = lock.lock().unwrap();
            if !*woken {
                woken = cv.wait_timeout(woken, wait).unwrap().0;
            }
            *woken = false;
        });
    }

    pub fn refresh(&self) {
        let (lock, cv) = &self.wake;
        *lock.lock().unwrap() = true;
        cv.notify_all();
    }

    fn read(&self) {
        match fetch() {
            Ok(data) => {
                let extra = &data["extra_usage"];
                let scale = 10f64.powi(extra["decimal_places"].as_i64().unwrap_or(2) as i32);
                let mut f = self.figures.lock().unwrap();
                // the session (5 h) can come back empty (seen 2026-11-26: the row went away mid-game): then the
                // `limits` list's session entry; else the last one read while its window still runs; else 0 % (no
                // window open: the next message starts one)
                let listed = data["limits"].as_array().into_iter().flatten().find(|l| {
                    let kind = l["kind"].as_str().unwrap_or("");
                    kind.contains("five_hour") || kind.contains("session")
                });
                let still = f.session.clone().filter(|w| w.resets.is_some_and(|r| r > Local::now()));
                f.session = window(&data["five_hour"])
                    .or_else(|| listed.and_then(|l| Some(Window { pct: l["percent"].as_f64()?, resets: local(&l["resets_at"]) })))
                    .or(still)
                    .or(Some(Window { pct: 0.0, resets: None }));
                f.week = window(&data["seven_day"]).or_else(|| f.week.clone().filter(|w| w.resets.is_some_and(|r| r > Local::now())));
                f.scoped = data["limits"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter(|l| l["kind"] == "weekly_scoped")
                    .filter_map(|l| {
                        let name = l["scope"]["model"]["display_name"].as_str()?.to_string();
                        Some((name, Window { pct: l["percent"].as_f64()?, resets: local(&l["resets_at"]) }))
                    })
                    .collect();
                f.credits = if extra["is_enabled"].as_bool().unwrap_or(false) {
                    Some(Credits {
                        used: extra["used_credits"].as_f64().unwrap_or(0.0) / scale,
                        limit: extra["monthly_limit"].as_f64().filter(|x| *x > 0.0).map(|x| x / scale),
                        currency: extra["currency"].as_str().unwrap_or("USD").to_string(),
                    })
                } else {
                    None
                };
                f.overage = [&f.session, &f.week].iter().any(|w| w.as_ref().is_some_and(|w| w.pct >= 100.0));
                f.read_at = Some(std::time::Instant::now());
                f.error.clear();
                f.tries = 0;
            }
            Err((e, after)) => {
                let mut f = self.figures.lock().unwrap();
                f.error = e;
                f.retry_after = after;
                f.tries += 1;
            }
        }
    }

    /// The weekly limit of this model's family, when the plan has one ("Fable" for fable / claude-fable-5-2).
    pub fn scoped_for(&self, model: &str) -> Option<(String, Window)> {
        let m = model.to_lowercase();
        self.figures.lock().unwrap().scoped.iter().find(|(name, _)| m.contains(&name.to_lowercase())).cloned()
    }

    /// When the limit that is full gives way (epoch): the latest reset among the full ones (session, week, this
    /// model's own weekly limit); None when none reads full.
    pub fn full_until(&self, model: &str) -> Option<f64> {
        let scoped = self.scoped_for(model).map(|(_, w)| w);
        let f = self.figures.lock().unwrap();
        [f.session.clone(), f.week.clone(), scoped]
            .into_iter()
            .flatten()
            .filter(|w| w.pct >= 99.5)
            .filter_map(|w| w.resets.map(|d| d.timestamp() as f64))
            .filter(|t| *t > crate::model::epoch())
            .fold(None, |a: Option<f64>, t| Some(a.map_or(t, |x| x.max(t))))
    }

    /// `rate_limit_event` of the agent's stream: {rateLimitType, utilization 0..1, resetsAt, isUsingOverage}.
    pub fn on_rate_event(&self, info: &Value) {
        let mut f = self.figures.lock().unwrap();
        f.overage = info["isUsingOverage"].as_bool().unwrap_or(false);
        let Some(u) = info["utilization"].as_f64() else { return };
        let w = Window { pct: u * 100.0, resets: local(&info["resetsAt"]) };
        match info["rateLimitType"].as_str() {
            Some("five_hour") => f.session = Some(w),
            Some("seven_day") => f.week = Some(w),
            _ => {}
        }
    }
}

fn token() -> Result<String, String> {
    let home = std::env::var_os("USERPROFILE").ok_or("no home")?;
    let cred = std::fs::read_to_string(std::path::Path::new(&home).join(".claude").join(".credentials.json"))
        .map_err(|_| crate::model::tr("pas de connexion Claude Code", "no Claude Code login").to_string())?;
    let cred: Value = serde_json::from_str(&cred).map_err(|_| crate::model::tr("identifiants illisibles", "unreadable credentials").to_string())?;
    Ok(cred["claudeAiOauth"]["accessToken"].as_str().ok_or(crate::model::tr("pas de jeton", "no token"))?.to_string())
}

fn fetch() -> Result<Value, (String, Option<u64>)> {
    get_with(URL)
}

/// The models this Claude login may use, newest first: (id, display name). Read-only, same token.
pub fn models() -> Result<Vec<(String, String)>, String> {
    let v = get(MODELS_URL)?;
    let list: Vec<(String, String)> = v["data"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter_map(|m| {
                    let id = m["id"].as_str()?.to_string();
                    let name = m["display_name"].as_str().unwrap_or(&id).to_string();
                    Some((id, name))
                })
                .collect()
        })
        .unwrap_or_default();
    if list.is_empty() {
        return Err(crate::model::tr("liste vide", "empty list").into());
    }
    Ok(list)
}

fn get(url: &str) -> Result<Value, String> {
    get_with(url).map_err(|e| e.0)
}

/// GET with the Claude Code login: the answer, or (the error, the Retry-After seconds of a refusal).
fn get_with(url: &str) -> Result<Value, (String, Option<u64>)> {
    let token = token().map_err(|e| (e, None))?;
    let resp = ureq::get(url)
        .set("Authorization", &format!("Bearer {token}"))
        .set("anthropic-beta", "oauth-2025-04-20")
        .set("anthropic-version", "2023-06-01")
        .set("User-Agent", "claude-watcheur")
        .timeout(Duration::from_secs(15))
        .call()
        .map_err(|e| match e {
            ureq::Error::Status(code, r) => (format!("HTTP {code}"), r.header("retry-after").and_then(|v| v.trim().parse().ok())),
            _ => (crate::model::tr("hors ligne", "offline").into(), None),
        })?;
    let unreadable = || (crate::model::tr("réponse illisible", "unreadable answer").to_string(), None);
    let body = resp.into_string().map_err(|_| unreadable())?;
    serde_json::from_str(&body).map_err(|_| unreadable())
}

fn window(w: &Value) -> Option<Window> {
    let pct = w["utilization"].as_f64()?;
    Some(Window { pct, resets: local(&w["resets_at"]) })
}

fn local(when: &Value) -> Option<DateTime<Local>> {
    if let Some(t) = when.as_f64() {
        return Local.timestamp_opt(t as i64, 0).single();
    }
    DateTime::parse_from_rfc3339(when.as_str()?).ok().map(|d| d.with_timezone(&Local))
}

/// $ per million input tokens (output x5, cache write x2, cache read x0.1); refined by real step costs.
/// An alias (fable, opus, sonnet, haiku) is the newest model of its family.
fn price_in(model: &str) -> f64 {
    let m = model.to_ascii_lowercase();
    if m.contains("fable") || m.contains("mythos") {
        10.0
    } else if m.contains("haiku") {
        if m.contains("4-5") { 1.0 } else { 0.1 }
    } else if m.contains("sonnet") {
        if m.contains("-4-") { 3.0 } else { 2.0 }
    } else if m == "opus" || m.contains("opus-5-5") {
        4.0
    } else {
        5.0
    }
}

/// (estimated $ of the running step, weighted tokens); k = $ per weighted token learned from past steps.
pub fn step_cost(run: &Run, k: Option<f64>) -> (f64, f64) {
    let weighted = run.input as f64 + 2.0 * run.cache_w as f64 + 0.1 * run.cache_r as f64 + 5.0 * run.out as f64;
    let k = k.unwrap_or(price_in(&run.model) / 1e6);
    (weighted * k, weighted)
}
