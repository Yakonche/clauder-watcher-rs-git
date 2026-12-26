//! The game's picture made ready for the window: a DS's 3D graphics in high resolution, the pixel art filters, the
//! period colours. Only what the owner sees: the agent's screenshots stay at the console's size, unfiltered.

use eframe::egui::{Color32, ColorImage};

/// A picture: rows of RGB from the top.
#[derive(Clone, PartialEq)]
pub(crate) struct Pic {
    pub rgb: Vec<u8>,
    pub w: usize,
    pub h: usize,
}

/// A DS's picture (its two screens, one above the other) k times the console's size: k; None for another console.
pub(crate) fn ds_scale(w: usize, h: usize) -> Option<usize> {
    (w > 0 && w % 256 == 0 && h * 256 == w * 384).then_some(w / 256)
}

impl Pic {
    pub fn crop(&self, x: usize, y: usize, w: usize, h: usize) -> Pic {
        let rgb = (y..y + h).flat_map(|r| &self.rgb[(r * self.w + x) * 3..(r * self.w + x + w) * 3]).copied().collect();
        Pic { rgb, w, h }
    }

    /// At the console's size: each pixel the one in the middle of its square, as the console itself would draw it.
    pub fn reduced(&self, k: usize) -> Pic {
        let (w, h, mid) = (self.w / k, self.h / k, k / 2);
        let mut rgb = Vec::with_capacity(w * h * 3);
        for y in 0..h {
            for x in 0..w {
                let at = ((y * k + mid) * self.w + x * k + mid) * 3;
                rgb.extend_from_slice(&self.rgb[at..at + 3]);
            }
        }
        Pic { rgb, w, h }
    }

    pub fn image(&self) -> ColorImage {
        ColorImage::from_rgb([self.w, self.h], &self.rgb)
    }
}

/// Whether a look redraws the pixels themselves (the others only change how they are shown).
pub(crate) fn pixel_art(look: &str) -> bool {
    matches!(look, "xbrz" | "hqx" | "scale")
}

/// How a screen's picture is shown.
#[derive(Clone, PartialEq, Default)]
pub(crate) struct How {
    /// the setting `look`
    pub look: String,
    /// a DS's 3D graphics in high resolution
    pub hd: bool,
    /// screen pixels per console pixel where it is shown
    pub shown: usize,
    /// a GBA's or a DS's colours (else a Game Boy Color's)
    pub gba: bool,
}

/// The picture of one screen (`k` times the console's size) as `how` shows it, and whether it is to be drawn
/// smoothed (its pixels are not whole multiples of the screen's, or the owner wants it so).
pub(crate) fn draw(pic: &Pic, k: usize, how: &How) -> (ColorImage, bool) {
    let art = pixel_art(&how.look) && how.shown > 1;
    // (3D in high resolution has no pixels left to redraw: a pixel art filter takes the console's own picture)
    let small = k > 1 && (!how.hd || pixel_art(&how.look));
    let mut own = small.then(|| pic.reduced(k));
    if how.look.starts_with("lcd") {
        super::lcd_colours(&mut own.get_or_insert_with(|| pic.clone()).rgb, how.gba);
    }
    let shown = own.as_ref().unwrap_or(pic);
    let k = if small { 1 } else { k };
    if art && k == 1 {
        return (redraw(shown, &how.look, factor(shown.w, shown.h, how.shown)), true);
    }
    (shown.image(), how.look == "lisse" || (k > 1 && k != how.shown))
}

/// A picture `n` times bigger, each pixel a square: what moves between two pictures can then do so by less than one of
/// the console's pixels.
pub(crate) fn enlarged(p: &ColorImage, n: usize) -> ColorImage {
    let [w, h] = p.size;
    let mut pixels = Vec::with_capacity(w * n * h * n);
    for row in p.pixels.chunks_exact(w) {
        let at = pixels.len();
        row.iter().for_each(|c| pixels.extend(std::iter::repeat_n(*c, n)));
        (1..n).for_each(|_| pixels.extend_from_within(at..at + w * n));
    }
    ColorImage { size: [w * n, h * n], pixels }
}

/// How many times to enlarge a `w` x `h` picture shown `n` times bigger for that: a divisor of `n` (its squares stay
/// whole), as large as can be made again at each picture.
pub(crate) fn finer(w: usize, h: usize, n: usize) -> usize {
    (1..=n.max(1)).rev().find(|f| n % f == 0 && w * h * f * f <= 1_900_000).unwrap_or(1)
}

