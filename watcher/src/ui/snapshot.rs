//! Test mode (CLAUDE_POKEMON_SNAPSHOT): the scripted steps and the editor test.

use super::*;

impl App {
    pub(super) fn snapshot_step(&mut self, ctx: &egui::Context) {
        let Some(s) = &mut self.snapshot else { return };
        if s.menu && s.step == 0 && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("settings") {
            // the start menu on its "Modèle / Effort" tab
            if let Some(m) = &mut self.menu {
                m.tab = true;
            }
        }
        // (OPEN=replays, replays-grid, replays-bubble; replays-delete: the deletion of the first one asked)
        let open = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
        if let (true, true, Some(m)) = (s.menu && s.step == 0, open.starts_with("replays"), &mut self.menu) {
            m.replays = true;
            if open == "replays-delete" && m.rep_ask.is_none() {
                m.rep_ask = m.recs().first().copied();
            }
        }
        match std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() {
            Ok(v) if v.starts_with("bag") => self.party_tab = PartyTab::Bag,
            // (OPEN=dex..., OPEN=options...: the tab, and what follows for the tab's own tests)
            Ok(v) if v.starts_with("dex") => self.party_tab = PartyTab::Dex,
            Ok(v) if v.starts_with("boxes") => self.party_tab = PartyTab::Boxes,
            Ok(v) if v.starts_with("options") => self.party_tab = PartyTab::Options,
            _ => {}
        }
        if let (Ok(game), true, true) = (std::env::var("CLAUDE_POKEMON_SNAPSHOT_REPLAY"), self.menu.as_ref().is_some_and(|m| m.first), s.keys_done >> 31 == 0) {
            // test: a recording played from the start menu (once: leaving it shows that menu again)
            s.keys_done |= 1 << 31;
            self.start_replay(game);
            return;
        }
        if !s.menu && self.menu.as_ref().is_some_and(|m| m.first) {
            let game = std::env::var("CLAUDE_POKEMON_SNAPSHOT_GAME").unwrap_or_else(|_| sys::current_game());
            self.pick(game);
            let mut d = self.dash.lock().unwrap();
            d.add("♦", "./g state && ./g map", "cyan");
            d.add("←", "Route 102 (0:17) x=40 y=11 facing left | $800 badges=0 dex=1 battle=0", "result");
            d.stream("Je vais chercher un Tarsal dans les hautes herbes de la Route 102, au carré 36-39.", "text");
            d.close_partial();
            d.stream("Le chemin le plus court passe au nord des arbres", "think");
            if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("milestone") {
                // test: the League's lines, the long one wrapped (the gold band from the hour on, rows under the text)
                d.add("★", "LIGUE POKÉMON BATTUE · Pokémon Cristal : Claude entre au Panthéon pour la 2e fois, avec une ligne assez longue pour passer à la ligne au moins une fois dans le flux", "user");
                d.add("★", "fin de la relecture", "user");
                d.stream("The credits are rolling on the Hall of Fame, and my team", "think");
            }
            if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("agent-run") {
                // test: an auto step running (the context gauge, the settings row's next level)
                d.add("►", "opus · effort medium · auto : normale · étape auto", "green");
                d.run = Some(crate::model::Run {
                    model: "opus".into(),
                    effort: "medium".into(),
                    order: "auto".into(),
                    t0: Some(std::time::Instant::now()),
                    ctx: 65_200,
                    ctx_max: 65_200,
                    ..Default::default()
                });
            }
            drop(d);
            if let Ok(order) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_SEND") {
                self.worker.command(&order); // test: an order typed in the box (its step really runs)
            }
            if let Some((secs, cmd)) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_SEND_LATER").ok().as_deref().and_then(|v| v.split_once('|')) {
                // test: "seconds|command", typed in the box that long after (a model picked during a step)
                let (w, secs, cmd) = (self.worker.clone(), secs.parse::<f32>().unwrap_or(10.0), cmd.to_string());
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_secs_f32(secs));
                    w.command(&cmd);
                });
            }
            self.snapshot_open();
            return;
        }
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("card") && self.fold.open.is_empty() {
            // the first team card unfolded, once the game is known
            let uid = self.dash.lock().unwrap().game["party"][0]["uid"].as_str().map(str::to_string);
            if let Some(uid) = uid {
                self.fold.open.insert(uid);
            }
        }
        let rec_due = self.snapshot.as_ref().is_some_and(|s| s.keys_done >> 27 & 1 == 0);
        if rec_due && std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("edit-rec") && self.dash.lock().unwrap().game.get("map").is_some() {
            // test: the same edits once the emulator answers (their notes reach the game's recording; a note sent
            // before the engine is up is lost)
            if let Some(s) = self.snapshot.as_mut() {
                s.keys_done |= 1 << 27;
            }
            self.test_edits();
        }
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("edit-open") {
            // every memory edit of the feed unfolded
            let all: Vec<u64> = self.feed.iter().filter(|i| i.diff.is_some()).map(|i| i.seq).collect();
            self.feed_open.extend(all);
        }
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("shot") && self.lightbox.is_none() {
            self.lightbox = self.feed.iter().rev().find(|i| i.image.is_some()).map(|i| i.seq);
        }
        if let Some((_, Some(t))) = &self.copy_menu {
            let _ = std::fs::write(sys::runtime().join("copy-test.txt"), t);
        }
        let s = self.snapshot.as_mut().unwrap();
        // CLAUDE_POKEMON_SNAPSHOT_AT=seconds: an earlier picture (0.5 = the start, before the emulator answers)
        let at = std::env::var("CLAUDE_POKEMON_SNAPSHOT_AT").ok().and_then(|v| v.parse::<f32>().ok()).unwrap_or(12.0);
        if std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() == Ok("feed-slide") && s.keys_done >> 28 & 1 == 0 && s.t0.elapsed().as_secs_f32() > at - 2.0 {
            // test: three lines added to a full feed shortly before the picture (with ..._SLIDE=0.5: the picture
            // shows them half risen)
            s.keys_done |= 1 << 28;
            let mut d = self.dash.lock().unwrap();
            for k in 1..=3 {
                d.add("←", &format!("ligne ajoutée {k}, qui monte"), "result");
            }
        }
        if !s.asked && s.t0.elapsed().as_secs_f32() > at {
            s.asked = true;
            ctx.send_viewport_cmd(egui::ViewportCommand::Screenshot(Default::default()));
        }
        let shot = ctx.input(|i| {
            i.raw.events.iter().find_map(|e| match e {
                egui::Event::Screenshot { image, .. } => Some(image.clone()),
                _ => None,
            })
        });
        if let Some(img) = shot {
            let [w, h] = img.size;
            let rgba: Vec<u8> = img.pixels.iter().flat_map(|c| c.to_array()).collect();
            if let Some(buf) = image::RgbaImage::from_raw(w as u32, h as u32, rgba) {
                let _ = buf.save(&s.path);
            }
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }
        if s.t0.elapsed().as_secs() > 40 {
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }
    }

    /// Test mode, once the game is picked: what CLAUDE_POKEMON_SNAPSHOT_OPEN opens over it (a menu, an editor, feed lines…).
    fn snapshot_open(&mut self) {
        match std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").as_deref() {
            Ok("fonts") => self.open_font_menu(),
            Ok("games") => self.open_menu(), // the game menu over a game (with its close cross)
            Ok("editor") | Ok("editor-drag") => self.open_editor(),
            Ok("pad") => self.pad_menu = true,
            Ok("model") => self.open_picker(Pick::Model),
            Ok("effort") => self.open_picker(Pick::Effort),
            Ok("speed") => self.open_picker(Pick::Speed),
            Ok("look") => self.open_picker(Pick::Look),
            Ok("layout") => self.layout_menu = true,
            Ok("palette") => self.open_picker(Pick::Palette),
            Ok("feed-drag") | Ok("feed-drag-gone") | Ok("feed-slide") => {
                let mut d = self.dash.lock().unwrap();
                for i in 1..=150 {
                    d.add("←", &format!("ligne {i} du fil, pour une sélection qui dépasse le bas de la fenêtre"), "result");
                }
            }
            Ok("edit") | Ok("edit-open") => self.test_edits(),
            // the kept orders' editor of the game being shown (a right click on its box art in the menu)
            Ok("orders") => {
                let game = sys::current_game();
                self.open_orders_editor(&game, &game);
            }
            Ok("shot") => {
                // a GBA-sized test picture in the feed
                let (w, h) = (240usize, 160usize);
                let rgba: Vec<u8> = (0..w * h).flat_map(|i| {
                    let (x, y) = (i % w, i / w);
                    let c = if (x / 16 + y / 16) % 2 == 0 { 200u8 } else { 60 };
                    [c, (x * 255 / w) as u8, (y * 255 / h) as u8, 255]
                }).collect();
                self.dash.lock().unwrap().add_image(rgba, w, h);
            }
            _ => {}
        }
    }

    /// Test (CLAUDE_POKEMON_SNAPSHOT_OPEN=edit, or edit-open: unfolded): memory edits in the feed, through the real
    /// paths: two Edit tool uses as Claude Code streams them (a small one, a long one that scrolls in its block),
    /// then the first one's recording note played back as a replay does, then an older note without its lines.
    pub(super) fn test_edits(&mut self) {
        let old = "## Équipe\n- Poussifeu N.12 (Flammèche, Griffe, Rugissement)\n- Zigzaton N.5\n- Nirondelle N.7\n\n## Prochain objectif\n- Aller à Clémenti-Ville\n- Battre Norman (Normal)";
        let new = "## Équipe\n- Galifeu N.16 (Flammèche, Double Pied, Griffe, Rugissement)\n- Zigzaton N.5\n- Nirondelle N.7\n\n## Prochain objectif\n- Aller à Clémenti-Ville par la Route 104\n- Battre Norman (Normal) : monter Galifeu au N.20 avant\n- Acheter 5 Potions";
        let edit = |input: Value| json!({"message": {"content": [{"type": "tool_use", "name": "Edit", "input": input}]}});
        let path = sys::root().join("agent").join(sys::current_game()).join("memoire.md");
        self.worker.on_tool_uses(&edit(json!({"file_path": path.to_string_lossy(), "old_string": old, "new_string": new})), "opus", "medium");
        // a long one: a whole journal section rewritten in the middle of 40 kept lines
        let kept: Vec<String> = (1..=40).map(|k| format!("- jour {k} : rien de neuf sur la route")).collect();
        let mut long_new = kept.clone();
        long_new[10] = "- jour 11 : capturé un Tarsal au N.4 (Route 102), surnommé Kiki".into();
        long_new.splice(20..22, (1..=24).map(|k| format!("- note ajoutée {k} : les dresseurs de la Route 104 sont battus, la boutique vend des Super Balls")));
        self.worker.on_tool_uses(&edit(json!({"file_path": "./memoire.md", "old_string": kept.join("\n"), "new_string": long_new.join("\n")})), "opus", "medium");
        // as a replay gives it back: the first edit's note (what the recording keeps), then an older note
        let first = self.dash.lock().unwrap().lines.iter().find_map(|(_, e)| matches!(e, Entry::Edit(..)).then(|| crate::model::note_of(e)));
        let ms = chrono::Local::now().timestamp_millis();
        let old_note = json!({"k": "l", "s": [["» ", 0x61afef, 0], ["Met à jour memoire.md", 0x61afef, 0]]});
        let notes: Vec<Value> = first.into_iter().chain([old_note]).enumerate().map(|(k, n)| json!([k + 1, ms, n])).collect();
        self.worker.replay_notes(&json!({"replay": {"notes": notes}}));
    }
    /// Test mode: the mouse and keys of CLAUDE_POKEMON_SNAPSHOT_HOVER / _CLICK / _KEYS and the "feed-drag" test, injected
    /// before the frame (`raw_input_hook`).
    pub(super) fn snapshot_input(&mut self, ctx: &egui::Context, raw: &mut egui::RawInput) {
        if let Some(s) = self.snapshot.as_mut() {
            // test: CLAUDE_POKEMON_SNAPSHOT_KEYS="F9@6,F2@9.5" presses those keys at those seconds (the real key path)
            if let Ok(at) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_HOVER") {
                // test: the mouse resting at "x,y" from the 5th second (hover bubbles)
                let xy: Vec<f32> = at.split(',').filter_map(|v| v.trim().parse().ok()).collect();
                if xy.len() == 2 && s.t0.elapsed().as_secs_f32() > 5.0 {
                    raw.events.push(egui::Event::PointerMoved(pos2(xy[0], xy[1])));
                }
            }
            if let Ok(at) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_CLICK") {
                // test: "x,y@seconds": the mouse pressed there at that time, held 0.4 s
                snapshot_click(s, raw, &at);
            }
            if let Ok(at) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_DRAG") {
                // test: "x,y>x2,y2@seconds": the mouse pressed there at that time, moved, let go 1.5 s later
                // ("…@6+": kept down)
                snapshot_drag(s, raw, &at);
            }
            if let Ok(keys) = std::env::var("CLAUDE_POKEMON_SNAPSHOT_KEYS") {
                snapshot_keys(s, raw, &keys);
            }
        }
        if let Some(s) = self.snapshot.as_mut().filter(|s| s.t0.elapsed().as_secs_f32() > 5.5) {
            // test: "feed-drag" = a long feed scrolled up with the wheel, then a selection pressed on one of its
            // lines and dragged below the window (where a real mouse stops: no more events); "feed-drag-gone":
            // the system then says the pointer left the window
            let open = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
            let (t, r) = (s.t0.elapsed().as_secs_f32(), self.feed_rect);
            if open.starts_with("feed-drag") && r.is_positive() {
                let on = pos2(r.left() + 120.0, r.top() + r.height() * 0.3);
                if once(s, t, 20, 5.5) {
                    raw.events.push(egui::Event::PointerMoved(on));
                    raw.events.push(egui::Event::MouseWheel { unit: egui::MouseWheelUnit::Point, delta: vec2(0.0, 1500.0), modifiers: Default::default() });
                }
                if once(s, t, 21, 7.0) {
                    raw.events.push(egui::Event::PointerMoved(on));
                    raw.events.push(egui::Event::PointerButton { pos: on, button: egui::PointerButton::Primary, pressed: true, modifiers: Default::default() });
                }
                if once(s, t, 22, 7.3) {
                    raw.events.push(egui::Event::PointerMoved(pos2(on.x + 200.0, ctx.screen_rect().bottom() + 30.0)));
                }
                if open == "feed-drag-gone" && once(s, t, 23, 7.5) {
                    raw.events.push(egui::Event::PointerGone);
                }
            }
        }
    }

    /// Test mode: the injected drags and clicks of the order box, the feed and the editor (`raw_input_hook`, after
    /// the pointer kept by a feed drag).
    pub(super) fn snapshot_drags(&mut self, ctx: &egui::Context, raw: &mut egui::RawInput) {
        let Some(s) = self.snapshot.as_mut().filter(|s| s.t0.elapsed().as_secs_f32() > 7.0) else { return };
        let open = std::env::var("CLAUDE_POKEMON_SNAPSHOT_OPEN").unwrap_or_default();
        if open == "order-drag" && self.order_rect.is_positive() {
            // test: a press on the order box's first line, then the button held under the box: it must scroll
            // down and the selection follow
            let (p0, p1) = (self.order_rect.left_top() + vec2(5.0, 8.0), pos2(self.order_rect.left() + 60.0, ctx.screen_rect().bottom() - 4.0));
            let button = |pos, pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
            match s.step {
                0 => raw.events.push(egui::Event::PointerMoved(p0)),
                1 => raw.events.push(button(p0, true)),
                2 => raw.events.push(egui::Event::PointerMoved(p1)),
                _ => {}
            }
            s.step += 1;
        }
        if open == "order-menu" && self.order_rect.is_positive() {
            // test: a drag selects the first letters of the order box, then a right click opens its edit menu with
            // the selection kept (Couper / Copier usable)
            let r = self.order_rect;
            let (p0, p1, p2) = (r.left_center() + vec2(5.0, 0.0), r.left_center() + vec2(75.0, 0.0), r.left_center() + vec2(40.0, 0.0));
            let button = |pos, b, pressed| egui::Event::PointerButton { pos, button: b, pressed, modifiers: Default::default() };
            use egui::PointerButton::{Primary, Secondary};
            match s.step {
                0 => raw.events.push(egui::Event::PointerMoved(p0)),
                1 => raw.events.push(button(p0, Primary, true)),
                2 => raw.events.push(egui::Event::PointerMoved(p1)),
                3 => raw.events.push(button(p1, Primary, false)),
                5 => raw.events.push(egui::Event::PointerMoved(p2)),
                6 => raw.events.push(button(p2, Secondary, true)),
                7 => raw.events.push(button(p2, Secondary, false)),
                _ => {}
            }
            s.step += 1;
        }
        if open == "select-drag" {
            // test: 80 lines, a press in the middle of the feed, then the button held above it: the feed must
            // scroll up and the selection take in the lines above
            let r = self.feed_rect;
            let (p1, p2) = (pos2(r.left() + 200.0, r.center().y), pos2(r.left() + 200.0, r.top() - 40.0));
            let button = |pos, pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
            match s.step {
                0 => add_lines(&self.dash, 80, |k| format!("ligne de test {k}")),
                6 => raw.events.push(egui::Event::PointerMoved(p1)),
                7 => raw.events.push(button(p1, true)),
                8 => raw.events.push(egui::Event::PointerMoved(p2)),
                _ => {}
            }
            s.step += 1;
        }
        if let (true, Some(ed)) = (open == "editor-drag", self.editor.as_ref()) {
            // test: press on the first line, then hold the button under the box: the text must scroll down
            // and the selection follow
            let v = ed.view;
            if v.is_positive() {
                let (p1, p2) = (v.min + vec2(40.0, 10.0), pos2(v.center().x, v.bottom() + 60.0));
                let button = |pos, pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
                match s.step {
                    0 => raw.events.push(egui::Event::PointerMoved(p1)),
                    1 => raw.events.push(button(p1, true)),
                    2 => raw.events.push(egui::Event::PointerMoved(p2)),
                    _ => {}
                }
                s.step += 1;
            }
        }
        if open == "select" || open == "select-scroll" {
            // test: drag over the first feed lines, then a right click on the selection (select-scroll: 60 new
            // lines first, which push the selected ones out of view; the copy must still be those lines)
            let (p1, p2) = (self.feed_rect.min + vec2(30.0, 8.0), self.feed_rect.min + vec2(420.0, 46.0));
            let button = |pos, b, pressed| egui::Event::PointerButton { pos, button: b, pressed, modifiers: Default::default() };
            use egui::PointerButton::{Primary, Secondary};
            match s.step {
                0 => raw.events.push(egui::Event::PointerMoved(p1)),
                1 => raw.events.push(button(p1, Primary, true)),
                2 => raw.events.push(egui::Event::PointerMoved((p1 + p2.to_vec2()) / 2.0)),
                3 => raw.events.push(egui::Event::PointerMoved(p2)),
                4 => raw.events.push(button(p2, Primary, false)),
                6 if open == "select-scroll" => add_lines(&self.dash, 60, |k| format!("ligne ajoutée {k} pendant la sélection")),
                8 => raw.events.push(button(p2, Secondary, true)),
                9 => raw.events.push(button(p2, Secondary, false)),
                14 => raw.events.push(egui::Event::PointerMoved(p2 + vec2(40.0, 14.0))), // over the menu
                _ => {}
            }
            s.step += 1;
        }
    }
}

