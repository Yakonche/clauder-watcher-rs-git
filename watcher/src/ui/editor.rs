//! The editor of the agents' instructions (F1) and of a game's kept orders.

use super::*;

/// Names the agent's instructions may use (filled in for each game by the engine, agent.py).
const TEMPLATE_FIELDS: [&str; 15] = [
    "title", "rom", "goal", "after_note", "grid_note", "goto_note", "map_note", "catch_note", "switch_note", "exp_note", "blocked_note", "buttons_note", "menu_note", "team_note", "fight_note",
];

/// What each field becomes (tooltips of the editor's insert buttons): French, English.
const FIELD_TIPS: [(&str, &str); 15] = [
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
    ("stratégie d'équipe : IV, EV, natures, talents (3e à 5e génération)", "team strategy: IVs, EVs, natures, abilities (Gen 3 to 5)"),
    ("comment marche ./g fight dans ce jeu", "how ./g fight works in this game"),
];

/// The same rules as Python's str.format for the template: {name} of a known field, {{ and }} for braces.
fn check_template(text: &str) -> Result<(), String> {
    let line_of = |i: usize| text[..i].matches('\n').count() + 1;
    let b = text.as_bytes();
    let mut i = 0;
    while i < b.len() {
        match b[i] {
            b'{' if b.get(i + 1) == Some(&b'{') => i += 2,
            b'{' => i += template_field(text, i, &line_of)?,
            b'}' if b.get(i + 1) == Some(&b'}') => i += 2,
            b'}' => return Err(trf!("ligne {} : « }} » seul (écris }}}})", "line {}: \"}}\" alone (write }}}})", line_of(i))),
            _ => i += 1,
        }
    }
    Ok(())
}

/// A `{name}` field opened at byte `i` of the template: its length with the braces, or what is wrong with it.
fn template_field(text: &str, i: usize, line_of: &impl Fn(usize) -> usize) -> Result<usize, String> {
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
    Ok(end + 2)
}

/// What the editor's buttons and keys asked for this frame (acted on after it is drawn).
struct EditorActs {
    save: bool,
    close: bool,
    reset: bool,
    insert: Option<&'static str>,
}

/// The editor's box: title and close cross, help text, the text itself, the insert buttons and the bottom buttons.
fn editor_panel(ui: &mut egui::Ui, ctx: &egui::Context, ed: &mut Editor, orders: &Option<(String, String)>, screen: Rect, acts: &mut EditorActs) {
    ui.set_width((screen.width() * 0.8).min(1500.0));
    let title = ui.horizontal(|ui| editor_title(ui, orders)).response.rect;
    if close_cross(ui, title, "editor-close") {
        acts.close = true;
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
            editor_text(ui, ctx, ed);
        });
    });
    ui.add_space(4.0);
    if orders.is_none() {
        ui.horizontal_wrapped(|ui| field_buttons(ui, &mut acts.insert));
    }
    ui.add_space(6.0);
    ui.horizontal(|ui| {
        let button = |ui: &mut egui::Ui, t: &str, c: Color32| ui.add(egui::Button::new(RichText::new(t).font(FontId::new(15.0, FontFamily::Proportional)).color(c)));
        if button(ui, tr("Enregistrer (Ctrl+S)", "Save (Ctrl+S)"), col::GREEN).clicked() {
            acts.save = true;
        }
        if button(ui, tr("Annuler (Échap)", "Cancel (Esc)"), col::LIGHT).clicked() {
            acts.close = true;
        }
        if orders.is_none() && button(ui, tr("Revenir à l'original", "Back to the original"), col::YELLOW).clicked() {
            acts.reset = true;
        }
        ui.label(RichText::new(&ed.status.0).font(FontId::new(14.0, FontFamily::Proportional)).color(ed.status.1));
    });
}

