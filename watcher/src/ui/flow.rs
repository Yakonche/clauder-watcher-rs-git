//! Pictures made between two of the game's own, so that what moves does so more smoothly (setting `smooth`). A made
//! picture is the nearest of the two, moved as a whole along the scenery's motion (it varies over the picture: a DS's
//! camera looks down at an angle), with the player and the things that move by themselves put over it as layers, cut
//! out whole. So nothing can be torn: what no single motion explains (a pose, an effect of light) just stays as it is
//! in the nearest picture. Pixels are moved, never blended, but for a fade.

use super::filters::Pic;
use eframe::egui::{Color32, ColorImage};

/// The side of the squares looked for in the next picture, and how far (console pixels).
const SQUARE: usize = 8;
const REACH: i32 = 12;
/// A square found again: at most this difference (of its 64 pixels' brightness).
const FOUND: u32 = 64 * 13;

type Move = (i32, i32);

/// How the player moves on the screen: not at all, or up and down (and aside) by a pixel at each step.
const STEPS: [Move; 9] = [(0, 0), (0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)];

/// The player (and the text boxes) in front of a scenery that moves: cut out of each picture whole, so that a change of
/// pose tears nothing, with what it hides taken from the other picture.
#[derive(Debug, Clone, PartialEq)]
struct Front {
    /// its motion from one picture to the other
    step: Move,
    /// how many times the console's size `spot`, `a` and `b` are
    g: usize,
    /// the console's pixels it may be on, or hide
    near: Vec<bool>,
    /// where `a` and `b` are in the pictures as drawn: x, y, width, height
    spot: [usize; 4],
    /// the pixels it is on in each picture
    a: Vec<bool>,
    b: Vec<bool>,
}

/// What moved between two pictures of one screen, at the console's size.
#[derive(Debug, Clone, PartialEq)]
pub(crate) struct Moves {
    /// the camera's motion at (x, y): dx = c[0] + c[1] x + c[2] y, dy = c[3] + c[4] x + c[5] y
    camera: [f32; 6],
    /// what moves by itself over the scenery, the player last
    fronts: Vec<Front>,
    /// how much of the picture nothing explains, in hundredths
    lost: usize,
    /// the same picture, lighter or darker
    fade: bool,
}

fn light(p: &Pic) -> Vec<u8> {
    p.rgb.chunks_exact(3).map(|c| ((c[0] as u32 * 2 + c[1] as u32 * 5 + c[2] as u32) >> 3) as u8).collect()
}

/// The difference of two rows of 8 pixels from the start of `a` and of `b`, pictures `w` wide.
fn apart(a: &[u8], b: &[u8], w: usize) -> u32 {
    use std::arch::x86_64::*;
    let (a, b) = (&a[..w + SQUARE], &b[..w + SQUARE]);
    // (within the two slices just taken; these instructions are part of every x64 processor)
    unsafe {
        let two = |p: &[u8]| _mm_unpacklo_epi64(_mm_loadl_epi64(p.as_ptr().cast()), _mm_loadl_epi64(p.as_ptr().add(w).cast()));
        let d = _mm_sad_epu8(two(a), two(b));
        (_mm_cvtsi128_si32(d) + _mm_cvtsi128_si32(_mm_srli_si128::<8>(d))) as u32
    }
}

/// Each square of `a` looked for in `b`: its motion, when it is found and is not a flat colour (which fits anywhere).
fn search(a: &[u8], b: &[u8], w: usize, h: usize) -> Vec<Option<Move>> {
    let mut out = Vec::with_capacity(w / SQUARE * (h / SQUARE));
    for y in (0..h / SQUARE).map(|v| v * SQUARE) {
        for x in (0..w / SQUARE).map(|v| v * SQUARE) {
            let own = (0..SQUARE).flat_map(|r| &a[(y + r) * w + x..][..SQUARE]);
            let (lo, hi) = own.fold((255u8, 0u8), |(l, m), v| (l.min(*v), m.max(*v)));
            if hi - lo < 16 {
                out.push(None);
                continue;
            }
            let (mut best, mut found) = (u32::MAX, (0, 0));
            let mut try_at = |dx: i32, dy: i32| {
                let (x0, y0) = (x as i32 + dx, y as i32 + dy);
                if x0 < 0 || y0 < 0 || x0 as usize + SQUARE > w || y0 as usize + SQUARE > h {
                    return;
                }
                // (of two places as good, the nearest)
                let mut d = 2 * (dx.abs() + dy.abs()) as u32;
                for r in (0..SQUARE).step_by(2) {
                    d += apart(&a[(y + r) * w + x..], &b[(y0 as usize + r) * w + x0 as usize..], w);
                    if d >= best {
                        return;
                    }
                }
                (best, found) = (d, (dx, dy));
            };
            try_at(0, 0);
            for dy in -REACH..=REACH {
                for dx in -REACH..=REACH {
                    try_at(dx, dy);
                }
            }
            out.push((best <= FOUND).then_some(found));
        }
    }
    out
}

/// The commonest motion among `found`; `loose`, those one pixel apart counted together (a 3D scenery's falls between).
fn commonest(found: &[Option<Move>], loose: bool) -> Option<Move> {
    const N: i32 = 2 * REACH + 3;
    let mut votes = vec![0usize; (N * N) as usize];
    let at = |(dx, dy): Move| ((dy + REACH + 1) * N + dx + REACH + 1) as usize;
    found.iter().flatten().for_each(|m| votes[at(*m)] += 1);
    let near = |(x, y): Move| (-1..=1).flat_map(|j| (-1..=1).map(move |i| (x + i, y + j))).map(|m| votes[at(m)]).sum::<usize>();
    let all = (-REACH..=REACH).flat_map(|y| (-REACH..=REACH).map(move |x| (x, y))).filter(|m| votes[at(*m)] > 0);
    // (of two as common, the shortest)
    all.max_by_key(|m| (if loose { near(*m) } else { 0 }, votes[at(*m)], -(m.0.abs() + m.1.abs())))
}

/// The plane nearest to `points` (x, y, dx, dy), least squares around their middle. None: too close together, or on a
/// line, they say nothing of a slope.
fn fit(points: &[(f64, f64, f64, f64)]) -> Option<[f32; 6]> {
    let n = points.len() as f64;
    let mean = |f: fn(&(f64, f64, f64, f64)) -> f64| points.iter().map(f).sum::<f64>() / n;
    let (mx, my, mu, mv) = (mean(|p| p.0), mean(|p| p.1), mean(|p| p.2), mean(|p| p.3));
    let sum = |f: &dyn Fn(&(f64, f64, f64, f64)) -> f64| points.iter().map(f).sum::<f64>();
    let (xx, yy, xy) = (sum(&|p| (p.0 - mx).powi(2)), sum(&|p| (p.1 - my).powi(2)), sum(&|p| (p.0 - mx) * (p.1 - my)));
    let det = xx * yy - xy * xy;
    if det < 1e6 * n {
        return None;
    }
    let slopes = |xv: f64, yv: f64| ((xv * yy - yv * xy) / det, (yv * xx - xv * xy) / det);
    let (ux, uy) = slopes(sum(&|p| (p.0 - mx) * (p.2 - mu)), sum(&|p| (p.1 - my) * (p.2 - mu)));
    let (vx, vy) = slopes(sum(&|p| (p.0 - mx) * (p.3 - mv)), sum(&|p| (p.1 - my) * (p.3 - mv)));
    Some([mu - ux * mx - uy * my, ux, uy, mv - vx * mx - vy * my, vx, vy].map(|v| v as f32))
}

