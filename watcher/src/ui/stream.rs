//! From the engine's pictures to the window's: a thread takes every picture as it comes, another makes it ready
//! (`filters`) with, when the owner wants the game smoother, the pictures between two of the game's own (`flow`), each
//! with the moment it is to be shown. The window only puts up the one whose time has come.

use super::filters::{self, ds_scale, How, Pic};
use super::flow;
use crate::sys::{Bar, Frames};
use eframe::egui::ColorImage;
use std::collections::VecDeque;
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};

/// A console's picture (59.7275 a second; a DS's 59.83: the clock below follows it).
const SLOT: f64 = 1.0 / 59.7275;

/// How the owner wants the screen.
#[derive(Clone, PartialEq, Default)]
pub(super) struct Want {
    pub how: How,
    /// screen pixels per console pixel where each screen is shown
    pub shown: [usize; 2],
    /// pictures a second asked for (setting `smooth`): 60, 120, or 0 = the game's own
    pub smooth: usize,
}

/// A screen's picture ready to be shown.
pub(super) struct Ready {
    pub at: Instant,
    pub img: Arc<ColorImage>,
    pub soft: bool,
    /// made between two of the game's
    pub made: bool,
}

/// What the window reads.
#[derive(Default)]
pub(super) struct Out {
    /// per screen, in order of time
    pub ready: [VecDeque<Ready>; 2],
    /// the last picture received of each screen, how many times the console's size it is
    pub pics: [Option<Arc<Pic>>; 2],
    pub scale: usize,
    /// a screen's console pixels, how many screens (0 before the first picture)
    pub size: (usize, usize),
    pub screens: usize,
    /// the game's frame counter
    pub count: u32,
    /// the HP the game's bars show, each with the moment its picture is shown (only when they change)
    pub bars: VecDeque<(Instant, Vec<Bar>)>,
    /// per screen, how long after its time the last picture was put up (seconds)
    lag: [f64; 2],
}

#[derive(Clone, Default)]
pub(super) struct Stream {
    pub want: Arc<Mutex<Want>>,
    pub out: Arc<Mutex<Out>>,
}

/// A new picture of the game: its screens that changed (one the same as the last is not sent).
struct Came {
    parts: [Option<Arc<Pic>>; 2],
    /// how many screens, and how many times the console's size
    screens: usize,
    k: usize,
    frame: u32,
    /// when it came by the beat; whether the game runs at its normal speed
    beat: (Instant, bool),
}

impl Stream {
    pub fn start() -> Stream {
        let me = Stream::default();
        let (tx, rx) = mpsc::sync_channel::<Came>(4);
        let (out, want) = (me.out.clone(), me.want.clone());
        std::thread::spawn(move || read(tx, out, want));
        let to = me.clone();
        std::thread::spawn(move || Maker::default().run(rx, to));
        me
    }
}

/// Every picture of the engine, as soon as it is there.
fn read(tx: mpsc::SyncSender<Came>, out: Arc<Mutex<Out>>, want: Arc<Mutex<Want>>) {
    let mut frames = loop {
        match Frames::open() {
            Some(f) => break f,
            None => std::thread::sleep(Duration::from_millis(200)),
        }
    };
    let mut clock = Clock::default();
    let mut last = Instant::now();
    // the last screens sent, and what they were made from
    let mut old: [Option<Arc<Pic>>; 2] = [None, None];
    loop {
        if let Some(f) = frames.next() {
            last = Instant::now();
            let beat = clock.beat(f.count, last);
            let smooth = want.lock().unwrap().smooth;
            {
                let mut out = out.lock().unwrap();
                out.count = f.count;
                if out.bars.back().is_none_or(|b| b.1 != f.bars) {
                    // (with its picture: later when the game is made smoother)
                    let wait = if smooth > 0 && beat.1 { delay(smooth, f.w == 240) * SLOT } else { 0.0 };
                    out.bars.push_back((beat.0 + Duration::from_secs_f64(wait), f.bars.clone()));
                    if out.bars.len() > 60 {
                        out.bars.pop_front();
                    }
                }
            }
            let ds = ds_scale(f.w, f.h);
            let screens = if ds.is_some() { 2 } else { 1 };
            let h = f.h / screens;
            let mut parts = [None, None];
            for (i, part) in parts.iter_mut().enumerate().take(screens) {
                let rows = || f.rows().skip(i * h).take(h);
                // (the graphics card's colours: the low bits the console's own picture has)
                let full = |v: u8| if ds.is_some() { v | v >> 6 } else { v };
                let same = |p: &Pic| p.w == f.w && p.h == h && p.rgb.chunks_exact(f.w * 3).zip(rows()).all(|(a, b)| a.iter().zip(b).fold(0, |d, (a, b)| d | (a ^ full(*b))) == 0);
                if old[i].as_ref().is_some_and(|p| same(p)) {
                    continue;
                }
                let mut rgb = Vec::with_capacity(f.w * h * 3);
                rows().for_each(|r| rgb.extend(r.iter().map(|v| full(*v))));
                *part = Some(Arc::new(Pic { rgb, w: f.w, h }));
            }
            if parts.iter().any(|p| p.is_some()) {
                let keep = parts.clone();
                match tx.try_send(Came { parts, screens, k: ds.unwrap_or(1), frame: f.count, beat }) {
                    Err(mpsc::TrySendError::Disconnected(_)) => return,
                    // (the maker is behind: left out, and sent again with the next one)
                    Err(mpsc::TrySendError::Full(_)) => {}
                    Ok(()) => keep.into_iter().zip(&mut old).filter(|(k, _)| k.is_some()).for_each(|(k, o)| *o = k),
                }
            }
        }
        std::thread::sleep(Duration::from_millis(if last.elapsed().as_millis() < 100 { 1 } else { 5 }));
    }
}

