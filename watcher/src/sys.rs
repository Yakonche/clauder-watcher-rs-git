//! Everything outside the window: project paths, the Python engine (emulator server, game commands,
//! agent folders), the shared screen, the Windows job that takes the agent down with the window.

use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::net::{SocketAddr, TcpStream};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::time::Duration;

pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const DETACHED_PROCESS: u32 = 0x0000_0008;
const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
const CREATE_BREAKAWAY_FROM_JOB: u32 = 0x0100_0000;

/// The project folder (rom\, states\, data\, agent\...): the exe's folder, or a parent of it when the
/// program runs from watcher\target\ during development.
pub fn root() -> &'static Path {
    static ROOT: OnceLock<PathBuf> = OnceLock::new();
    ROOT.get_or_init(|| {
        let exe = std::env::current_exe().unwrap_or_else(|_| PathBuf::from("."));
        let mut dir = exe.parent().map(Path::to_path_buf).unwrap_or_default();
        for _ in 0..5 {
            if dir.join("data").is_dir() && dir.join("src").is_dir() || dir.join("engine").is_dir() {
                return dir;
            }
            match dir.parent() {
                Some(p) => dir = p.to_path_buf(),
                None => break,
            }
        }
        exe.parent().map(Path::to_path_buf).unwrap_or_default()
    })
}

pub fn runtime() -> PathBuf {
    let d = root().join("runtime");
    let _ = std::fs::create_dir_all(&d);
    d
}

/// dev.json (development copies only): their own port and screen mapping.
fn dev_config() -> &'static Value {
    static CFG: OnceLock<Value> = OnceLock::new();
    CFG.get_or_init(|| {
        std::fs::read_to_string(root().join("dev.json"))
            .ok()
            // (a BOM at the start, as Notepad or PowerShell's utf8 write it, is not JSON: dropped first)
            .and_then(|s| serde_json::from_str(s.trim_start_matches('\u{feff}')).ok())
            .unwrap_or(Value::Null)
    })
}

/// The emulator server's port: the one it wrote in runtime\server.port (another program can hold the usual
/// one, the server then takes a free port), else the usual one (dev.json, 8765).
pub fn port() -> u16 {
    std::fs::read_to_string(runtime().join("server.port"))
        .ok()
        .and_then(|s| s.trim().parse().ok())
        .unwrap_or_else(|| dev_config()["port"].as_u64().unwrap_or(8765) as u16)
}

/// Is an emulator server of this install running? It holds a lock on runtime\server.lock for its whole life
/// (a port that answers proves nothing: it can be another program's).
fn server_alive() -> bool {
    let Ok(f) = std::fs::OpenOptions::new().read(true).write(true).create(true).truncate(false).open(runtime().join("server.lock")) else {
        return false;
    };
    match f.try_lock() {
        Ok(()) => {
            let _ = f.unlock();
            false
        }
        Err(std::fs::TryLockError::WouldBlock) => true,
        Err(_) => false,
    }
}

pub fn frame_tag() -> String {
    dev_config()["frame_tag"].as_str().unwrap_or("claude_gameboy_frame").to_string()
}

pub fn log(msg: &str) {
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(runtime().join("watch.log")) {
        let _ = writeln!(f, "{} {}", chrono::Local::now().format("%Y-%m-%d %H:%M:%S"), msg);
    }
}

// --- the engine ---------------------------------------------------------------------------------

/// engine\ClaudePokemonEngine.exe (built), else the sources with the project's Python.
///
/// `detached`: the process gets no console at all (the emulator server). From the sources that must be
/// pythonw.exe: the venv's python.exe is a launcher whose child, a console program, would open a console window
/// of its own when its parent has none.
fn engine(args: &[&str], detached: bool) -> Command {
    let exe = root().join("engine").join("ClaudePokemonEngine.exe");
    let mut c = if exe.exists() {
        Command::new(exe)
    } else {
        let mut c = Command::new(root().join(".venv").join("Scripts").join(if detached { "pythonw.exe" } else { "python.exe" }));
        c.arg(root().join("src").join("claude_pokemon.py"));
        c
    };
    c.args(args).current_dir(root());
    c
}

/// Runs an engine command to the end (no window): its output.
pub fn engine_output(args: &[&str]) -> Result<String, String> {
    let out = engine(args, false)
        .stdin(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW)
        .output()
        .map_err(|e| crate::trf!("moteur introuvable : {e}", "engine not found: {e}"))?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().chars().take(400).collect());
    }
    Ok(String::from_utf8_lossy(&out.stdout).to_string())
}

/// Box art for the menu, in the background and without a window: the engine finds or draws a picture for
/// every ROM that has none (runtime\covers.log says what it did).
pub fn fetch_covers() {
    let claude = claude_exe();
    let _ = engine(&["--covers", "--claude", &claude.to_string_lossy()], false)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW)
        .spawn();
}

