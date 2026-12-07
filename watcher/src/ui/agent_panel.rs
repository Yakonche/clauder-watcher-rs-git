//! The agent / usage panel under the game screen: model, effort, the step's cost, the plan's limits.

use super::*;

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

fn fmt_reset(when: &Option<chrono::DateTime<chrono::Local>>) -> String {
    let Some(w) = when else { return String::new() };
    let days = if en() { ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] } else { ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"] };
    use chrono::Datelike;
    let same = w.date_naive() == chrono::Local::now().date_naive();
    format!("↺ {}{}", if same { String::new() } else { format!("{} ", days[w.weekday().num_days_from_monday() as usize]) }, w.format("%H:%M"))
}

impl App {
    #[allow(clippy::too_many_arguments)]
    pub(super) fn usage_panel(&self, ui: &mut egui::Ui, run: &Option<crate::model::Run>, last: &Option<crate::model::Last>, note: &str, st: &Value, model: &str, effort: &str, auto: bool) {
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
        // the step's context against the model's window (learned from Claude Code's result; 1 M by default)
        if let Some(r) = run {
            let window = st["ctx_window"][&r.model].as_u64().unwrap_or(1_000_000).max(1);
            let pct = r.ctx as f64 * 100.0 / window as f64;
            let w = if window >= 1_000_000 { format!("{} M", window / 1_000_000) } else { fmt_n(window) };
            gauges.push((tr("contexte", "context").into(), pct, format!("{} / {w}", fmt_n(r.ctx))));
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
            // (an "auto" setting: what it gives this step)
            let (model, effort, _) = self.worker.tuned(&sys::current_game(), r.order == "auto");
            let (model, effort) = (model.as_str(), effort.as_str());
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
        let mut set = vec![sp(model, col::MAG), sp(" · ", col::LIGHT), sp(effort, col::MAG)];
        if model == AUTO || effort == AUTO {
            // what the next auto step gets
            let (m, e, level) = self.worker.tuned(&sys::current_game(), true);
            let name = level.map(level_name).unwrap_or("");
            set.push(sp(trf!(" (suivante : {name} → {m} · {e})", " (next: {name} → {m} · {e})"), col::DIM));
        }
        set.extend([sp(" · auto ", col::LIGHT), if auto { sp("ON", col::GREEN) } else { sp("off", col::DIM) }]);
        rows.push((tr("réglages", "settings").into(), set));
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
}