/// How many times bigger a pixel art filter makes a picture shown `n` times bigger: as much, up to a size the
/// window can make again at each picture (a DS screen x5, a GBA's x6: 3 to 7 ms; four threads were slower). Past it
/// the graphics card stretches the result.
fn factor(w: usize, h: usize, n: usize) -> usize {
    (2..=n.clamp(2, 6)).rev().find(|f| w * h * f * f <= 1_400_000).unwrap_or(2)
}

/// A picture redrawn by a pixel art filter, up to `n` times bigger (as far as the filter goes).
fn redraw(p: &Pic, look: &str, n: usize) -> ColorImage {
    let (w, h) = (p.w, p.h);
    let opaque = |px: &[u8]| Color32::from_rgb(px[0], px[1], px[2]);
    match look {
        "xbrz" => {
            let rgba: Vec<u8> = p.rgb.chunks_exact(3).flat_map(|c| [c[0], c[1], c[2], 255]).collect();
            // (at the picture's edge the filter blends with what is outside, transparent: its colour is right)
            let out = xbrz::scale_rgba(&rgba, w, h, n);
            ColorImage { size: [w * n, h * n], pixels: out.chunks_exact(4).map(opaque).collect() }
        }
        "hqx" => {
            let n = n.min(4);
            let src: Vec<u32> = p.rgb.chunks_exact(3).map(|c| 0xff00_0000 | (c[0] as u32) << 16 | (c[1] as u32) << 8 | c[2] as u32).collect();
            let mut out = vec![0u32; src.len() * n * n];
            let f = [hqx::hq2x, hqx::hq3x, hqx::hq4x][n - 2];
            f(&src, &mut out, w as u32, h as u32);
            ColorImage { size: [w * n, h * n], pixels: out.iter().map(|v| Color32::from_rgb((v >> 16) as u8, (v >> 8) as u8, *v as u8)).collect() }
        }
        _ => {
            let src: Vec<Color32> = p.rgb.chunks_exact(3).map(opaque).collect();
            let (size, pixels) = match n {
                2 => ([w * 2, h * 2], scale2x(&src, w, h)),
                3 => ([w * 3, h * 3], scale3x(&src, w, h)),
                4 | 5 => ([w * 4, h * 4], scale2x(&scale2x(&src, w, h), w * 2, h * 2)),
                _ => ([w * 6, h * 6], scale2x(&scale3x(&src, w, h), w * 3, h * 3)),
            };
            ColorImage { size, pixels }
        }
    }
}

/// The eight neighbours and the pixel itself, `[row][column]`; the edge's own pixel past the edge.
fn around(p: &[Color32], w: usize, h: usize, x: usize, y: usize) -> [[Color32; 3]; 3] {
    let xs = [x.saturating_sub(1), x, (x + 1).min(w - 1)];
    [y.saturating_sub(1), y, (y + 1).min(h - 1)].map(|r| xs.map(|c| p[r * w + c]))
}

/// Scale2x (AdvanceMAME): each pixel becomes four, a corner taking its two neighbours' colour when they agree.
fn scale2x(p: &[Color32], w: usize, h: usize) -> Vec<Color32> {
    let mut out = vec![Color32::BLACK; w * h * 4];
    for y in 0..h {
        for x in 0..w {
            let [[_, b, _], [d, e, f], [_, g, _]] = around(p, w, h, x, y);
            let own = b == g || d == f;
            let o = (y * 2) * w * 2 + x * 2;
            out[o] = if !own && d == b { d } else { e };
            out[o + 1] = if !own && b == f { f } else { e };
            out[o + w * 2] = if !own && d == g { d } else { e };
            out[o + w * 2 + 1] = if !own && g == f { f } else { e };
        }
    }
    out
}