/// The camera's motion at (x, y).
fn at(c: &[f32; 6], x: f32, y: f32) -> (f32, f32) {
    (c[0] + c[1] * x + c[2] * y, c[3] + c[4] * x + c[5] * y)
}

/// The camera's motion measured again on the pictures as drawn, `k` times the console's size: to 1/k of its pixels.
fn finer(a: &Pic, b: &Pic, k: usize, mut c: [f32; 6]) -> [f32; 6] {
    let (w, h) = (a.w / k, a.h / k);
    let green = |p: &Pic, x: i32, y: i32| p.rgb[(y as usize * p.w + x as usize) * 3 + 1];
    // (far by steps of two pixels, then near by one; every other square, as on a chessboard)
    for (reach, step, limit) in [(k as i32 / 2 * 2, 2, 0.75), (2, 1, 0.4)] {
        let mut points = Vec::new();
        for y in (0..h - SQUARE + 1).step_by(SQUARE) {
            for x in (y / SQUARE % 2 * SQUARE..w - SQUARE + 1).step_by(2 * SQUARE) {
                let (cx, cy) = ((x + SQUARE / 2) as f32, (y + SQUARE / 2) as f32);
                let (mx, my) = at(&c, cx, cy);
                let (mx, my) = ((mx * k as f32).round() as i32, (my * k as f32).round() as i32);
                let (x0, y0) = ((x * k + k / 2) as i32, (y * k + k / 2) as i32);
                let side = ((SQUARE - 2) * k) as i32;
                if x0 + mx < reach || y0 + my < reach || x0 + mx + side + reach >= b.w as i32 || y0 + my + side + reach >= b.h as i32 {
                    continue;
                }
                let spots: [(i32, i32); 16] = std::array::from_fn(|i| (x0 + (i % 4 * 2 * k) as i32, y0 + (i / 4 * 2 * k) as i32));
                let own = spots.map(|(x, y)| green(a, x, y));
                let (lo, hi) = own.iter().fold((255u8, 0u8), |(l, m), v| (l.min(*v), m.max(*v)));
                if hi - lo < 24 {
                    continue;
                }
                let (mut best, mut found) = (u32::MAX, (0, 0));
                for dy in (-reach..=reach).step_by(step) {
                    for dx in (-reach..=reach).step_by(step) {
                        let mut d = (dx.abs() + dy.abs()) as u32;
                        for ((x, y), v) in spots.iter().zip(&own) {
                            d += green(b, x + mx + dx, y + my + dy).abs_diff(*v) as u32;
                            if d >= best {
                                break;
                            }
                        }
                        if d < best {
                            (best, found) = (d, (mx + dx, my + dy));
                        }
                    }
                }
                if best <= 16 * 8 {
                    points.push((cx as f64, cy as f64, found.0 as f64 / k as f64, found.1 as f64 / k as f64));
                }
            }
        }
        for limit in [limit, limit / 2.0] {
            points.retain(|p| {
                let (dx, dy) = at(&c, p.0 as f32, p.1 as f32);
                (p.2 as f32 - dx).abs() <= limit && (p.3 as f32 - dy).abs() <= limit
            });
            match fit(&points) {
                Some(n) if points.len() >= 16 => c = n,
                _ => return c,
            }
        }
    }
    c
}

/// The camera's motion as a plane over the picture, from the squares that move about like `main`.
fn plane(found: &[Option<Move>], w: usize, main: Move) -> [f32; 6] {
    let mut c = [main.0 as f32, 0.0, 0.0, main.1 as f32, 0.0, 0.0];
    // (nearly all of it moves the same: no slope, what is a pixel off is something else, a box that comes up and down)
    let (all, same) = (found.iter().flatten().count(), found.iter().flatten().filter(|m| **m == main).count());
    if same * 4 >= all * if main == (0, 0) { 2 } else { 3 } {
        return c;
    }
    let cols = w / SQUARE;
    for round in 0..3 {
        let limit = if round == 0 { 1.5 } else { 1.0 };
        let near: Vec<(f64, f64, f64, f64)> = found
            .iter()
            .enumerate()
            .filter_map(|(i, m)| {
                let m = (*m)?;
                let (x, y) = ((i % cols * SQUARE + SQUARE / 2) as f32, (i / cols * SQUARE + SQUARE / 2) as f32);
                let (dx, dy) = at(&c, x, y);
                let near = (m.0 as f32 - dx).abs() <= limit && (m.1 as f32 - dy).abs() <= limit;
                near.then_some((x as f64, y as f64, m.0 as f64, m.1 as f64))
            })
            .collect();
        if near.len() < 16 {
            return c;
        }
        let Some(n) = fit(&near) else { return c };
        c = n;
    }
    c
}

/// What moved from `a` to `b` (one screen, `k` times the console's size; `sa` and `sb` are the same at its size).
pub(crate) fn moves(a: &Pic, b: &Pic, k: usize, sa: &Pic, sb: &Pic) -> Moves {
    let (w, h) = (sa.w, sa.h);
    let (la, lb) = (light(sa), light(sb));
    let found = search(&la, &lb, w, h);
    let main = commonest(&found, w == 256).unwrap_or((0, 0));
    // (only a DS, 256 pixels wide, draws its scenery in perspective)
    let mut camera = if w == 256 { plane(&found, w, main) } else { [main.0 as f32, 0.0, 0.0, main.1 as f32, 0.0, 0.0] };
    if k > 1 && camera != [0.0; 6] {
        camera = finer(a, b, k, camera);
    }
    // (a motion that is none)
    if [(0, 0), (w, 0), (0, h), (w, h)].iter().map(|(x, y)| at(&camera, *x as f32, *y as f32)).all(|(x, y)| x.abs() < 0.5 && y.abs() < 0.5) {
        camera = [0.0; 6];
    }
    let (ca, cb) = (centres(a, k), centres(b, k));
    let (alone_a, alone_b) = std::thread::scope(|s| {
        let other = s.spawn(|| strays(&cb, a, k, w, &camera, -1.0));
        (strays(&ca, b, k, w, &camera, 1.0), other.join().unwrap_or_default())
    });
    if alone_b.is_empty() {
        return Moves { camera, fronts: vec![], lost: 100, fade: false };
    }
    let lost = alone_a.iter().filter(|v| **v).count() * 100 / (w * h);
    let mut out = Moves { camera, fronts: vec![], lost, fade: false };
    if lost > 12 && faded(&ca, &cb) {
        out.fade = true;
        return out;
    }
    if lost > MOST_LOST {
        return out;
    }
    let player = (camera != [0.0; 6]).then(|| still(a, b, k, &camera)).and_then(|(still, step)| front(a, b, k, &camera, &still, step, 8, false));
    let found = things(&ca, &cb, &alone_a, &alone_b, w, &camera, player.as_ref());
    // (over a scenery that stays, the console's own pixels are enough)
    let (pa, pb, g, wide) = if camera == [0.0; 6] { (sa, sb, 1, 12) } else { (a, b, k, 3) };
    let camera = &camera;
    out.fronts = std::thread::scope(|s| {
        let jobs: Vec<_> = found.iter().map(|(on, step)| s.spawn(move || front(pa, pb, g, camera, on, *step, wide, *camera == [0.0; 6]))).collect();
        jobs.into_iter().filter_map(|j| j.join().ok()?).collect()
    });
    out.fronts.extend(player);
    out
}

