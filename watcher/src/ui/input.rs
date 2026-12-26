//! The keys, the actions they (and the bottom bar's buttons) run, and the owner's game controller.

use super::*;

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

/// Speeds of a replay (F9 goes round them); 0 = as fast as the PC goes.
const REPLAY_SPEEDS: [i64; 6] = [1, 2, 3, 5, 10, 0];

/// The game buttons one controller holds now, added to `held` (once each).
fn pad_pressed(gp: &gilrs::Gamepad<'_>, held: &mut Vec<&'static str>) {
    for (b, name) in PAD_MAP {
        if gp.is_pressed(b) && !held.contains(&name) {
            held.push(name);
        }
    }
}

impl App {
    pub(super) fn keys(&mut self, ctx: &egui::Context) {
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
        if self.editor.is_some() || self.font_menu.is_some() || self.pad_menu || self.picker.is_some() || self.layout_menu {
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
        if self.menu.is_some() {
            self.menu_keys(ctx, sets);
            return;
        }
        if self.worker.replaying() {
            self.player_keys(ctx);
        }
        for k in pressed {
            let a = match k {
                Key::F2 => Act::Auto,
                Key::F3 => Act::Stop,
                Key::F4 => Act::Model,
                Key::F5 => Act::Effort,
                Key::F6 if ctx.input(|i| i.modifiers.shift) => Act::Layout,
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

    /// The games menu's keys (see `keys`): its tabs, the recorded games, the model and effort lists, the games.
    /// `sets`: (row count, current row) of the model and effort lists, on the menu's "Modèle / Effort" tab.
    fn menu_keys(&mut self, ctx: &egui::Context, sets: Option<[(usize, usize); 2]>) {
        let Some(menu) = &mut self.menu else { return };
        let n = menu.items.len();
        // nothing typed may land in the order box while the menu is up
        ctx.memory_mut(|m| {
            if let Some(id) = m.focused() {
                m.surrender_focus(id);
            }
        });
        // a recording's deletion being confirmed: Entrée deletes it, Échap keeps it, no other key
        if let Some(k) = menu.rep_ask {
            let (enter, escape) = ctx.input(|i| (i.key_pressed(Key::Enter), i.key_pressed(Key::Escape)));
            if enter {
                self.forget_rec(k);
            } else if escape {
                self.keep_rec();
            }
            return;
        }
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
            // the recorded games: the arrows (↑ ↓ in the list, as on the games' cards in the grid), Entrée plays,
            // Suppr asks to delete, Échap back to the games
            if escape {
                menu.replays = false;
                return;
            }
            let recs = menu.recs();
            let n = recs.len();
            if n == 0 {
                return;
            }
            let grid = self.worker.st.lock().unwrap().flag("replay_grid");
            let row = if grid { menu.cols.clamp(1, n) } else { 1 };
            let hl = menu.rep_hl.min(n - 1);
            menu.rep_hl = match (up, down, left && grid, right && grid) {
                (true, _, _, _) if grid => hl.checked_sub(row).unwrap_or(hl),
                (true, _, _, _) => (hl + n - 1) % n,
                (_, true, _, _) if grid => if hl + row < n { hl + row } else { hl },
                (_, true, _, _) => (hl + 1) % n,
                (_, _, true, _) => (hl + n - 1) % n,
                (_, _, _, true) => (hl + 1) % n,
                _ => hl,
            };
            if ctx.input(|i| i.key_pressed(Key::Delete)) {
                menu.rep_ask = Some(recs[menu.rep_hl]);
                menu.rep_err = None;
            } else if enter {
                let name = menu.items[recs[menu.rep_hl]]["name"].as_str().unwrap_or("").to_string();
                self.start_replay(name);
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
    }

    /// One action, from its key or its button.
    pub(super) fn act(&mut self, ctx: &egui::Context, a: Act) {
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
            Act::Layout => (self.layout_menu, self.layout_new) = (true, true),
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

    /// The owner's controller: the first button pressed pauses the agent and stops its command; from then on the
    /// buttons go to the game. Only while this window has the focus (a controller used in another game or
    /// program is left alone).
    /// The controller's buttons held now (only while this window has the focus).
    pub(super) fn pad_buttons(&mut self, ctx: &egui::Context) -> Vec<&'static str> {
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
                pad_pressed(&gp, &mut held);
            }
        }
        held.sort_unstable();
        held
    }

    /// The games menu (and the model / effort / speed lists) with the controller: its buttons become the keys those
    /// already read: the D-pad the arrows (held: repeated), A Enter, B Échap, Select Tab (the other tab).
    pub(super) fn pad_keys(&mut self, ctx: &egui::Context) {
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

    pub(super) fn poll_pad(&mut self, ctx: &egui::Context) {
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
}