/// Test: the mouse of CLAUDE_POKEMON_SNAPSHOT_CLICK ("x,y@seconds"; "Rx,y@seconds": the right button): moved there,
/// pressed at that time, held 0.4 s.
fn snapshot_click(s: &mut Snapshot, raw: &mut egui::RawInput, at: &str) {
    let (xy, t0) = at.split_once('@').unwrap_or((at, "7"));
    let (which, xy) = match xy.trim().strip_prefix('R') {
        Some(rest) => (egui::PointerButton::Secondary, rest),
        None => (egui::PointerButton::Primary, xy),
    };
    let xy: Vec<f32> = xy.split(',').filter_map(|v| v.trim().parse().ok()).collect();
    let (t, t0) = (s.t0.elapsed().as_secs_f32(), t0.trim().parse::<f32>().unwrap_or(7.0));
    if xy.len() == 2 && t >= t0 - 0.5 {
        let pos = pos2(xy[0], xy[1]);
        raw.events.push(egui::Event::PointerMoved(pos));
        let button = |pressed| egui::Event::PointerButton { pos, button: which, pressed, modifiers: Default::default() };
        if t >= t0 && s.keys_done >> 29 & 1 == 0 {
            s.keys_done |= 1 << 29;
            raw.events.push(button(true));
        }
        if t >= t0 + 0.4 && s.keys_done >> 30 & 1 == 0 {
            s.keys_done |= 1 << 30;
            raw.events.push(button(false));
        }
    }
}