/// More of the picture than that (in hundredths) not explained by the scenery's motion: another scene, or a flash.
const MOST_LOST: usize = 45;

/// The middle of each of the console's pixels in a picture `k` times its size.
fn centres(p: &Pic, k: usize) -> Vec<[u8; 3]> {
    let (w, h) = (p.w / k, p.h / k);
    (0..w * h).map(|i| p.rgb[((i / w * k + k / 2) * p.w + i % w * k + k / 2) * 3..][..3].try_into().unwrap()).collect()
}

/// The whole numbers a motion may be: the nearest, or the two around it when it falls between.
fn around_of(v: f32) -> [i32; 2] {
    if (v - v.round()).abs() < 0.1 { [v.round() as i32; 2] } else { [v.floor() as i32, v.ceil() as i32] }
}

/// The console's pixels (`own`) that the scenery's motion (`way` 1: to the other picture, -1: from it) does not find in
/// `other`, `k` times the console's size.
fn strays(own: &[[u8; 3]], other: &Pic, k: usize, w: usize, camera: &[f32; 6], way: f32) -> Vec<bool> {
    own.iter()
        .enumerate()
        .map(|(i, p)| {
            let (x, y) = (i % w, i / w);
            let (mx, my) = at(camera, x as f32, y as f32);
            let (xs, ys) = (around_of(mx * way * k as f32), around_of(my * way * k as f32));
            !xs.iter().flat_map(|dx| ys.iter().map(move |dy| (dx, dy))).any(|(dx, dy)| {
                let (x, y) = ((x * k + k / 2) as i32 + dx, (y * k + k / 2) as i32 + dy);
                x < 0 || y < 0 || x as usize >= other.w || y as usize >= other.h || alike(p, &other.rgb[(y as usize * other.w + x as usize) * 3..][..3])
            })
        })
        .collect()
}

/// The two pictures are the same, one lighter than the other (a fade to black or to white).
fn faded(a: &[[u8; 3]], b: &[[u8; 3]]) -> bool {
    let n = (a.len() * 3) as f64;
    let pairs = || a.iter().flatten().zip(b.iter().flatten()).map(|(p, q)| (*p as f64, *q as f64));
    let (ma, mb) = pairs().fold((0.0, 0.0), |s, p| (s.0 + p.0 / n, s.1 + p.1 / n));
    let (aa, ab) = pairs().fold((0.0, 0.0), |s, p| (s.0 + (p.0 - ma).powi(2) / n, s.1 + (p.0 - ma) * (p.1 - mb) / n));
    // (nearly a single colour: from or to black, white)
    let slope = if aa < 4.0 { 0.0 } else { ab / aa };
    let off = pairs().map(|(p, q)| (mb + slope * (p - ma) - q).abs()).sum::<f64>() / n;
    // (something moves in it as well: halfway, it would be seen twice)
    if pairs().filter(|(p, q)| (mb + slope * (p - ma) - q).abs() > 40.0).count() as f64 > n * 0.004 {
        return false;
    }
    // (it must be the light that changed: a pale scenery that moves is off by little too)
    if off * 2.0 > pairs().map(|(p, q)| (p - q).abs()).sum::<f64>() / n {
        return false;
    }
    let spread = pairs().map(|(_, q)| (q - mb).abs()).sum::<f64>() / n;
    off < 5.0 && (slope > 0.2 || spread < 3.0 || aa < 9.0)
}

/// The things that move by themselves: for each, its pixels in the first picture and its motion. One that no single
/// motion explains is left out.
fn things(a: &[[u8; 3]], b: &[[u8; 3]], alone_a: &[bool], alone_b: &[bool], w: usize, camera: &[f32; 6], player: Option<&Front>) -> Vec<(Vec<bool>, Move)> {
    let h = a.len() / w;
    let free = |i: usize| player.is_none_or(|p| !p.near[i]);
    let either: Vec<bool> = (0..w * h).map(|i| (alone_a[i] || alone_b[i]) && free(i)).collect();
    let close = grown(&either, w, 2, true);
    let mut seen = vec![false; w * h];
    let mut out = Vec::new();
    let to = |i: usize, (dx, dy): Move| {
        let (x, y) = ((i % w) as i32 + dx, (i / w) as i32 + dy);
        (x >= 0 && y >= 0 && x < w as i32 && y < h as i32).then(|| y as usize * w + x as usize)
    };
    let scenery = |i: usize| {
        let (mx, my) = at(camera, (i % w) as f32, (i / w) as f32);
        (mx.round() as i32, my.round() as i32)
    };
    let mut parts: Vec<Vec<usize>> = Vec::new();
    for start in 0..w * h {
        if !close[start] || seen[start] {
            continue;
        }
        // its pixels, in either picture
        let (mut all, mut next) = (Vec::new(), vec![start]);
        seen[start] = true;
        while let Some(i) = next.pop() {
            all.push(i);
            for j in [(0, 1), (0, -1), (1, 0), (-1, 0)].iter().filter_map(|m| to(i, *m)) {
                if close[j] && !seen[j] {
                    seen[j] = true;
                    next.push(j);
                }
            }
        }
        parts.push(all);
    }
    // (on a map, people: not each tuft of grass that sways)
    let (most, least) = if *camera == [0.0; 6] { (12, 12) } else { (4, 40) };
    parts.sort_by_key(|p| std::cmp::Reverse(p.len()));
    for all in parts.iter().take(most) {
        let (in_a, in_b): (Vec<usize>, Vec<usize>) = (all.iter().copied().filter(|i| alone_a[*i]).collect(), all.iter().copied().filter(|i| alone_b[*i]).collect());
        if in_a.len() < least || in_b.len() < least {
            continue;
        }
        // the motions that find the most of it again, the shortest first
        let some: Vec<usize> = in_a.iter().copied().step_by(in_a.len().div_ceil(48)).collect();
        let mut tried: Vec<(usize, i32, Move)> = (-REACH..=REACH)
            .flat_map(|dy| (-REACH..=REACH).map(move |dx| (dx, dy)))
            .map(|m| (some.iter().filter(|i| to(**i, m).is_some_and(|j| alike(&a[**i], &b[j]))).count(), -(m.0.abs() + m.1.abs()), m))
            .collect();
        tried.sort_by(|p, q| q.cmp(p));
        let found = tried.iter().take(6).filter_map(|(_, _, m)| {
            let back = (-m.0, -m.1);
            let (is_a, is_b) = (|i: usize| to(i, *m).is_some_and(|j| alone_b[j] && alike(&a[i], &b[j])), |i: usize| to(i, back).is_some_and(|j| alone_a[j] && alike(&b[i], &a[j])));
            // (found again, or hidden by it in the other picture)
            let lost_a = in_a.iter().filter(|i| !to(**i, *m).is_some_and(|j| alike(&a[**i], &b[j])) && !to(**i, scenery(**i)).is_some_and(is_b)).count();
            let lost_b = in_b.iter().filter(|i| {
                let (sx, sy) = scenery(**i);
                !to(**i, back).is_some_and(|j| alike(&b[**i], &a[j])) && !to(**i, (-sx, -sy)).is_some_and(is_a)
            });
            let lost = lost_a + lost_b.count();
            (lost * 12 <= in_a.len() + in_b.len()).then_some((lost, *m))
        });
        let Some((_, m)) = found.min_by_key(|(lost, m)| (*lost, m.0.abs() + m.1.abs())) else { continue };
        // (those that move the same are one: a box and the letters in it. Not on a map: people)
        let n = out.iter().position(|(_, o): &(Vec<bool>, Move)| *o == m && *camera == [0.0; 6]).unwrap_or_else(|| {
            out.push((vec![false; w * h], m));
            out.len() - 1
        });
        in_a.iter().filter(|i| to(**i, m).is_some_and(|j| alone_b[j] && alike(&a[**i], &b[j]))).for_each(|i| out[n].0[*i] = true);
    }
    out
}