/// The regular beat of the game's pictures behind their uneven coming.
#[derive(Default)]
struct Clock {
    /// the last picture: its number, when it came by the beat, and as it really came
    last: Option<(u32, Instant, Instant)>,
    /// seconds a picture takes, in the mean
    rate: f64,
}

impl Clock {
    /// When picture `frame`, come at `at`, came by the beat; whether the game runs at its normal speed.
    fn beat(&mut self, frame: u32, at: Instant) -> (Instant, bool) {
        let mut on = at;
        if let Some((n, beat, came)) = self.last.filter(|l| frame > l.0 && frame - l.0 < 30) {
            let n = (frame - n) as f64;
            let each = at.duration_since(came).as_secs_f64() / n;
            self.rate += (each - self.rate) * (n / 20.0).min(1.0);
            let due = beat + Duration::from_secs_f64(n * SLOT);
            let late = if at >= due { at.duration_since(due).as_secs_f64() } else { -due.duration_since(at).as_secs_f64() };
            if late.abs() < 0.03 {
                on = if late >= 0.0 { due + Duration::from_secs_f64(late * 0.05) } else { due - Duration::from_secs_f64(-late * 0.05) };
            }
        } else {
            self.rate = SLOT;
        }
        self.last = Some((frame, on, at));
        (on, (0.75..1.4).contains(&(self.rate / SLOT)))
    }
}

/// How long after its coming a picture is shown (in pictures of the console), the time to make those before it.
fn delay(smooth: usize, gba: bool) -> f64 {
    match (smooth, gba) {
        (60, _) => 1.75,
        // (a GBA game moves at each picture: one is enough between two)
        (_, true) => 1.25,
        _ => 2.5,
    }
}

/// The moments between two pictures `gap` frames apart, for `smooth` pictures a second: each its share of the way and
/// how long before the second one (in pictures of the console).
fn steps(gap: u32, smooth: usize) -> Vec<(f32, f64)> {
    // (held longer, it is not a movement: a sprite's two poses, a pause)
    if !(1..=3).contains(&gap) {
        return vec![];
    }
    let per = smooth / 60;
    let n = gap as usize * per;
    (1..n).map(|j| (j as f32 / n as f32, (n - j) as f64 / per as f64)).collect()
}

/// A screen's last picture: the game's, at the console's size, and as shown (filtered; drawn smoothed or not).
struct Held {
    pic: Arc<Pic>,
    small: Pic,
    img: Arc<ColorImage>,
    soft: bool,
    frame: u32,
}

#[derive(Default)]
struct Maker {
    held: [Option<Held>; 2],
    k: usize,
    want: Want,
    /// when the last picture given to the window is shown
    until: Option<Instant>,
}