/// The editor's title: the kept orders of a game, or the agents' instructions, and the file it is.
fn editor_title(ui: &mut egui::Ui, orders: &Option<(String, String)>) {
    let bold = FontId::new(20.0, FontFamily::Name("bold".into()));
    match orders {
        Some((game, name)) => {
            ui.label(RichText::new(trf!("Ordres gardés · {name}", "Kept orders · {name}")).font(bold).color(col::BLUE));
            ui.label(RichText::new(format!("agent\\{game}\\ordres.md")).font(mono(13.0)).color(col::DIM));
        }
        None => {
            ui.label(RichText::new(tr("Instructions des agents", "The agents' instructions")).font(bold).color(col::BLUE));
            ui.label(RichText::new("data\\agent_template.md").font(mono(13.0)).color(col::DIM));
        }
    }
}

/// The text being edited (the scroll area's content): keyboard focus from the start, cursor and box kept, edge scroll.
fn editor_text(ui: &mut egui::Ui, ctx: &egui::Context, ed: &mut Editor) {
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
}

/// The template's insert buttons, one per field (`insert`: the one clicked).
fn field_buttons(ui: &mut egui::Ui, insert: &mut Option<&'static str>) {
    ui.spacing_mut().item_spacing = vec2(4.0, 4.0);
    ui.label(RichText::new(tr("Insérer au curseur :", "Insert at the cursor:")).font(FontId::new(14.0, FontFamily::Proportional)).color(col::GREY));
    for (name, (tip_fr, tip_en)) in TEMPLATE_FIELDS.iter().zip(FIELD_TIPS) {
        let b = egui::Button::new(RichText::new(format!("{{{name}}}")).font(mono(13.0)).color(col::CYAN)).fill(hex(0x161b22));
        if ui.add(b).on_hover_text(tr(tip_fr, tip_en)).clicked() {
            *insert = Some(*name);
        }
    }
}

/// Saves the agents' instructions (the shipped text kept aside first): true once written, else the error shown.
fn save_template(ed: &mut Editor, file: &std::path::Path, original: &std::path::Path, dash: &Shared) -> bool {
    if !original.exists() {
        let _ = std::fs::copy(file, original); // the shipped text, to come back to
    }
    match std::fs::write(file, ed.text.as_bytes()) {
        Ok(()) => {
            let line = tr("instructions des agents enregistrées : appliquées dès la prochaine étape", "agents' instructions saved: they apply from the next step");
            dash.lock().unwrap().add("◘", line, "mag");
            true
        }
        Err(e) => {
            ed.status = (trf!("enregistrement impossible : {e}", "could not save: {e}"), col::RED);
            false
        }
    }
}

impl App {
    pub(super) fn open_editor(&mut self) {
        let text = std::fs::read_to_string(sys::root().join("data").join("agent_template.md")).unwrap_or_default();
        self.editor = Some(Editor { text, status: (String::new(), col::DIM), cursor: None, view: Rect::NOTHING, orders: None });
    }

    /// The orders kept for a game (said again to its agent at every step), to correct or remove the ones that no
    /// longer hold: one per line.
    pub(super) fn open_orders_editor(&mut self, game: &str, title: &str) {
        let text = crate::worker::kept_orders(game).join("\n");
        self.editor = Some(Editor { text, status: (String::new(), col::DIM), cursor: None, view: Rect::NOTHING, orders: Some((game.to_string(), title.to_string())) });
    }

    /// F1: the agents' instructions (data\agent_template.md → agent\<game>\CLAUDE.md before every step).
    pub(super) fn editor_view(&mut self, ctx: &egui::Context) {
        let screen = ctx.screen_rect();
        App::shade(ctx, "editor-shade", 210);
        let (save, close) = ctx.input_mut(|i| (i.consume_key(egui::Modifiers::CTRL, Key::S), i.key_pressed(Key::Escape)));
        let mut acts = EditorActs { save, close, reset: false, insert: None };
        let ed = self.editor.as_mut().unwrap();
        let orders = ed.orders.clone();
        egui::Area::new(egui::Id::new("editor")).order(egui::Order::Tooltip).anchor(Align2::CENTER_CENTER, vec2(0.0, 0.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, col::BLUE)).corner_radius(10).inner_margin(Margin::same(16)).show(ui, |ui| {
                editor_panel(ui, ctx, ed, &orders, screen, &mut acts);
            });
        });
        let EditorActs { save, mut close, reset, insert } = acts;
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
                Ok(()) => close |= save_template(ed, &file, &original, &self.dash),
            }
        }
        if close {
            self.editor = None;
        }
    }
}