/// Scale3x, the same idea with nine.
fn scale3x(p: &[Color32], w: usize, h: usize) -> Vec<Color32> {
    let mut out = vec![Color32::BLACK; w * h * 9];
    for y in 0..h {
        for x in 0..w {
            let [[a, b, c], [d, e, f], [g, hh, i]] = around(p, w, h, x, y);
            let mut q = [e; 9];
            if b != hh && d != f {
                let (db, bf, dh, hf) = (d == b, b == f, d == hh, hh == f);
                q = [
                    if db { d } else { e },
                    if (db && e != c) || (bf && e != a) { b } else { e },
                    if bf { f } else { e },
                    if (db && e != g) || (dh && e != a) { d } else { e },
                    e,
                    if (bf && e != i) || (hf && e != c) { f } else { e },
                    if dh { d } else { e },
                    if (dh && e != i) || (hf && e != g) { hh } else { e },
                    if hf { f } else { e },
                ];
            }
            for (n, v) in q.into_iter().enumerate() {
                out[(y * 3 + n / 3) * w * 3 + x * 3 + n % 3] = v;
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A console picture with flat areas and diagonals, and the same k times bigger.
    fn sample(w: usize, h: usize, k: usize) -> Pic {
        let rgb = (0..w * k * h * k)
            .flat_map(|i| {
                let (x, y) = (i % (w * k) / k, i / (w * k) / k);
                if (x + y) / 7 % 2 == 0 { [255, 85, 0] } else { [(x * 4 % 256) as u8 & 0xfc, 170, 255] }
            })
            .collect();
        Pic { rgb, w: w * k, h: h * k }
    }

    fn how(look: &str, hd: bool, shown: usize) -> How {
        How { look: look.into(), hd, shown, gba: true }
    }

    #[test]
    fn ds_pictures_are_known_by_their_shape() {
        assert_eq!(ds_scale(256, 384), Some(1));
        assert_eq!(ds_scale(1024, 1536), Some(4));
        assert_eq!((ds_scale(240, 160), ds_scale(160, 144), ds_scale(0, 0)), (None, None, None));
    }

    #[test]
    fn a_high_resolution_picture_reduces_to_the_console_s() {
        for k in [2, 3, 4, 6] {
            let big = sample(64, 48, k);
            assert!(big.reduced(k) == sample(64, 48, 1));
        }
    }

    #[test]
    fn each_filter_gives_a_whole_multiple_and_keeps_flat_areas() {
        for look in ["xbrz", "hqx", "scale"] {
            for n in 2..9 {
                let (img, smooth) = draw(&sample(40, 30, 1), 1, &how(look, true, n));
                assert!(smooth && img.size[0] % 40 == 0 && img.size[1] * 40 == img.size[0] * 30, "{look} x{n}");
                assert_eq!(img.pixels.len(), img.size[0] * img.size[1]);
                assert!(img.size[0] / 40 <= n);
                let flat = Pic { rgb: [16, 32, 48].repeat(40 * 30), w: 40, h: 30 };
                assert!(draw(&flat, 1, &how(look, true, n)).0.pixels.iter().all(|p| *p == Color32::from_rgb(16, 32, 48)), "{look} x{n}");
            }
        }
    }

    #[test]
    fn an_enlarged_picture_has_whole_squares() {
        let p = sample(40, 30, 1).image();
        assert!(enlarged(&p, 3) == sample(40, 30, 3).image());
        assert_eq!([(240, 160, 6), (240, 160, 8), (256, 192, 5), (160, 144, 11), (240, 160, 1)].map(|(w, h, n)| finer(w, h, n)), [6, 4, 5, 1, 1]);
    }

    #[test]
    fn a_pixel_art_filter_takes_the_console_s_picture_the_others_the_fine_one() {
        let big = sample(64, 48, 4);
        for hd in [true, false] {
            assert_eq!(draw(&big, 4, &how("scale", hd, 3)).0.size, [192, 144]);
        }
        assert_eq!(draw(&big, 4, &how("lcd", true, 4)).0.size, [256, 192]);
        assert_eq!(draw(&big, 4, &how("net", false, 4)).0.size, [64, 48]);
        assert!(!draw(&big, 4, &how("net", true, 4)).1);
        assert!(draw(&big, 4, &how("net", true, 3)).1);
    }

    /// `cargo test --release -- --ignored --nocapture speed`: milliseconds a DS screen takes.
    #[test]
    #[ignore]
    fn speed() {
        for (look, k) in [("net", 1), ("net", 4), ("net", 6), ("lcd", 1), ("lcd", 4), ("lcd", 6), ("xbrz", 1), ("hqx", 1), ("scale", 1)] {
            for n in [4, 6] {
                let p = sample(256, 192, k);
                let t = std::time::Instant::now();
                (0..20).for_each(|_| drop(std::hint::black_box(draw(&p, k, &how(look, true, n)))));
                println!("{look} from x{k} shown x{n}: {:.2} ms", t.elapsed().as_secs_f64() * 50.0);
            }
        }
    }
}