impl Maker {
    fn run(mut self, rx: mpsc::Receiver<Came>, to: Stream) {
        loop {
            let came = rx.recv_timeout(Duration::from_millis(30));
            let want = to.want.lock().unwrap().clone();
            let changed = want != self.want;
            self.want = want;
            match came {
                Ok(came) => self.take(came, &to, changed),
                Err(mpsc::RecvTimeoutError::Timeout) => {}
                Err(mpsc::RecvTimeoutError::Disconnected) => return,
            }
            if changed {
                // (another filter, another size: the picture in place made again)
                for i in 0..2 {
                    let Some(h) = &self.held[i] else { continue };
                    let at = self.until.unwrap_or_else(Instant::now);
                    let (img, soft) = self.drawn(i, &h.pic);
                    give(&to, i, Ready { at, img: img.clone(), soft, made: false });
                    if let Some(h) = &mut self.held[i] {
                        (h.img, h.soft) = (img, soft);
                    }
                }
            }
        }
    }

    /// Screen `i`'s picture as the owner wants to see it, and whether it is drawn smoothed.
    fn drawn(&self, i: usize, pic: &Pic) -> (Arc<ColorImage>, bool) {
        let how = How { shown: self.want.shown[i].max(1), gba: pic.w >= 240, ..self.want.how.clone() };
        let (img, soft) = filters::draw(pic, self.k, &how);
        // (at the console's size, a picture between two could only move by whole pixels of the console)
        let small = img.size[0] == pic.w / self.k;
        let n = if self.want.smooth > 0 && small { filters::finer(img.size[0], img.size[1], how.shown) } else { 1 };
        (Arc::new(if n > 1 { filters::enlarged(&img, n) } else { img }), soft)
    }

    fn take(&mut self, came: Came, to: &Stream, changed: bool) {
        let Came { parts, screens, k, frame, beat: (beat, normal) } = came;
        // (late, when every picture moves at the largest size: the game's own first)
        let behind = beat.elapsed().as_secs_f64() > 1.3 * SLOT;
        let Some((w, h)) = parts.iter().flatten().next().map(|p| (p.w, p.h)) else { return };
        // (a GBA's pictures are 60 a second already)
        let gba = screens == 1 && w >= 240;
        let smooth = if normal && !(gba && self.want.smooth == 60) { self.want.smooth } else { 0 };
        let show = if smooth > 0 { beat + Duration::from_secs_f64(delay(smooth, gba) * SLOT) } else { beat };
        self.k = k;
        if screens == 1 {
            self.held[1] = None;
        }
        {
            let mut out = to.out.lock().unwrap();
            parts.iter().zip(&mut out.pics).filter(|(p, _)| p.is_some()).for_each(|(p, o)| *o = p.clone());
            (out.scale, out.size, out.screens) = (k, (w / k, h / k), screens);
            if screens == 1 {
                out.ready[1].clear();
                out.pics[1] = None;
            }
        }
        for (i, new) in parts.into_iter().enumerate() {
            let Some(new) = new else { continue };
            let small = if k > 1 { new.reduced(k) } else { (*new).clone() };
            let old = self.held[i].as_ref().filter(|p| smooth > 0 && !changed && !behind && self.want.shown[i] > 0 && (p.pic.w, p.pic.h) == (new.w, new.h));
            let when = old.map_or(vec![], |old| steps(frame.saturating_sub(old.frame), smooth));
            // (what moved, looked for while the picture is drawn)
            let ((img, soft), moves) = std::thread::scope(|s| {
                let moves = old.filter(|_| !when.is_empty()).map(|old| s.spawn(|| flow::moves(&old.pic, &new, k, &old.small, &small)));
                (self.drawn(i, &new), moves.and_then(|m| m.join().ok()))
            });
            if let (Some(old), Some(moves)) = (old.filter(|p| p.img.size == img.size), moves) {
                // each on its own thread: the first is wanted some milliseconds from now
                std::thread::scope(|s| {
                    let jobs: Vec<_> = when
                        .iter()
                        .map(|&(t, before)| {
                            let (img, new, moves) = (&img, &new, &moves);
                            s.spawn(move || {
                                let made = flow::between(&old.img, img, img.size[0] * k / new.w, moves, t)?;
                                Some(Ready { at: show - Duration::from_secs_f64(before * SLOT), img: Arc::new(made), soft, made: true })
                            })
                        })
                        .collect();
                    for made in jobs.into_iter().filter_map(|j| j.join().ok().flatten()) {
                        give(to, i, made);
                    }
                });
            }
            give(to, i, Ready { at: show, img: img.clone(), soft, made: false });
            self.held[i] = Some(Held { pic: new, small, img, soft, frame });
        }
        self.until = Some(show);
    }
}

