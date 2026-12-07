//! Claude joue à Pokémon — the window (ClaudePokemon.exe).
//!
//! A normal Windows window, maximized, drawn by the graphics card (egui): the game screen at 60 images/s,
//! the live feed of the agent (`claude -p`), its usage, the team and a minimap. The games themselves run in
//! the Python engine (engine\ClaudePokemonEngine.exe: emulators, RAM readers, game commands), which this
//! window starts and talks to on localhost; the screen comes through shared memory.
#![windows_subsystem = "windows"]

mod box_orders;
mod boxes;
mod cards;
mod dex;
mod explain;
mod fonts;
mod minimap;
mod model;
mod options;
mod shots;
mod spm;
mod sys;
mod translate;
mod ui;
mod usage;
mod worker;

use eframe::egui;
use std::sync::{Arc, Mutex};

fn icon() -> Option<egui::IconData> {
    let img = image::load_from_memory(include_bytes!("../assets/icon.png")).ok()?.to_rgba8();
    Some(egui::IconData { width: img.width(), height: img.height(), rgba: img.into_raw() })
}

fn main() -> eframe::Result {
    // no console: a crash is written to runtime\watch.log
    let default_hook = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        sys::log(&format!("PANIC {info}"));
        default_hook(info);
    }));
    sys::kill_children_on_exit();
    if std::env::var_os("RAYON_NUM_THREADS").is_none() {
        // the translation model computes on several cores: half of them at most, the game keeps its 60 images/s
        let n = std::thread::available_parallelism().map(|n| n.get() / 2).unwrap_or(2).clamp(2, 6);
        std::env::set_var("RAYON_NUM_THREADS", n.to_string());
    }
    if let Ok(spec) = std::env::var("CLAUDE_POKEMON_TRANSLATE_TEST") {
        // test without a window: translations and their times in runtime\translate-test.txt
        translate::self_test(&spec);
        return Ok(());
    }
    let dash = Arc::new(Mutex::new(model::Dash::default()));
    let worker = worker::Worker::new(dash.clone());
    let mut viewport = egui::ViewportBuilder::default()
        .with_title(ui::TITLE)
        .with_min_inner_size([1000.0, 640.0]);
    viewport = if ui::snapshot_wanted() {
        // test pictures: off screen, never in front of whatever the owner is doing
        viewport.with_position([-4000.0, -3000.0]).with_inner_size([1920.0, 1040.0]).with_active(false).with_taskbar(false)
    } else {
        viewport.with_maximized(true)
    };
    if let Some(i) = icon() {
        viewport = viewport.with_icon(Arc::new(i));
    }
    let options = eframe::NativeOptions { viewport, vsync: true, ..Default::default() };
    eframe::run_native(ui::TITLE, options, Box::new(move |cc| Ok(Box::new(ui::App::new(cc, dash, worker)))))
}