/// The picture of a ROM (rom\<name>.png, else .jpg, else .jpeg) and its date.
pub fn cover_of(rom: &str) -> Option<(PathBuf, std::time::SystemTime)> {
    let stem = Path::new(rom).file_stem()?.to_string_lossy().to_string();
    ["png", "jpg", "jpeg"].iter().find_map(|ext| {
        let p = root().join("rom").join(format!("{stem}.{ext}"));
        let m = std::fs::metadata(&p).ok()?.modified().ok()?;
        Some((p, m))
    })
}

/// The game menu (engine --games): one JSON object per game.
pub fn games_menu() -> Vec<Value> {
    engine_output(&["--games"])
        .ok()
        .and_then(|s| serde_json::from_str::<Value>(s.trim()).ok())
        .and_then(|v| v.as_array().cloned())
        .unwrap_or_default()
}

/// Deletes a game's recording (states\<game>\replay\). A running emulator server is asked (it may be recording that
/// game: it stops first; it refuses the recording it plays again); with none, the folder is deleted here.
pub fn forget_recording(game: &str) -> Result<(), String> {
    if server_alive() {
        let r = send(&serde_json::json!({"op": "forget", "game": game}), Duration::from_secs(20))?;
        return match r["error"].as_str() {
            Some(e) if e.starts_with("REPLAY") => Err(crate::model::tr("cet enregistrement est en cours de relecture : quitte-la d'abord (F3)", "this recording is being played: leave it first (F3)").into()),
            Some(e) => Err(e.to_string()),
            None => Ok(()),
        };
    }
    let dir = root().join("states").join(game).join("replay");
    match std::fs::remove_dir_all(&dir) {
        Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e.to_string()),
        _ => Ok(()),
    }
}

pub fn current_game() -> String {
    std::fs::read_to_string(runtime().join("game.txt")).map(|s| s.trim().to_string()).unwrap_or_else(|_| "red".into())
}

pub fn set_current_game(name: &str) {
    let _ = std::fs::write(runtime().join("game.txt"), name);
}

/// One request to the emulator server (line-delimited JSON on localhost).
pub fn send(cmd: &Value, timeout: Duration) -> Result<Value, String> {
    let addr = SocketAddr::from(([127, 0, 0, 1], port()));
    let mut s = TcpStream::connect_timeout(&addr, Duration::from_secs(3)).map_err(|e| e.to_string())?;
    s.set_read_timeout(Some(timeout)).ok();
    s.write_all(format!("{cmd}\n").as_bytes()).map_err(|e| e.to_string())?;
    let mut line = String::new();
    BufReader::new(s).read_line(&mut line).map_err(|e| e.to_string())?;
    serde_json::from_str(&line).map_err(|e| crate::trf!("réponse illisible : {e}", "unreadable answer: {e}"))
}

fn server_up() -> bool {
    server_alive() && TcpStream::connect_timeout(&SocketAddr::from(([127, 0, 0, 1], port())), Duration::from_millis(500)).is_ok()
}

/// Starts the emulator server if none answers. It belongs to this window (--owner): it saves and stops
/// when the window is gone. It leaves the window's job (the agent dies with the window, not the game).
///
/// `replay`: the server plays that game's recording again instead of the current game (engine --replay).
pub fn ensure_server(owner: u32, replay: Option<&str>) -> Result<(), String> {
    // a running server (it holds the lock) can be busy or still starting: wait for it, never start a second one
    if server_alive() {
        for _ in 0..80 {
            if server_up() {
                return Ok(());
            }
            if !server_alive() {
                break;
            }
            std::thread::sleep(Duration::from_millis(250));
        }
        if server_alive() {
            return Err(crate::model::tr("l'émulateur tourne mais ne répond pas", "the emulator runs but does not answer").into());
        }
    }
    let owner = owner.to_string();
    let mut args = vec!["--server", "--owner", owner.as_str()];
    if let Some(game) = replay {
        args.extend(["--replay", game]);
    }
    let flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP;
    let spawn = |extra: u32| {
        engine(&args, true)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(flags | extra)
            .spawn()
    };
    spawn(CREATE_BREAKAWAY_FROM_JOB).or_else(|_| spawn(0)).map_err(|e| crate::trf!("émulateur : {e}", "emulator: {e}"))?;
    for _ in 0..60 {
        std::thread::sleep(Duration::from_millis(250));
        if server_up() {
            return Ok(());
        }
    }
    Err(crate::model::tr("l'émulateur ne démarre pas", "the emulator does not start").into())
}

// --- the screen, shared by the server (games.FRAME_TAG) ------------------------------------------

pub struct Frames {
    view: *const u8,
    last: u32,
}

// the mapping lives as long as the process and is only read
unsafe impl Send for Frames {}