fn give(to: &Stream, i: usize, r: Ready) {
    let q = &mut to.out.lock().unwrap().ready[i];
    // (nothing is shown before what is already waiting: going back to the game's own pace)
    while q.back().is_some_and(|b| b.at > r.at) {
        q.pop_back();
    }
    q.push_back(r);
    // (the window does not paint: minimized)
    while q.len() > 12 {
        q.pop_front();
    }
}

impl Out {
    /// The HP the game's bars show in the picture put up at `now`. The last ones stay, for `read` to compare with.
    pub fn bars(&mut self, now: Instant) -> Vec<Bar> {
        while self.bars.get(1).is_some_and(|b| b.0 <= now) {
            self.bars.pop_front();
        }
        self.bars.front().map(|b| b.1.clone()).unwrap_or_default()
    }

    /// Screen `i`'s picture whose time has come at the paint made at `now`, if there is a new one; `refresh`: seconds
    /// between two paints. The paints and the pictures have each their own beat: a picture is put up at the paint that
    /// keeps it as far behind its time as the one before, so that they stay evenly apart.
    pub fn due(&mut self, i: usize, now: Instant, refresh: f64) -> Option<Ready> {
        let q = &mut self.ready[i];
        let mut found = None;
        while let Some(r) = q.front() {
            let age = if now >= r.at { now.duration_since(r.at).as_secs_f64() } else { -r.at.duration_since(now).as_secs_f64() };
            if age < self.lag[i] - refresh / 2.0 {
                break;
            }
            // (followed slowly, both beats being a little uneven; after a pause, taken as it is)
            let lag = if (age - self.lag[i]).abs() < refresh / 2.0 { self.lag[i] + (age - self.lag[i]) * 0.1 } else { age };
            // (the two beats drift apart: a whole paint sooner or later now and then)
            self.lag[i] = if lag > refresh { (lag - refresh).min(refresh) } else if lag < 0.0 { (lag + refresh).max(0.0) } else { lag };
            found = q.pop_front();
        }
        found
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The HP of the game's bars come with their picture: not before its time, the last ones staying until the next.
    #[test]
    fn bars_wait_for_their_picture() {
        let t = Instant::now();
        let at = |ms: u64| t + Duration::from_millis(ms);
        let hp = |hp| vec![Bar { foe: true, place: 0, hp }];
        let mut out = Out { bars: [(at(0), vec![]), (at(20), hp(40)), (at(40), hp(39)), (at(60), hp(38))].into(), ..Default::default() };
        assert_eq!(out.bars(at(10)), vec![]);
        assert_eq!(out.bars(at(25)), hp(40));
        assert_eq!(out.bars(at(70)), hp(38)); // (a paint missed: the newest due)
        assert_eq!(out.bars(at(900)), hp(38));
        assert_eq!(Out::default().bars(at(0)), vec![]);
    }

    /// `cargo test --release -- --ignored --nocapture steps_speed`: each step for a DS screen 6 times the console's size.
    #[test]
    #[ignore]
    fn steps_speed() {
        let (w, h) = (256, 192);
        for k in [4, 6] {
            let pic = |x: usize| Pic { w: w * k, h: h * k, rgb: (0..w * k * h * k).flat_map(|i| { let v = ((i % (w * k) / k + x) / 5 * 7919 + i / (w * k) / k / 5 * 104729) % 251; [v as u8, (v * 3) as u8, (v * 7) as u8] }).collect() };
            let (a, b) = (pic(0), pic(4));
            let ms = |name: &str, f: &mut dyn FnMut()| { let t = Instant::now(); (0..10).for_each(|_| f()); println!("x{k} {name}: {:.1} ms", t.elapsed().as_secs_f64() * 100.0); };
            let (sa, sb) = (a.reduced(k), b.reduced(k));
            let m = flow::moves(&a, &b, k, &sa, &sb);
            let how = How { look: "net".into(), hd: true, shown: k, gba: true };
            let (ia, ib) = (a.image(), b.image());
            ms("copy", &mut || drop(std::hint::black_box(a.rgb.to_vec())));
            ms("reduced", &mut || drop(std::hint::black_box(a.reduced(k))));
            ms("moves", &mut || drop(std::hint::black_box(flow::moves(&a, &b, k, &sa, &sb))));
            ms("between", &mut || drop(std::hint::black_box(flow::between(&ia, &ib, k, &m, 0.5))));
            ms("draw", &mut || drop(std::hint::black_box(filters::draw(&a, k, &how))));
            ms("three at once", &mut || std::thread::scope(|s| for t in [0.25, 0.5, 0.75] { let (ia, ib, m) = (&ia, &ib, &m); s.spawn(move || flow::between(ia, ib, k, m, t)); }));
        }
    }

    #[test]
    fn the_pictures_between_two_are_evenly_apart() {
        assert_eq!(steps(2, 60), vec![(0.5, 1.0)]);
        assert_eq!(steps(2, 120), vec![(0.25, 1.5), (0.5, 1.0), (0.75, 0.5)]);
        assert_eq!(steps(1, 120), vec![(0.5, 0.5)]);
        assert!(steps(1, 60).is_empty() && steps(9, 120).is_empty() && steps(0, 120).is_empty());
        // (none is wanted before the second picture has come)
        for (s, gba) in [(60, false), (120, false)] {
            assert!(steps(2, s).iter().all(|(_, before)| *before < delay(s, gba)));
        }
        assert!(steps(1, 120)[0].1 < delay(120, true));
    }

    #[test]
    fn the_beat_is_even_though_the_pictures_are_not() {
        let t0 = Instant::now();
        let mut c = Clock::default();
        let mut on = vec![];
        for i in 0..200u32 {
            // up to 4 ms late, unevenly
            let late = [0.0, 0.004, 0.001, 0.003, 0.0, 0.002][i as usize % 6];
            let (b, normal) = c.beat(i, t0 + Duration::from_secs_f64(i as f64 * SLOT + late));
            assert!(normal);
            on.push(b.duration_since(t0).as_secs_f64());
        }
        for w in on[50..].windows(2) {
            assert!((w[1] - w[0] - SLOT).abs() < 0.0006, "{}", w[1] - w[0]);
        }
        // three times the speed: seen as such, nothing is made
        let mut normal = true;
        for i in 0..60u32 {
            normal = c.beat(200 + i, t0 + Duration::from_secs_f64(200.0 * SLOT + i as f64 * SLOT / 3.0)).1;
        }
        assert!(!normal);
    }

    #[test]
    fn a_picture_waits_for_its_time_and_the_late_ones_are_skipped() {
        let s = Stream::default();
        let t0 = Instant::now() + Duration::from_secs(1);
        let at = |ms: f64| t0 + Duration::from_secs_f64(ms / 1000.0);
        let ready = |ms: usize| Ready { at: at(ms as f64), img: Arc::new(ColorImage::new([ms, 1], eframe::egui::Color32::BLACK)), soft: false, made: false };
        [10, 40, 70].into_iter().for_each(|ms| give(&s, 0, ready(ms)));
        let mut out = s.out.lock().unwrap();
        assert!(out.due(0, at(0.0), 0.008).is_none());
        assert_eq!(out.due(0, at(45.0), 0.008).unwrap().img.size[0], 40);
        assert!(out.due(0, at(53.0), 0.008).is_none());
        drop(out);
        give(&s, 0, ready(50));
        assert_eq!(s.out.lock().unwrap().ready[0].len(), 1);
    }

    #[test]
    fn pictures_stay_evenly_apart_on_a_screen_with_its_own_beat() {
        // a 119.88 Hz screen, pictures twice or as many times a second, both a little uneven
        const PAINT: f64 = 1.0 / 119.88;
        for per in [1.0, 2.0] {
            let s = Stream::default();
            let t0 = Instant::now() + Duration::from_secs(1);
            let on = |t: f64| t0 + Duration::from_secs_f64(t);
            let shake = |i: usize, by: f64| ((i * 7919 % 101) as f64 / 50.0 - 1.0) * by;
            let (mut n, mut put) = (0usize, vec![]);
            for i in 1..2400usize {
                let now = i as f64 * PAINT + shake(i, 0.0004);
                while (n as f64) * SLOT / per < now + 0.02 {
                    let at = on(n as f64 * SLOT / per + 0.001 + shake(n + 5, 0.0008));
                    give(&s, 0, Ready { at, img: Arc::new(ColorImage::new([1, 1], eframe::egui::Color32::BLACK)), soft: false, made: false });
                    n += 1;
                }
                if s.out.lock().unwrap().due(0, on(now), PAINT).is_some() {
                    put.push(i);
                }
            }
            let uneven = put.windows(2).skip(20).filter(|w| w[1] - w[0] != (2.0 / per) as usize).count();
            // (20 seconds: the two beats slip by one paint every 4 seconds or so)
            assert!(uneven <= 20, "{per}: {uneven} uneven of {}", put.len());
        }
    }
}