/// Test: the drag of CLAUDE_POKEMON_SNAPSHOT_DRAG ("x,y>x2,y2@seconds", then "+" to keep the button down).
fn snapshot_drag(s: &mut Snapshot, raw: &mut egui::RawInput, at: &str) {
    let Some(((from, to), t0)) = at.split_once('@').and_then(|(way, t)| Some((way.split_once('>')?, t))) else { return };
    let point = |v: &str| v.split_once(',').and_then(|(x, y)| Some(pos2(x.trim().parse().ok()?, y.trim().parse().ok()?)));
    let (Some(a), Some(b), Ok(start)) = (point(from), point(to), t0.trim_end_matches('+').trim().parse::<f32>()) else { return };
    let t = s.t0.elapsed().as_secs_f32() - start;
    if t < 0.0 {
        return;
    }
    let button = |pos, pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: Default::default() };
    let p = a + (b - a) * ((t - 0.4) / 0.6).clamp(0.0, 1.0);
    if t < 1.7 || t0.ends_with('+') {
        raw.events.push(egui::Event::PointerMoved(p));
    }
    if once(s, t, 24, 0.3) {
        raw.events.push(button(a, true));
    }
    if !t0.ends_with('+') && once(s, t, 25, 1.5) {
        raw.events.push(button(b, false));
    }
}