/// The sum of `d` over the (2r+1)² pixels around each.
fn around(d: &[u16], w: usize, h: usize, r: usize, out: &mut [u32]) {
    let mut col = vec![0u32; w];
    for y in 0..r {
        col.iter_mut().zip(&d[y * w..]).for_each(|(c, v)| *c += *v as u32);
    }
    for y in 0..h {
        if y + r < h {
            col.iter_mut().zip(&d[(y + r) * w..]).for_each(|(c, v)| *c += *v as u32);
        }
        if y > r {
            col.iter_mut().zip(&d[(y - r - 1) * w..]).for_each(|(c, v)| *c -= *v as u32);
        }
        let mut s: u32 = col[..r].iter().sum();
        for x in 0..w {
            if x + r < w {
                s += col[x + r];
            }
            if x > r {
                s -= col[x - r - 1];
            }
            out[y * w + x] = s;
        }
    }
}

/// The picture at `t` (0 to 1) between `a` and `b`, two pictures of one screen as they are shown (filtered, `k` times
/// the console's size: what moves does so by steps of 1/k of its pixels). None: they have too little in common.
pub(crate) fn between(a: &ColorImage, b: &ColorImage, k: usize, moves: &Moves, t: f32) -> Option<ColorImage> {
    let [bw, bh] = a.size;
    if moves.fade {
        let n = (t * 256.0) as u32;
        let mix = |p: u8, q: u8| ((p as u32 * (256 - n) + q as u32 * n + 128) >> 8) as u8;
        let pixels = a.pixels.iter().zip(&b.pixels).map(|(p, q)| Color32::from_rgb(mix(p.r(), q.r()), mix(p.g(), q.g()), mix(p.b(), q.b())));
        return Some(ColorImage { size: a.size, pixels: pixels.collect() });
    }
    if moves.lost > MOST_LOST {
        return None;
    }
    let (w, h) = (bw / k, bh / k);
    let c = &moves.camera;
    let mut out = vec![Color32::BLACK; bw * bh];
    let kf = k as f32;
    // rows of the same motion copied at once
    for y in 0..h {
        let mut x = 0;
        while x < w {
            let source = |x: usize| {
                let (mx, my) = at(c, x as f32, y as f32);
                let (ax, ay) = (-(mx * t * kf).round() as i32, -(my * t * kf).round() as i32);
                let (bx, by) = ((mx * (1.0 - t) * kf).round() as i32, (my * (1.0 - t) * kf).round() as i32);
                let fits = |dx: i32, dy: i32| {
                    let (x0, y0) = ((x * k) as i32 + dx, (y * k) as i32 + dy);
                    x0 >= 0 && y0 >= 0 && x0 as usize + k <= bw && y0 as usize + k <= bh
                };
                // the nearest picture in time, the other when the pixel is not in it
                match (t <= 0.5, fits(ax, ay), fits(bx, by)) {
                    (true, true, _) | (false, true, false) => (true, ax, ay),
                    (_, _, true) => (false, bx, by),
                    _ => (t <= 0.5, 0, 0),
                }
            };
            let s = source(x);
            let from = x;
            x += 1;
            while x < w && source(x) == s {
                x += 1;
            }
            let pic = if s.0 { a } else { b };
            for r in 0..k {
                let row = ((y * k + r) as i32 + s.2) as usize;
                let i = row * bw + ((from * k) as i32 + s.1) as usize;
                let o = (y * k + r) * bw + from * k;
                let len = (x - from) * k;
                out[o..o + len].copy_from_slice(&pic.pixels[i..i + len]);
            }
        }
    }
    // what they uncover first, so that none of them covers another with it
    if !moves.fronts.is_empty() {
        uncover(&moves.fronts, a, b, k, c, t, &mut out);
        moves.fronts.iter().for_each(|front| put_front(front, a, b, k, t, &mut out));
    }
    Some(ColorImage { size: [bw, bh], pixels: out })
}