const HEADER: usize = 12; // counter u32, game frames u32, width u16, height u16
/// A DS's 3D graphics, at most this many times the console's size (the engine's games.HD_MAX).
pub const HD_MAX: usize = 6;
/// Where the HP the game's own bars show are: after the biggest picture (a DS's two screens, one over the other).
const BARS: usize = HEADER + 256 * 384 * 3 * HD_MAX * HD_MAX;
/// Bars at most (a triple battle), 4 bytes each: side u8 (0 none, 1 the player's, 2 the opponent's), place u8, HP u16.
const BARS_MAX: usize = 6;
const SIZE: usize = BARS + 4 * BARS_MAX;

impl Frames {
    pub fn open() -> Option<Frames> {
        use windows_sys::Win32::Foundation::INVALID_HANDLE_VALUE;
        use windows_sys::Win32::System::Memory::{CreateFileMappingW, MapViewOfFile, FILE_MAP_READ, PAGE_READWRITE};
        let name: Vec<u16> = frame_tag().encode_utf16().chain(Some(0)).collect();
        unsafe {
            let h = CreateFileMappingW(INVALID_HANDLE_VALUE, std::ptr::null(), PAGE_READWRITE, 0, SIZE as u32, name.as_ptr());
            if h.is_null() {
                return None;
            }
            let v = MapViewOfFile(h, FILE_MAP_READ, 0, 0, SIZE);
            if v.Value.is_null() {
                return None;
            }
            Some(Frames { view: v.Value as *const u8, last: u32::MAX })
        }
    }

    /// The engine's new picture, if there is one since the last call.
    pub fn next(&mut self) -> Option<Frame<'_>> {
        let h = unsafe { std::slice::from_raw_parts(self.view, HEADER) };
        let counter = u32::from_le_bytes([h[0], h[1], h[2], h[3]]);
        let (w, ht) = (u16::from_le_bytes([h[8], h[9]]) as usize, u16::from_le_bytes([h[10], h[11]]) as usize);
        // (the height's high bit: the rows go from the bottom up, as the graphics card gives them)
        let (h_px, up) = (ht & 0x7fff, ht & 0x8000 != 0);
        if counter == self.last || w == 0 || h_px == 0 || w * h_px * 3 > BARS - HEADER {
            return None;
        }
        self.last = counter;
        let rgb = unsafe { std::slice::from_raw_parts(self.view.add(HEADER), w * h_px * 3) };
        let b = unsafe { std::slice::from_raw_parts(self.view.add(BARS), 4 * BARS_MAX) };
        let bars = b.chunks_exact(4).filter(|b| b[0] > 0).map(|b| Bar { foe: b[0] == 2, place: b[1] as usize, hp: u16::from_le_bytes([b[2], b[3]]) }).collect();
        Some(Frame { count: u32::from_le_bytes([h[4], h[5], h[6], h[7]]), w, h: h_px, bars, up, rgb })
    }
}

/// The HP one of the game's own bars shows in a picture (it drains some HP at a time): the opponent's Pokémon number
/// `place` on the field, or the player's in that place of the team.
#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Bar {
    pub foe: bool,
    pub place: usize,
    pub hp: u16,
}

/// A picture where the engine wrote it: to be used at once, the next one comes over it.
pub struct Frame<'a> {
    /// the game's frame counter
    pub count: u32,
    pub w: usize,
    pub h: usize,
    pub bars: Vec<Bar>,
    up: bool,
    rgb: &'a [u8],
}

impl Frame<'_> {
    /// Its rows of RGB, from the top.
    pub fn rows(&self) -> impl Iterator<Item = &[u8]> {
        let n = self.w * 3;
        (0..self.h).map(move |y| &self.rgb[(if self.up { self.h - 1 - y } else { y }) * n..][..n])
    }
}

// --- the job: closing the window (however) kills the agent ---------------------------------------

pub fn kill_children_on_exit() {
    use windows_sys::Win32::System::JobObjects::*;
    use windows_sys::Win32::System::Threading::GetCurrentProcess;
    unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return;
        }
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;
        SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const _,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        AssignProcessToJobObject(job, GetCurrentProcess());
        // the handle stays open for the life of the process (closing it kills the children)
    }
}

/// claude.exe from PATH (Claude Code), like the shell finds it.
pub fn claude_exe() -> PathBuf {
    let path = std::env::var_os("PATH").unwrap_or_default();
    for dir in std::env::split_paths(&path) {
        for name in ["claude.exe", "claude.cmd"] {
            let p = dir.join(name);
            if p.is_file() {
                return p;
            }
        }
    }
    let home = std::env::var_os("USERPROFILE").map(PathBuf::from).unwrap_or_default();
    let p = home.join(".local").join("bin").join("claude.exe");
    if p.is_file() {
        p
    } else {
        PathBuf::from("claude")
    }
}