/// Test: the keys of CLAUDE_POKEMON_SNAPSHOT_KEYS ("F9@6,Ctrl+A@8"), each pressed once its second has come.
fn snapshot_keys(s: &mut Snapshot, raw: &mut egui::RawInput, keys: &str) {
    let t = s.t0.elapsed().as_secs_f32();
    for (i, item) in keys.split(',').enumerate().take(29) {
        let Some((name, at)) = item.split_once('@') else { continue };
        if s.keys_done & (1 << i) == 0 && at.trim().parse::<f32>().is_ok_and(|a| t >= a) {
            s.keys_done |= 1 << i;
            // ("Ctrl+A@8", "Shift+F6@8": with that key held)
            let (modifiers, name) = match name.trim().split_once('+') {
                Some(("Ctrl", rest)) => (egui::Modifiers::COMMAND, rest),
                Some(("Shift", rest)) => (egui::Modifiers::SHIFT, rest),
                _ => (Default::default(), name.trim()),
            };
            raw.modifiers = modifiers;
            if let Some(key) = Key::from_name(name) {
                raw.events.push(egui::Event::Key { key, physical_key: None, pressed: true, repeat: false, modifiers });
            }
        }
    }
}

/// Test: true the first time `t` reaches `at` (its bit of `keys_done` then set, so it happens once).
fn once(s: &mut Snapshot, t: f32, bit: u32, at: f32) -> bool {
    let go = t >= at && s.keys_done >> bit & 1 == 0;
    if go {
        s.keys_done |= 1 << bit;
    }
    go
}

/// Test: `n` result lines added to the feed, each its text from its number (0, 1, …).
fn add_lines(dash: &Shared, n: usize, text: impl Fn(usize) -> String) {
    let mut d = dash.lock().unwrap();
    for k in 0..n {
        d.add("←", &text(k), "result");
    }
}