/// What stays in its place while the scenery moves (the player, a text box), or moves by one of `STEPS`: drawn exactly
/// the same in both pictures, where the scenery's motion does not fit (a path, the rails of a fence look the same a
/// little further). With the step that most of it makes.
fn still(a: &Pic, b: &Pic, g: usize, camera: &[f32; 6]) -> (Vec<bool>, Move) {
    let (w, h) = (a.w / g, a.h / g);
    let of = |p: &Pic, x: usize, y: usize| -> [u8; 3] { p.rgb[((y * g + g / 2) * p.w + x * g + g / 2) * 3..][..3].try_into().unwrap() };
    let own: Vec<[u8; 3]> = (0..w * h).map(|i| of(a, i % w, i / w)).collect();
    let next: Vec<[u8; 3]> = (0..w * h).map(|i| of(b, i % w, i / w)).collect();
    // what the scenery's motion does not explain
    let other: Vec<u16> = own
        .iter()
        .enumerate()
        .map(|(i, p)| {
            let (x, y) = (i % w, i / w);
            let (mx, my) = at(camera, x as f32, y as f32);
            let (x, y) = ((x * g + g / 2) as i32 + (mx * g as f32).round() as i32, (y * g + g / 2) as i32 + (my * g as f32).round() as i32);
            if x < 0 || y < 0 || x as usize >= b.w || y as usize >= b.h {
                return 0;
            }
            let q = &b.rgb[(y as usize * b.w + x as usize) * 3..][..3];
            (0..3).any(|c| p[c].abs_diff(q[c]) > 24) as u16
        })
        .collect();
    let mut much = vec![0u32; w * h];
    around(&other, w, h, 2, &mut much);
    let (cx, cy) = at(camera, w as f32 / 2.0, h as f32 / 2.0);
    let one = |(dx, dy): Move| {
        let (mut same, mut all) = (vec![0u16; w * h], vec![0u32; w * h]);
        for y in 1..h - 1 {
            let to = ((y as i32 + dy) * w as i32 + dx) as usize;
            for x in 1..w - 1 {
                same[y * w + x] = (own[y * w + x] == next[to + x]) as u16;
            }
        }
        around(&same, w, h, 2, &mut all);
        let sure: Vec<bool> = all.iter().zip(&much).map(|(n, d)| *n == 25 && *d >= 5).collect();
        (sure.iter().filter(|v| **v).count(), same, sure)
    };
    // (not the scenery's own motion, or nearly)
    let steps = STEPS.iter().filter(|(dx, dy)| (cx - *dx as f32).abs().max((cy - *dy as f32).abs()) > 1.5 || (*dx, *dy) == (0, 0));
    let tried: Vec<_> = std::thread::scope(|s| {
        let jobs: Vec<_> = steps.map(|m| (*m, s.spawn(|| one(*m)))).collect();
        jobs.into_iter().filter_map(|(m, j)| Some((m, j.join().ok()?))).collect()
    });
    let mut best: Option<(usize, Move, Vec<u16>, Vec<bool>)> = None;
    for (step, (n, same, sure)) in tried {
        // (staying in place is the rule: another step must be clearly better)
        let n = if step == (0, 0) { n * 5 / 4 } else { n };
        if n > best.as_ref().map_or(0, |(n, ..)| *n) {
            best = Some((n, step, same, sure));
        }
    }
    let Some((_, step, same, sure)) = best else { return (vec![false; w * h], (0, 0)) };
    let out = same.iter().zip(grown(&sure, w, 3, true)).map(|(s, near)| *s == 1 && near).collect();
    (out, step)
}

/// The same colour, or nearly.
fn alike(p: &[u8], q: &[u8]) -> bool {
    p.iter().zip(q).all(|(p, q)| p.abs_diff(*q) <= 24)
}

/// `on`, a picture `w` wide, with what is up to `r` pixels from it (`more`), or without what is up to `r` from its edge.
fn grown(on: &[bool], w: usize, r: usize, more: bool) -> Vec<bool> {
    let h = on.len() / w;
    let mut n = vec![0u32; w * h];
    around(&on.iter().map(|v| (*v == more) as u16).collect::<Vec<_>>(), w, h, r, &mut n);
    n.iter().map(|n| (*n > 0) == more).collect()
}

/// What can be reached from `from` through `through`, a picture `w` wide.
fn reached(from: &[bool], through: &[bool], w: usize) -> Vec<bool> {
    let mut out = from.to_vec();
    let mut next: Vec<usize> = (0..out.len()).filter(|i| out[*i]).collect();
    while let Some(i) = next.pop() {
        let x = i % w;
        for (ok, j) in [(x > 0, i.wrapping_sub(1)), (x + 1 < w, i + 1), (i >= w, i.wrapping_sub(w)), (i + w < out.len(), i + w)] {
            if ok && through[j] && !out[j] {
                out[j] = true;
                next.push(j);
            }
        }
    }
    out
}

/// `on` without its holes: what cannot be reached from the edge of the picture. A side that is the `screen`'s own (left,
/// right, top, bottom) is no way in: a box may be cut by it.
fn filled(on: &[bool], w: usize, screen: [bool; 4]) -> Vec<bool> {
    let free: Vec<bool> = on.iter().map(|v| !v).collect();
    let edge: Vec<bool> = free.iter().enumerate().map(|(i, v)| *v && (!screen[0] && i % w == 0 || !screen[1] && i % w == w - 1 || !screen[2] && i < w || !screen[3] && i + w >= on.len())).collect();
    reached(&edge, &free, w).iter().map(|v| !v).collect()
}

