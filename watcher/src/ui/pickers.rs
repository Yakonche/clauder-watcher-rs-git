//! The model / effort / speed / display filter / palette lists (F4, F5, F9, F6) and the controller settings.

use super::*;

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

impl App {
    /// The rows of a menu: (value, label, note).
    pub(super) fn picker_rows(&self, p: Pick) -> Vec<(String, String, String)> {
        match p {
            Pick::Model => self.model_rows(),
            Pick::Effort => std::iter::once(AUTO)
                .chain(EFFORTS)
                .map(|e| (e.to_string(), e.to_string(), effort_note(e).to_string()))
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
            Pick::Speed => SPEEDS.iter().map(|n| (n.to_string(), format!("x{n}"), speed_note(*n))).collect(),
        }
    }

    /// The model menu's rows (value, label, note): the aliases and the account's models.
    fn model_rows(&self) -> Vec<(String, String, String)> {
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
        let mut rows: Vec<(String, String, String)> = vec![(AUTO.to_string(), "auto".to_string(), auto_note())];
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

    /// The model menu's help line: whether the account's model list is read yet.
    fn model_help(&self) -> &'static str {
        if self.worker.models.lock().unwrap().is_empty() {
            tr(
                "Liste des modèles du compte pas encore lue (la connexion Claude Code se renouvelle au lancement de l'agent ; nouvel essai toutes les 30 s). En attendant, chaque alias prend le dernier modèle de sa famille.",
                "The account's model list is not read yet (the Claude Code login renews when the agent starts; tried again every 30 s). Meanwhile each alias takes the newest model of its family.",
            )
        } else {
            tr("Les modèles de ton compte Claude. Le choix vaut à partir de la prochaine étape.", "The models of your Claude account. The choice counts from the next step.")
        }
    }

    pub(super) fn picker_current(&self, p: Pick) -> String {
        match p {
            Pick::Model => self.worker.st.lock().unwrap().str("model"),
            Pick::Effort => self.worker.st.lock().unwrap().str("effort"),
            Pick::Speed => self.worker.speed().to_string(),
            Pick::Look => self.worker.st.lock().unwrap().str("look"),
            Pick::Palette => self.dash.lock().unwrap().game["palette"].as_str().unwrap_or("").to_string(),
        }
    }

    /// A list's title and help line.
    pub(super) fn picker_text(&self, p: Pick) -> (&'static str, &'static str) {
        match p {
            Pick::Model => (tr("Modèle (F4)", "Model (F4)"), self.model_help()),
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
    pub(super) fn choose(&mut self, p: Pick, k: usize) {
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

    pub(super) fn open_picker(&mut self, p: Pick) {
        let cur = self.picker_current(p);
        self.picker_hl = self.picker_rows(p).iter().position(|r| r.0 == cur).unwrap_or(0);
        self.picker = Some(p);
    }

    /// F4 / F5 / F9: a list to choose from (arrows + Entrée, or a click; Échap or the same key closes it).
    pub(super) fn picker_view(&mut self, ctx: &egui::Context) {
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
                if let Some(k) = self.picker_list(ui, max_h, &rows, &cur) {
                    chosen = Some(k);
                }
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

    /// A list's rows, scrolling past `max_h` (`cur`: the setting's value); the hovered row is highlighted, returns
    /// the one clicked.
    fn picker_list(&mut self, ui: &mut egui::Ui, max_h: f32, rows: &[(String, String, String)], cur: &str) -> Option<usize> {
        let mut clicked: Option<usize> = None;
        egui::ScrollArea::vertical().max_height(max_h).auto_shrink([false, true]).show(ui, |ui| {
            for (k, (value, label, note)) in rows.iter().enumerate() {
                let resp = choice_row(ui, label, note, *value == cur, k == self.picker_hl);
                if resp.hovered() {
                    self.picker_hl = k;
                }
                if resp.clicked() {
                    clicked = Some(k);
                }
            }
        });
        clicked
    }

    /// The controller: how it maps, and how long it may be left alone before the agent takes the game back.
    pub(super) fn pad_view(&mut self, ctx: &egui::Context) {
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
                if App::pad_panel(ui, &pads, &mut on, &mut secs) {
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

    /// The controller window's content: the controllers found, how they map, the take-over toggle (`on`) and its
    /// delay (`secs`); returns whether it was closed (its cross or its button).
    fn pad_panel(ui: &mut egui::Ui, pads: &[String], on: &mut bool, secs: &mut u64) -> bool {
        let mut close = false;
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
        ui.checkbox(on, RichText::new(tr("L'agent reprend tout seul quand la manette n'est plus touchée", "The agent takes over again by itself once the controller is left alone")).font(prop(15.0)));
        ui.add_enabled_ui(*on, |ui| {
            ui.horizontal(|ui| {
                ui.label(RichText::new(tr("après", "after")).font(prop(15.0)));
                ui.spacing_mut().slider_width = 260.0;
                ui.add(egui::Slider::new(secs, 5..=600).logarithmic(true).suffix(" s"));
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
        close
    }
}

/// The "auto" model row's note (the levels: worker::LEVELS).
fn auto_note() -> String {
    tr(
        "conseillé · selon la difficulté prévue : sonnet en routine, sinon opus",
        "recommended · from the expected difficulty: sonnet for routine, else opus",
    )
    .to_string()
}

/// The effort menu's note for effort `e`.
fn effort_note(e: &str) -> &'static str {
    match e {
        "auto" => tr("conseillé · choisi à chaque étape selon sa difficulté (voir le modèle auto)", "recommended · picked each step from its difficulty (see the auto model)"),
        "low" => tr("réfléchit peu : rapide et économe", "thinks little: fast and thrifty"),
        "medium" => tr("équilibré", "balanced"),
        "high" => tr("réfléchit plus : plus lent, plus de quota", "thinks more: slower, more quota"),
        "xhigh" => tr("très poussé (modèles récents : Opus 4.7+, Fable, Sonnet 5+)", "very thorough (recent models: Opus 4.7+, Fable, Sonnet 5+)"),
        _ => tr("maximum : lent et coûteux (modèles récents)", "maximum: slow and costly (recent models)"),
    }
}

/// The speed menu's note for speed `n`.
fn speed_note(n: i64) -> String {
    if n == 1 {
        tr("le jeu tourne toujours à sa vraie vitesse", "the game always runs at its real speed").to_string()
    } else {
        trf!("les commandes de Claude vont {n} fois plus vite", "Claude's commands go {n} times faster")
    }
}
