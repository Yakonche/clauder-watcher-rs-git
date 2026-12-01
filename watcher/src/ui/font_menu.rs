//! The text font menu (F12).

use super::*;

impl App {
    pub(super) fn open_font_menu(&mut self) {
        let list = Arc::new(std::sync::Mutex::new(None));
        let l = list.clone();
        std::thread::spawn(move || {
            let default = fonts::default_font().and_then(|p| fonts::preview(&p, 0, tr("Par défaut (Cascadia Mono)", "Default (Cascadia Mono)")));
            *l.lock().unwrap() = Some((fonts::scan(), default));
        });
        self.font_menu = Some(FontMenu { list, filter: String::new(), textures: HashMap::new() });
    }

    pub(super) fn set_font(&mut self, ctx: &egui::Context, choice: Option<&fonts::Choice>) {
        let used = fonts::install(ctx, choice.map(|c| (c.path.as_path(), c.index)));
        let mut st = self.worker.st.lock().unwrap();
        st.set("font", json!(used));
        st.set("font_index", json!(choice.map(|c| c.index).unwrap_or(0)));
        self.font_gen += 1;
    }

    pub(super) fn set_font_size(&mut self, s: f32) {
        fonts::set_size(s);
        self.worker.st.lock().unwrap().set("font_size", json!(fonts::size()));
        self.font_gen += 1;
    }

    /// F12: the text font (the program's fonts\ folder or the PC's fixed-width fonts) and its size.
    pub(super) fn font_view(&mut self, ctx: &egui::Context) {
        let screen = ctx.screen_rect();
        App::shade(ctx, "font-shade", 120); // light: the window behind shows the font being tried
        let mut close = ctx.input(|i| i.key_pressed(Key::Escape));
        let (cur_path, cur_index) = {
            let st = self.worker.st.lock().unwrap();
            (st.str("font"), st.0["font_index"].as_u64().unwrap_or(0) as u32)
        };
        let mut pick: Option<Option<fonts::Choice>> = None;
        let mut size = fonts::size();
        let menu = self.font_menu.as_mut().unwrap();
        let list = menu.list.lock().unwrap().clone();
        egui::Area::new(egui::Id::new("fonts")).order(egui::Order::Tooltip).anchor(Align2::RIGHT_TOP, vec2(-30.0, 60.0)).show(ctx, |ui| {
            egui::Frame::new().fill(hex(0x111418)).stroke(Stroke::new(2.0, col::GOLD)).corner_radius(10).inner_margin(Margin::same(16)).show(ui, |ui| {
                ui.set_width(560.0);
                let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
                let t = ui.label(RichText::new(tr("Police du texte", "Text font")).font(FontId::new(20.0, FontFamily::Name("bold".into()))).color(col::GOLD)).rect;
                if close_cross(ui, t, "fonts-close") {
                    close = true;
                }
                ui.horizontal(|ui| font_size_row(ui, &mut size));
                let sample = tr("Aperçu : Pikachu lance Éclair ! ./g goto 12 7 → (0:17) 0123456789", "Preview: Pikachu used Thunderbolt! ./g goto 12 7 → (0:17) 0123456789");
                ui.label(RichText::new(sample).font(mono(14.0)).color(col::LIGHT));
                ui.add_space(6.0);
                ui.add(egui::TextEdit::singleline(&mut menu.filter).hint_text(tr("rechercher une police", "search for a font")).font(prop(14.0)).desired_width(f32::INFINITY));
                ui.add_space(4.0);
                egui::ScrollArea::vertical().id_salt("font-list").max_height(screen.height() * 0.5).auto_shrink([false, true]).show(ui, |ui| {
                    font_list(ui, menu, &list, (&cur_path, cur_index), &mut pick);
                });
                ui.add_space(8.0);
                ui.horizontal(|ui| font_buttons(ui, &mut close));
            });
        });
        if (size - fonts::size()).abs() > 0.01 {
            self.set_font_size(size);
        }
        if let Some(choice) = pick {
            self.set_font(ctx, choice.as_ref());
        }
        if close {
            self.font_menu = None;
        }
    }
}

/// The font list as the menu's text has it: the fonts found (None while they are looked for), and the default font's line.
type FontList = Option<(Vec<fonts::Choice>, Option<Arc<fonts::Preview>>)>;

/// The size row: its − and + buttons around the slider.
fn font_size_row(ui: &mut egui::Ui, size: &mut f32) {
    let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
    ui.label(RichText::new(tr("Taille", "Size")).font(prop(15.0)).color(col::LIGHT));
    if ui.button(RichText::new(" − ").font(prop(15.0))).clicked() {
        *size -= 1.0;
    }
    ui.add(egui::Slider::new(size, 9.0..=32.0).step_by(1.0).show_value(true));
    if ui.button(RichText::new(" + ").font(prop(15.0))).clicked() {
        *size += 1.0;
    }
}

