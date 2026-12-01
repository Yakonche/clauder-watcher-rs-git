//! The agent's screenshots in the feed: saved as PNG where the owner picks (Windows "Save as" dialog, opened in
//! the last folder used, remembered in watch-state `shot_dir`), off the window's thread so the game keeps going.

use crate::worker::Worker;
use raw_window_handle::{
    DisplayHandle, HandleError, HasDisplayHandle, HasWindowHandle, RawWindowHandle, Win32WindowHandle, WindowHandle,
};
use serde_json::json;
use std::num::NonZeroIsize;
use std::sync::{Arc, Mutex};
use std::time::Instant;

/// A short message shown over the bottom of the feed for a few seconds.
pub type Toast = Arc<Mutex<Option<(String, Instant)>>>;

/// The main window, as the dialog's owner: the dialog stays in front of it and the window waits for it.
struct Owner(NonZeroIsize);

impl HasWindowHandle for Owner {
    fn window_handle(&self) -> Result<WindowHandle<'_>, HandleError> {
        // Safety: the window lives as long as the program; the dialog closes before it does.
        Ok(unsafe { WindowHandle::borrow_raw(RawWindowHandle::Win32(Win32WindowHandle::new(self.0))) })
    }
}

impl HasDisplayHandle for Owner {
    fn display_handle(&self) -> Result<DisplayHandle<'_>, HandleError> {
        Ok(DisplayHandle::windows())
    }
}

/// The window's handle (0 if unknown), for `save`.
pub fn hwnd(frame: &eframe::Frame) -> isize {
    match frame.window_handle().map(|h| h.as_raw()) {
        Ok(RawWindowHandle::Win32(h)) => h.hwnd.get(),
        _ => 0,
    }
}

/// Asks where to save the picture (RGBA, w × h) and writes it there as PNG.
pub fn save(rgba: Arc<Vec<u8>>, w: usize, h: usize, game: &str, worker: Arc<Worker>, toast: Toast, hwnd: isize) {
    let dir = worker.st.lock().unwrap().str("shot_dir");
    let name = format!("{game}_{}.png", chrono::Local::now().format("%Y-%m-%d_%H-%M-%S"));
    std::thread::spawn(move || {
        let (title, filter) = (crate::model::tr("Enregistrer la capture", "Save the screenshot"), crate::model::tr("Image PNG", "PNG image"));
        let mut d = rfd::FileDialog::new().set_title(title).add_filter(filter, &["png"]).set_file_name(&name);
        if !dir.is_empty() && std::path::Path::new(&dir).is_dir() {
            d = d.set_directory(&dir);
        }
        if let Some(h) = NonZeroIsize::new(hwnd) {
            d = d.set_parent(&Owner(h));
        }
        let Some(mut path) = d.save_file() else { return };
        if !path.extension().is_some_and(|e| e.eq_ignore_ascii_case("png")) {
            let mut p = path.into_os_string();
            p.push(".png");
            path = p.into();
        }
        let msg = write_png(&path, &rgba, w, h, &worker);
        *toast.lock().unwrap() = Some((msg, Instant::now()));
    });
}

/// Writes the picture (RGBA, w × h) as PNG at `path` (its folder remembered for the next time); the toast's message.
fn write_png(path: &std::path::Path, rgba: &[u8], w: usize, h: usize, worker: &Worker) -> String {
    match image::save_buffer_with_format(path, rgba, w as u32, h as u32, image::ExtendedColorType::Rgba8, image::ImageFormat::Png) {
        Ok(()) => {
            if let Some(parent) = path.parent() {
                worker.st.lock().unwrap().set("shot_dir", json!(parent.to_string_lossy()));
            }
            crate::trf!("capture enregistrée : {}", "screenshot saved: {}", path.display())
        }
        Err(e) => crate::trf!("capture non enregistrée : {e}", "screenshot not saved: {e}"),
    }
}