/// The player cut out of both pictures, from what stays in its place (`still`, moving by `step`). None: there is no such
/// thing, or it is most of the screen (a text box, a menu). It reaches up to `wide` pixels further than `still`.
fn front(a: &Pic, b: &Pic, g: usize, camera: &[f32; 6], still: &[bool], step: Move, wide: usize, solid: bool) -> Option<Front> {
    let (w, h) = (a.w / g, a.h / g);
    let count = still.iter().filter(|s| **s).count();
    if count == 0 || count * 4 > w * h {
        return None;
    }
    // (where it is in either picture)
    let mut places = still.to_vec();
    for i in (0..w * h).filter(|i| still[*i]) {
        let (x, y) = ((i % w) as i32 + step.0, (i / w) as i32 + step.1);
        if x >= 0 && y >= 0 && x < w as i32 && y < h as i32 {
            places[y as usize * w + x as usize] = true;
        }
    }
    let (body, near) = (grown(&places, w, wide, true), grown(&places, w, wide + 6, true));
    let (xs, ys) = ((0..w * h).filter(|i| near[*i]).map(|i| i % w), (0..w * h).filter(|i| near[*i]).map(|i| i / w));
    let (x0, x1, y0, y1) = (xs.clone().min()?, xs.max()? + 1, ys.clone().min()?, ys.max()? + 1);
    if (x1 - x0) * (y1 - y0) * g * g > 300_000 {
        return None;
    }
    let spot = [x0 * g, y0 * g, (x1 - x0) * g, (y1 - y0) * g];
    let [ox, oy, sw, sh] = spot;
    let screen = [x0 == 0, x1 == w, y0 == 0, y1 == h];
    let place = |i: usize| (ox + i % sw, oy + i / sw);
    let far = |x: usize, y: usize, way: f32| {
        let (mx, my) = at(camera, (x / g) as f32, (y / g) as f32);
        (mx * way * g as f32, my * way * g as f32)
    };
    let within = |x: i32, y: i32| (x >= ox as i32 && y >= oy as i32 && x < (ox + sw) as i32 && y < (oy + sh) as i32).then(|| (y as usize - oy) * sw + x as usize - ox);
    // the pixels of `p` that the scenery's motion (`way` 1: to the other picture, -1: from it) does not find in `q`: the
    // player, and the scenery that it hides in the other
    let alone = |p: &Pic, q: &Pic, way: f32| -> Vec<bool> {
        let out: Vec<bool> = (0..sw * sh)
            .map(|i| {
                let (x, y) = place(i);
                if !body[y / g * w + x / g] {
                    return false;
                }
                let (mx, my) = far(x, y, way);
                let (fx, fy) = (x as f32 + mx, y as f32 + my);
                let own = &p.rgb[(y * p.w + x) * 3..][..3];
                // (between two pixels: any of those around)
                ![(fx.floor(), fy.floor()), (fx.ceil(), fy.floor()), (fx.floor(), fy.ceil()), (fx.ceil(), fy.ceil())].iter().any(|(x, y)| {
                    let (x, y) = (*x as i32, *y as i32);
                    x < 0 || y < 0 || x as usize >= q.w || y as usize >= q.h || alike(own, &q.rgb[(y as usize * q.w + x as usize) * 3..][..3])
                })
            })
            .collect();
        // (without the lines one or two pixels wide where a 3D scenery is not drawn quite the same)
        if g > 2 { grown(&grown(&out, sw, 1, false), sw, 1, true) } else { out }
    };
    let (alone_a, alone_b) = (alone(a, b, 1.0), alone(b, a, -1.0));
    let (sx, sy) = (step.0 * g as i32, step.1 * g as i32);
    // surely the player: found by the scenery's motion from neither side. Its place in the first picture
    let sure: Vec<bool> = (0..sw * sh).map(|i| place(i)).map(|(x, y)| still[y / g * w + x / g]).collect();
    let both: Vec<bool> = (0..sw * sh)
        .map(|i| {
            let (x, y) = place(i);
            alone_a[i] && within(x as i32 + sx, y as i32 + sy).is_some_and(|j| alone_b[j])
        })
        .collect();
    let mut core = filled(&reached(&sure, &both, sw), sw, screen);
    // (a box that slides: its top and its bottom, its blank parts seem to stay. What moves as well between two of its
    // pixels is it too)
    let moved = |i: usize| {
        let (x, y) = place(i);
        within(x as i32 + sx, y as i32 + sy).filter(|j| {
            let (u, v) = place(*j);
            alike(&a.rgb[(y * a.w + x) * 3..][..3], &b.rgb[(v * b.w + u) * 3..][..3])
        })
    };
    if solid {
        let moves = |i: usize| {
            let (x, y) = place(i);
            moved(i).is_some() || !(0..a.w as i32).contains(&(x as i32 + sx)) || !(0..a.h as i32).contains(&(y as i32 + sy))
        };
        let span = |line: &[usize], first: bool, last: bool| {
            let Some((mut from, mut to)) = line.iter().position(|i| core[*i]).zip(line.iter().rposition(|i| core[*i])) else { return vec![] };
            // (cut by the side of the screen)
            if first && line[..from].iter().all(|i| moves(*i)) {
                from = 0;
            }
            if last && line[to..].iter().all(|i| moves(*i)) {
                to = line.len() - 1;
            }
            line[from..=to].iter().copied().filter(|i| moves(*i)).collect::<Vec<_>>()
        };
        let mut more: Vec<usize> = (0..sh).flat_map(|y| span(&(0..sw).map(|x| y * sw + x).collect::<Vec<_>>(), screen[0], screen[1])).collect();
        more.extend((0..sw).flat_map(|x| span(&(0..sh).map(|y| y * sw + x).collect::<Vec<_>>(), screen[2], screen[3])));
        more.into_iter().for_each(|i| core[i] = true);
        core = filled(&core, sw, screen);
    }
    let shifted: Vec<bool> = (0..sw * sh).map(|i| place(i)).map(|(x, y)| within(x as i32 - sx, y as i32 - sy).is_some_and(|j| core[j])).collect();
    // and what holds to it, alone in its picture, without being the scenery it hides in the other: an arm, a leg that moved
    let whole = |own: &[bool], other: &[bool], alone: &[bool], way: f32| {
        let own_too: Vec<bool> = (0..sw * sh)
            .map(|i| {
                let (x, y) = place(i);
                let (mx, my) = far(x, y, way);
                alone[i] && !within(x as i32 + mx.round() as i32, y as i32 + my.round() as i32).is_some_and(|j| other[j])
            })
            .collect();
        // (and its hollows: what it would hide of the scenery and what it is look the same there)
        filled(&grown(&grown(&reached(own, &own_too, sw), sw, 2 * g, true), sw, 2 * g, false), sw, screen)
    };
    let (mut in_a, mut in_b) = (whole(&core, &shifted, &alone_a, 1.0), whole(&shifted, &core, &alone_b, -1.0));
    // (what one picture tells of it, the other may not: the corner of a box, over its own side)
    if solid {
        for (i, j) in (0..sw * sh).filter_map(|i| Some((i, moved(i)?))) {
            let on = in_a[i] || in_b[j];
            (in_a[i], in_b[j]) = (on, on);
        }
    }
    Some(Front { step, g, near, spot, a: in_a, b: in_b })
}

/// How far a layer is from its place in the nearest picture at `t`, and whether that picture is the first.
fn shift(front: &Front, k: usize, t: f32) -> (bool, i32, i32) {
    let far = |v: i32, t: f32| (v as f32 * t * k as f32).round() as i32;
    if t <= 0.5 { (true, -far(front.step.0, t), -far(front.step.1, t)) } else { (false, far(front.step.0, 1.0 - t), far(front.step.1, 1.0 - t)) }
}

/// The scenery that the layers uncover, around them, put in `out`: from the picture where none of them hides it.
fn uncover(fronts: &[Front], a: &ColorImage, b: &ColorImage, k: usize, camera: &[f32; 6], t: f32, out: &mut [Color32]) {
    let [bw, bh] = a.size;
    let (w, h, g) = (bw / k, bh / k, fronts[0].g);
    // all of them together, `g` times the console's size
    let (mut in_a, mut in_b, mut near) = (vec![false; w * g * h * g], vec![false; w * g * h * g], vec![false; w * h]);
    for f in fronts {
        let [ox, oy, sw, sh] = f.spot;
        for y in 0..sh {
            let (from, to) = (y * sw, (oy + y) * w * g + ox);
            in_a[to..to + sw].iter_mut().zip(&f.a[from..from + sw]).for_each(|(o, v)| *o |= v);
            in_b[to..to + sw].iter_mut().zip(&f.b[from..from + sw]).for_each(|(o, v)| *o |= v);
        }
        near.iter_mut().zip(&f.near).for_each(|(o, v)| *o |= v);
    }
    // (to be sure, no pixel of them around either: a shape known by whole pixels of the console may be off by half of one)
    let margin = if g == k && k > 1 { 1 } else { k as i32 / 2 };
    let inside = |x: i32, y: i32| x >= 0 && y >= 0 && (x as usize) < bw && (y as usize) < bh;
    let free = |on: &[bool], x: i32, y: i32| inside(x, y) && ![(0, 0), (margin, 0), (-margin, 0), (0, margin), (0, -margin)].iter().any(|(u, v)| inside(x + u, y + v) && on[(y + v) as usize * g / k * w * g + (x + u) as usize * g / k]);
    let whole = |v: f32| (v * k as f32).round() as i32;
    for i in (0..w * h).filter(|i| near[*i]) {
        let (cx, cy) = (i % w, i / w);
        let (mx, my) = at(camera, cx as f32, cy as f32);
        let (ax, ay, bx, by) = (-whole(mx * t), -whole(my * t), whole(mx * (1.0 - t)), whole(my * (1.0 - t)));
        let own = fronts.iter().rev().find(|f| f.near[i]).map(|f| shift(f, k, t));
        for y in (cy * k) as i32..((cy + 1) * k) as i32 {
            for x in (cx * k) as i32..((cx + 1) * k) as i32 {
                // (the nearest picture first)
                let (first, other) = ((a, &in_a, x + ax, y + ay), (b, &in_b, x + bx, y + by));
                let (first, other) = if t <= 0.5 { (first, other) } else { (other, first) };
                let from = [first, other].into_iter().find(|(_, on, x, y)| free(on, *x, *y)).map(|(p, _, x, y)| (p, x, y));
                // (hidden in both, between its arms, say: what is there in its picture)
                let from = from.or_else(|| own.map(|(first, dx, dy)| (if first { a } else { b }, x + dx, y + dy)).filter(|(_, x, y)| inside(*x, *y)));
                if let Some((p, x0, y0)) = from {
                    out[y as usize * bw + x as usize] = p.pixels[y0 as usize * bw + x0 as usize];
                }
            }
        }
    }
}