/// The fonts (the scroll area's content): the default one, then the program's fonts folder and the PC's fixed-width
/// fonts, filtered; `cur`: the font in use (path, index), `pick`: the line clicked.
fn font_list(ui: &mut egui::Ui, menu: &mut FontMenu, list: &FontList, cur: (&str, u32), pick: &mut Option<Option<fonts::Choice>>) {
    let (cur_path, cur_index) = cur;
    let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
    let textures = &mut menu.textures;
    let default_pic = list.as_ref().and_then(|(_, d)| d.clone());
    if font_row(ui, textures, cur_path.is_empty(), (std::path::PathBuf::new(), 0), default_pic.as_ref(), tr("Par défaut (Cascadia Mono)", "Default (Cascadia Mono)")) {
        *pick = Some(None);
    }
    let Some((list, _)) = &list else {
        ui.label(RichText::new(tr("recherche des polices…", "looking for fonts…")).font(prop(14.0)).color(col::DIM));
        return;
    };
    let f = menu.filter.to_lowercase();
    for (user, head) in [(true, tr("Dossier fonts du programme", "The program's fonts folder")), (false, tr("Polices à chasse fixe du PC", "The PC's fixed-width fonts"))] {
        ui.add_space(6.0);
        ui.label(RichText::new(head).font(FontId::new(14.0, FontFamily::Name("bold".into()))).color(col::GREY));
        let mut any = false;
        for c in list.iter().filter(|c| c.user == user && c.name.to_lowercase().contains(&f)) {
            any = true;
            let on = cur_path == c.path.display().to_string() && cur_index == c.index;
            if font_row(ui, textures, on, (c.path.clone(), c.index), c.preview.as_ref(), &c.name) {
                *pick = Some(Some(c.clone()));
            }
        }
        if !any {
            let t = if user {
                tr("vide : mets des .ttf / .otf dans le dossier fonts, puis rouvre ce menu", "empty: put .ttf / .otf files in the fonts folder, then open this menu again")
            } else {
                tr("aucune", "none")
            };
            ui.label(RichText::new(t).font(prop(13.0)).color(col::DIM));
        }
    }
}

/// One line: the font's name drawn in that font (the plain name until it is drawn); true when clicked.
fn font_row(
    ui: &mut egui::Ui,
    textures: &mut HashMap<(std::path::PathBuf, u32), TextureHandle>,
    on: bool,
    key: (std::path::PathBuf, u32),
    pic: Option<&Arc<fonts::Preview>>,
    name: &str,
) -> bool {
    let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
    let h = 26.0;
    let (rect, resp) = ui.allocate_exact_size(vec2(ui.available_width(), h), Sense::click());
    let fill = if on { hex(0x3e5f8a) } else if resp.hovered() { hex(0x23324a) } else { Color32::TRANSPARENT };
    ui.painter().rect_filled(rect, 4.0, fill);
    let colour = if on { Color32::WHITE } else { col::LIGHT };
    let tex = pic.map(|p| {
        textures
            .entry(key)
            .or_insert_with(|| {
                let img = egui::ColorImage::from_rgba_unmultiplied(p.size, &p.rgba);
                ui.ctx().load_texture(format!("font-{name}"), img, TextureOptions::LINEAR)
            })
            .clone()
    });
    match tex {
        Some(t) => {
            let [w, ih] = t.size();
            let k = (h - 2.0) / ih as f32;
            let size = vec2((w as f32 * k).min(rect.width() - 12.0), h - 2.0);
            let uv_w = size.x / (w as f32 * k);
            let r = Rect::from_min_size(pos2(rect.left() + 6.0, rect.top() + 1.0), size);
            ui.painter().image(t.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(uv_w, 1.0)), colour);
        }
        None => {
            ui.painter().text(pos2(rect.left() + 6.0, rect.center().y), Align2::LEFT_CENTER, name, prop(15.0), colour);
        }
    }
    resp.on_hover_text(name).clicked()
}

/// The buttons under the list: open the fonts folder, close the menu.
fn font_buttons(ui: &mut egui::Ui, close: &mut bool) {
    let prop = |s: f32| FontId::new(s, FontFamily::Proportional);
    if ui.button(RichText::new(tr("Ouvrir le dossier fonts", "Open the fonts folder")).font(prop(15.0))).clicked() {
        let _ = std::process::Command::new("explorer").arg(fonts::dir()).spawn();
    }
    if ui.button(RichText::new(tr("Fermer (Échap)", "Close (Esc)")).font(prop(15.0))).clicked() {
        *close = true;
    }
}