/// A layer put over `out`, the picture at `t` between `a` and `b`.
fn put_front(front: &Front, a: &ColorImage, b: &ColorImage, k: usize, t: f32, out: &mut [Color32]) {
    let [bw, bh] = a.size;
    let g = front.g;
    let [ox, oy, sw, sh] = front.spot;
    let (first, dx, dy) = shift(front, k, t);
    let (pic, on) = if first { (a, &front.a) } else { (b, &front.b) };
    for y in oy * k / g..(oy + sh) * k / g {
        let to = y as i32 - dy;
        if to < 0 || to >= bh as i32 {
            continue;
        }
        let row = &on[(y * g / k - oy) * sw..][..sw];
        for x in ox * k / g..(ox + sw) * k / g {
            let x0 = x as i32 - dx;
            if row[x * g / k - ox] && x0 >= 0 && x0 < bw as i32 {
                out[to as usize * bw + x0 as usize] = pic.pixels[y * bw + x];
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::super::filters::enlarged;
    use super::*;

    /// A scenery without repetition, seen through a window moved by (x, y).
    fn scene(x: i32, y: i32, w: usize, h: usize, k: usize) -> Pic {
        let hash = |a: i32, b: i32| (a.wrapping_mul(7919) ^ b.wrapping_mul(104729)).wrapping_mul(2654435761u32 as i32) as u32 >> 13;
        let rgb = (0..w * k * h * k)
            .flat_map(|i| {
                let (px, py) = ((i % (w * k) / k) as i32 + x, (i / (w * k) / k) as i32 + y);
                let v = hash(px.div_euclid(3), py.div_euclid(3));
                [(v & 0xf8) as u8, (v >> 4 & 0xf8) as u8, (v >> 8 & 0xf8) as u8]
            })
            .collect();
        Pic { rgb, w: w * k, h: h * k }
    }

    fn put(p: &mut Pic, x: usize, y: usize, side: usize, k: usize, c: [u8; 3]) {
        for j in y * k..(y + side) * k {
            for i in x * k..(x + side) * k {
                let v = if (i / k + j / k) % 4 == 0 { [255 - c[0], c[1], c[2]] } else { c };
                p.rgb[(j * p.w + i) * 3..][..3].copy_from_slice(&v);
            }
        }
    }

    #[test]
    fn a_scrolling_scenery_is_found_exactly_and_the_player_stays_put() {
        for k in [1, 4] {
            let (w, h) = (160, 144);
            let pic = |step: i32, k: usize| {
                let mut p = scene(step, 0, w, h, k);
                put(&mut p, 72, 64, 16, k, [240, 40, 40]);
                p
            };
            let (sa, sb) = (pic(0, 1), pic(4, 1));
            let m = moves(&pic(0, k), &pic(4, k), k, &sa, &sb);
            assert_eq!((m.camera[0].round(), m.camera[3].round()), (-4.0, 0.0));
            for (t, step) in [(0.25, 1), (0.5, 2), (0.75, 3)] {
                let made = between(&pic(0, k).image(), &pic(4, k).image(), k, &m, t).unwrap();
                let real = pic(step, k).image();
                let wrong = made.pixels.iter().zip(&real.pixels).filter(|(p, q)| p != q).count();
                // (but for a few pixels around the player)
                assert!(wrong * 100 < w * h * k * k, "x{k} t {t}: {wrong} wrong");
            }
        }
    }

    /// Tall grass: tufts all alike, 13 pixels apart one way and 12 the other, seen moving by less than a pixel at a time.
    #[test]
    fn tall_grass_keeps_its_rows_and_the_player_stays_put() {
        let (w, h) = (256, 192);
        for k in [1, 4] {
            let pic = |step: f32, k: usize| {
                let rgb = (0..w * k * h * k)
                    .flat_map(|i| {
                        // (the middle of each pixel; the scenery grows towards the bottom, as under a DS's camera)
                        let (x, y) = (((i % (w * k)) as f32 + 0.5) / k as f32, ((i / (w * k)) as f32 + 0.5) / k as f32);
                        let y = y - step * (1.0 + 0.002 * y);
                        let (u, v) = ((x / 2.0).floor().rem_euclid(6.5) as i32, (y / 2.0).floor().rem_euclid(6.0) as i32);
                        let far = (x / 40.0).floor() as i32 + (y / 48.0).floor() as i32;
                        if (0..160).contains(&(x as i32)) && far % 5 == 4 { [90, 120 + (u * 9) as u8, 200] } else { [(u * 13) as u8, (110 + (u * 37 + v * 61) % 130) as u8, (v * 17) as u8] }
                    })
                    .collect();
                let mut p = Pic { rgb, w: w * k, h: h * k };
                put(&mut p, 72, 64, 16, k, [240, 40, 40]);
                p
            };
            for from in [0.0, 1.6, 3.1] {
                let (a, b) = (pic(from, k), pic(from + 1.6, k));
                let small = |p: &Pic| if k > 1 { p.reduced(k) } else { p.clone() };
                let (sa, sb) = (small(&a), small(&b));
                let m = moves(&a, &b, k, &sa, &sb);
                for t in [0.25, 0.5, 0.75] {
                    let made = between(&a.image(), &b.image(), k, &m, t).unwrap();
                    let real = pic(from + 1.6 * t, k).image();
                    let px = |p: &ColorImage, x: usize, y: usize| p.pixels[((y * k + k / 2) * w * k) + x * k + k / 2];
                    // (rows are lost and doubled as it moves: each pixel looked for one around)
                    let wrong = (0..w * h).filter(|i| {
                        let (x, y) = (i % w, i / w);
                        x > 1 && y > 3 && x < w - 2 && y < h - 4 && !(y - 1..=y + 1).any(|v| px(&real, x, v) == px(&made, x, y))
                    });
                    let wrong = wrong.count();
                    assert!(wrong * 200 < w * h, "x{k} from {from} t {t}: {wrong} wrong");
                    let player = (64..80).flat_map(|y| (72..88).map(move |x| (x, y))).filter(|(x, y)| px(&made, *x, *y) != px(&real, *x, *y)).count();
                    assert!(player <= 8, "x{k} from {from} t {t}: {player} of the player");
                }
            }
        }
    }

    #[test]
    fn a_box_that_moves_does_so_whole_and_a_fade_is_halfway() {
        // (a striped background, a box with writing in it: the same letters fit in many places)
        let pic = |y: usize, light: u32| {
            let (w, h) = (240, 160);
            let mut rgb: Vec<u8> = (0..w * h).flat_map(|i| if i / w % 4 < 2 { [200, 220, 240] } else { [170, 200, 230] }).collect();
            for j in 0..30 {
                for i in 0..90 {
                    let edge = !(2..28).contains(&j) || !(2..88).contains(&i);
                    let ink = (8..20).contains(&j) && (6..80).contains(&i) && (i / 2 * 7 + j / 2 * 5 + i / 12) % 3 == 0;
                    let c = if edge { [40, 60, 50] } else if ink { [60, 60, 60] } else { [250, 248, 220] };
                    rgb[((y + j) * w + 100 + i) * 3..][..3].copy_from_slice(&c);
                }
            }
            rgb.iter_mut().for_each(|v| *v = (*v as u32 * light / 100) as u8);
            Pic { rgb, w, h }
        };
        let (a, b) = (pic(60, 100), pic(64, 100));
        let made = between(&a.image(), &b.image(), 1, &moves(&a, &b, 1, &a, &b), 0.5).unwrap();
        let real = pic(62, 100).image();
        let off: Vec<_> = (0..made.pixels.len()).filter(|i| made.pixels[*i] != real.pixels[*i]).map(|i| (i % 240, i / 240)).collect();
        assert!(off.is_empty(), "{} {:?}", off.len(), &off[..off.len().min(12)]);
        let (a, b) = (pic(60, 100), pic(60, 60));
        let made = between(&a.image(), &b.image(), 1, &moves(&a, &b, 1, &a, &b), 0.5).unwrap();
        let real = pic(60, 80).image();
        assert!(made.pixels.iter().zip(&real.pixels).all(|(p, q)| p.r().abs_diff(q.r()) <= 2 && p.b().abs_diff(q.b()) <= 2));
    }

    #[test]
    fn a_change_of_scene_makes_nothing() {
        let (a, b) = (scene(0, 0, 160, 144, 1), scene(5000, 900, 160, 144, 1));
        assert!(between(&a.image(), &b.image(), 1, &moves(&a, &b, 1, &a, &b), 0.5).is_none());
    }

    #[test]
    fn nothing_moving_changes_nothing() {
        let a = scene(0, 0, 160, 144, 1);
        assert!(between(&a.image(), &a.image(), 1, &moves(&a, &a, 1, &a, &a), 0.5).unwrap() == a.image());
    }

    /// `FLOW=dir cargo test --release -- --ignored --nocapture real_images`: images of real games (NAME.raw: w, h, k,
    /// n as u32, then n pictures k times the console's size), one out of two removed and made again.
    #[test]
    #[ignore]
    fn real_images() {
        let dir = std::path::PathBuf::from(std::env::var("FLOW").unwrap());
        for f in std::fs::read_dir(&dir).unwrap().flatten().map(|e| e.path()).filter(|p| p.extension().is_some_and(|e| e == "raw")) {
            let raw = std::fs::read(&f).unwrap();
            let v = |i: usize| u32::from_le_bytes(raw[i * 4..i * 4 + 4].try_into().unwrap()) as usize;
            let (w, h, k, n) = (v(0), v(1), v(2), v(3));
            let size = w * h * k * k * 3;
            let pics: Vec<Pic> = (0..n).map(|i| Pic { rgb: raw[16 + i * size..][..size].to_vec(), w: w * k, h: h * k }).collect();
            let small: Vec<Pic> = pics.iter().map(|p| if k > 1 { p.reduced(k) } else { p.clone() }).collect();
            let (mut same, mut wrong, mut all, mut none) = (0usize, 0usize, 0usize, 0);
            let (mut held, mut ts, mut tb) = (0usize, vec![], vec![]);
            let mut shots = Vec::new();
            for i in (0..n - 2).step_by(2) {
                let t0 = std::time::Instant::now();
                let m = moves(&pics[i], &pics[i + 2], k, &small[i], &small[i + 2]);
                ts.push(t0.elapsed().as_secs_f64() * 1e3);
                let (ia, ib) = (pics[i].image(), pics[i + 2].image());
                let t0 = std::time::Instant::now();
                let made = between(&ia, &ib, k, &m, 0.5);
                tb.push(t0.elapsed().as_secs_f64() * 1e3);
                none += made.is_none() as usize;
                let made = made.map_or_else(|| pics[i].clone(), |m| Pic { rgb: m.pixels.iter().flat_map(|c| [c.r(), c.g(), c.b()]).collect(), w: w * k, h: h * k });
                let px = |p: &Pic, j: usize| [p.rgb[j * 3], p.rgb[j * 3 + 1], p.rgb[j * 3 + 2]];
                let off = |p: [u8; 3], q: [u8; 3]| (0..3).map(|c| p[c].abs_diff(q[c])).max().unwrap();
                let bad0 = wrong;
                for j in 0..size / 3 {
                    let (a, t, b, o) = (px(&pics[i], j), px(&pics[i + 1], j), px(&pics[i + 2], j), px(&made, j));
                    if a != t || a != b {
                        all += 1;
                        same += (o == t) as usize;
                        wrong += (off(o, t) > 24) as usize;
                        held += (off(a, t) > 24) as usize;
                    }
                }
                shots.push((wrong - bad0, i, made));
            }
            let mid = |v: &mut Vec<f64>| { v.sort_by(f64::total_cmp); (v[v.len() / 2], v[v.len() * 95 / 100]) };
            let pc = |v: usize| 100.0 * v as f64 / all.max(1) as f64;
            let ((s, s9), (b, b9)) = (mid(&mut ts), mid(&mut tb));
            println!("{:10} x{k}: exact {:5.1}%  wrong {:5.1}% (held: {:5.1}%)  not made {none}/{}  search {s:.1} ms ({s9:.1})  picture {b:.1} ms ({b9:.1})",
                f.file_stem().unwrap().to_string_lossy(), pc(same), pc(wrong), pc(held), tb.len());
            // as it is really used, between two pictures that follow each other: a, made, b, six times
            let mut out = Vec::new();
            for i in (0..n - 1).step_by((n / 6).max(1)).take(6) {
                let m = moves(&pics[i], &pics[i + 1], k, &small[i], &small[i + 1]);
                let (a, b) = (enlarged(&pics[i].image(), 4 / k.min(4)), enlarged(&pics[i + 1].image(), 4 / k.min(4)));
                let made = between(&a, &b, k.max(4), &m, 0.5);
                println!("   {i}: camera {:.2?} others {:?} made {}", m.camera, m.fronts.len(), made.is_some());
                [&a, made.as_ref().unwrap_or(&a), &b].iter().for_each(|p| out.extend(p.pixels.iter().flat_map(|c| [c.r(), c.g(), c.b()])));
            }
            std::fs::write(f.with_extension("next"), out).unwrap();
            shots.sort_by_key(|s| s.0);
            let (_, i, made) = &shots[shots.len() * 3 / 4];
            let out: Vec<u8> = pics[i + 1].rgb.iter().chain(&made.rgb).copied().collect();
            std::fs::write(f.with_extension("out"), out).unwrap();
        }
    }
}
