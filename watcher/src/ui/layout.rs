//! Where the window's boxes go: a tree of rows and columns with the share each part takes. The two ready-made
//! layouts (normal, grand) are such trees too, made for the window's size; the owner's own one is kept in the
//! settings (`layout`), and is one of them until something is moved or resized with the mouse.

use super::*;

/// A box of the window.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum Pane {
    Feed,
    /// the game screen (a DS: both screens, or the top one when they are apart)
    Screen,
    /// a DS's touch screen, when the two screens are apart
    Screen2,
    Usage,
    Map,
    Party,
}

pub(crate) const PANES: [Pane; 6] = [Pane::Feed, Pane::Screen, Pane::Screen2, Pane::Usage, Pane::Map, Pane::Party];

impl Pane {
    /// Its name in the settings.
    pub fn name(self) -> &'static str {
        match self {
            Pane::Feed => "feed",
            Pane::Screen => "screen",
            Pane::Screen2 => "screen2",
            Pane::Usage => "agent",
            Pane::Map => "map",
            Pane::Party => "party",
        }
    }

    pub fn of(name: &str) -> Option<Pane> {
        PANES.into_iter().find(|p| p.name() == name)
    }

    /// Its title for the owner.
    pub fn label(self) -> &'static str {
        match self {
            Pane::Feed => tr("Flux en direct", "Live feed"),
            Pane::Screen => tr("Écran du jeu", "Game screen"),
            Pane::Screen2 => tr("Écran tactile", "Touch screen"),
            Pane::Usage => tr("Agent / consommation", "Agent / usage"),
            Pane::Map => tr("Carte", "Map"),
            Pane::Party => tr("Partie", "Game"),
        }
    }

    /// The smallest size a divider leaves it (points).
    fn min(self) -> egui::Vec2 {
        match self {
            Pane::Feed => vec2(260.0, 120.0),
            Pane::Screen | Pane::Screen2 => vec2(170.0, 140.0),
            Pane::Usage => vec2(200.0, 90.0),
            Pane::Map => vec2(180.0, 120.0),
            Pane::Party => vec2(330.0, 160.0),
        }
    }
}

/// Where a box is dropped over another one (or, `Middle`: the two change places).
#[derive(Clone, Copy, PartialEq, Debug)]
pub(crate) enum Side {
    Left,
    Right,
    Top,
    Bottom,
    Middle,
}

impl Side {
    fn row(self) -> bool {
        matches!(self, Side::Left | Side::Right)
    }
    fn first(self) -> bool {
        matches!(self, Side::Left | Side::Top)
    }

    /// The part of `r` a box dropped on this side takes.
    pub fn half(self, r: Rect, share: f32) -> Rect {
        match self {
            Side::Left => Rect::from_min_size(r.min, vec2(r.width() * share, r.height())),
            Side::Right => Rect::from_min_max(pos2(r.right() - r.width() * share, r.top()), r.max),
            Side::Top => Rect::from_min_size(r.min, vec2(r.width(), r.height() * share)),
            Side::Bottom => Rect::from_min_max(pos2(r.left(), r.bottom() - r.height() * share), r.max),
            Side::Middle => r,
        }
    }

    /// The side of `r` the point `p` is on: its outer thirds, else the middle.
    pub fn at(r: Rect, p: egui::Pos2) -> Side {
        let (x, y) = ((p.x - r.left()) / r.width().max(1.0), (p.y - r.top()) / r.height().max(1.0));
        let near = [(x, Side::Left), (1.0 - x, Side::Right), (y, Side::Top), (1.0 - y, Side::Bottom)];
        let (d, side) = near.into_iter().min_by(|a, b| a.0.total_cmp(&b.0)).unwrap();
        if d < 0.3 { side } else { Side::Middle }
    }
}

/// The room between two boxes side by side, and one above the other (each box has a margin of its own).
const GAP: [f32; 2] = [2.0, 4.0];
/// How much of the window a box dropped on the window's own edge takes.
pub(crate) const EDGE_SHARE: f32 = 0.25;

#[derive(Clone, PartialEq, Debug)]
pub(crate) enum Node {
    Leaf(Pane),
    /// parts side by side (`row`) or one above the other, each with its share (any unit: only their ratio counts)
    Split { row: bool, kids: Vec<(f32, Node)> },
}

/// The room between two parts, dragged to resize them.
pub(crate) struct Bar {
    /// the split (the way to it from the top), its two parts on each side
    pub path: Vec<usize>,
    pub i: usize,
    pub j: usize,
    pub row: bool,
    pub rect: Rect,
}

type Seen<'a> = &'a dyn Fn(Pane) -> bool;

impl Node {
    pub fn split(row: bool, mut kids: Vec<(f32, Node)>) -> Option<Node> {
        match kids.len() {
            0 => None,
            1 => Some(kids.remove(0).1),
            _ => Some(Node::Split { row, kids }),
        }
    }

    pub fn json(&self) -> Value {
        match self {
            Node::Leaf(p) => json!(p.name()),
            Node::Split { row, kids } => {
                let sum: f32 = kids.iter().map(|k| k.0).sum();
                let list: Vec<Value> = kids.iter().map(|(s, n)| json!([(s / sum * 10000.0).round() / 10000.0, n.json()])).collect();
                if *row { json!({"row": list}) } else { json!({"col": list}) }
            }
        }
    }

    /// The tree a setting describes; None when it is not one (or names a box twice).
    pub fn of_json(v: &Value) -> Option<Node> {
        fn read(v: &Value, depth: usize) -> Option<Node> {
            if let Some(name) = v.as_str() {
                return Pane::of(name).map(Node::Leaf);
            }
            let (row, list) = match (v["row"].as_array(), v["col"].as_array()) {
                (Some(l), _) => (true, l),
                (_, Some(l)) => (false, l),
                _ => return None,
            };
            if depth > 12 {
                return None;
            }
            let kids: Option<Vec<(f32, Node)>> = list.iter().map(|k| Some(((k[0].as_f64()? as f32).max(0.01), read(&k[1], depth + 1)?))).collect();
            Node::split(row, kids?)
        }
        let n = read(v, 0)?;
        let all = n.panes();
        let once = PANES.iter().all(|p| all.iter().filter(|q| *q == p).count() <= 1);
        once.then_some(n)
    }

    pub fn panes(&self) -> Vec<Pane> {
        match self {
            Node::Leaf(p) => vec![*p],
            Node::Split { kids, .. } => kids.iter().flat_map(|k| k.1.panes()).collect(),
        }
    }

    fn any(&self, seen: Seen) -> bool {
        self.panes().into_iter().any(seen)
    }

    /// The smallest width and height its boxes shown can take.
    fn min(&self, seen: Seen) -> egui::Vec2 {
        match self {
            Node::Leaf(p) => p.min(),
            Node::Split { row, kids } => {
                let mut m = egui::Vec2::ZERO;
                for (n, k) in kids.iter().filter(|k| k.1.any(seen)).enumerate() {
                    let (s, gap) = (k.1.min(seen), if n > 0 { GAP[*row as usize] } else { 0.0 });
                    m = if *row { vec2(m.x + s.x + gap, m.y.max(s.y)) } else { vec2(m.x.max(s.x), m.y + s.y + gap) };
                }
                m
            }
        }
    }

    /// Each box shown and its place in `area`, and the rooms between them. A part with no box shown takes none.
    pub fn place(&self, area: Rect, seen: Seen) -> (Vec<(Pane, Rect)>, Vec<Bar>) {
        let (mut out, mut bars) = (Vec::new(), Vec::new());
        self.place_in(area, seen, &mut Vec::new(), &mut out, &mut bars);
        (out, bars)
    }

    fn place_in(&self, area: Rect, seen: Seen, path: &mut Vec<usize>, out: &mut Vec<(Pane, Rect)>, bars: &mut Vec<Bar>) {
        let (row, kids) = match self {
            Node::Leaf(p) => {
                if seen(*p) {
                    out.push((*p, area));
                }
                return;
            }
            Node::Split { row, kids } => (*row, kids),
        };
        let shown: Vec<usize> = (0..kids.len()).filter(|&i| kids[i].1.any(seen)).collect();
        let sum: f32 = shown.iter().map(|&i| kids[i].0).sum();
        let gap = GAP[row as usize];
        let room = (if row { area.width() } else { area.height() } - gap * shown.len().saturating_sub(1) as f32).max(1.0);
        let mut at = if row { area.left() } else { area.top() };
        for (n, &i) in shown.iter().enumerate() {
            let len = room * kids[i].0 / sum;
            let part = |a: f32, b: f32| if row { Rect::from_x_y_ranges(a..=b, area.y_range()) } else { Rect::from_x_y_ranges(area.x_range(), a..=b) };
            if n > 0 {
                bars.push(Bar { path: path.clone(), i: shown[n - 1], j: i, row, rect: part(at - gap, at) });
            }
            path.push(i);
            kids[i].1.place_in(part(at, at + len), seen, path, out, bars);
            path.pop();
            at += len + gap;
        }
    }

    /// The room between two parts moved to `to` (its middle, along the split), `area` being the whole tree's.
    pub fn drag(&mut self, bar: &Bar, area: Rect, to: f32, seen: Seen) {
        let (mut node, mut area) = (self, area);
        for &k in &bar.path {
            let Node::Split { row, kids } = node else { return };
            area = part_of(*row, kids, area, seen, k);
            node = &mut kids[k].1;
        }
        let Node::Split { row, kids } = node else { return };
        let (row, gap) = (*row, GAP[*row as usize]);
        let (a, b) = (part_of(row, kids, area, seen, bar.i), part_of(row, kids, area, seen, bar.j));
        let (lo, hi) = if row { (a.left(), b.right()) } else { (a.top(), b.bottom()) };
        let along = |v: egui::Vec2| if row { v.x } else { v.y };
        let (ma, mb) = (along(kids[bar.i].1.min(seen)), along(kids[bar.j].1.min(seen)));
        let room = hi - lo - gap;
        if room <= ma + mb {
            return; // (too small a window to share out)
        }
        let first = (to - gap / 2.0 - lo).clamp(ma, room - mb);
        let sum = kids[bar.i].0 + kids[bar.j].0;
        kids[bar.i].0 = sum * first / room;
        kids[bar.j].0 = sum * (room - first) / room;
    }

    /// The tree without `p`.
    fn without(self, p: Pane) -> Option<Node> {
        match self {
            Node::Leaf(q) => (q != p).then_some(Node::Leaf(q)),
            Node::Split { row, kids } => Node::split(row, kids.into_iter().filter_map(|(s, n)| Some((s, n.without(p)?))).collect()),
        }
    }

    /// `p` put on that side of the box `by`, which gives it half of its place. `merge`: as one more part of the row
    /// or column `by` is in, when it goes that way.
    fn beside(&mut self, p: Pane, by: Pane, side: Side, merge: bool) {
        let pair = |row: bool, s: f32| {
            let two = if side.first() { [p, by] } else { [by, p] };
            Node::Split { row, kids: two.map(|q| (s, Node::Leaf(q))).to_vec() }
        };
        match self {
            Node::Leaf(q) if *q == by => *self = pair(side.row(), 0.5),
            Node::Leaf(_) => {}
            Node::Split { row, kids } => {
                let here = kids.iter().position(|k| k.1 == Node::Leaf(by));
                match here {
                    Some(i) if merge && *row == side.row() => {
                        kids[i].0 /= 2.0;
                        let share = kids[i].0;
                        kids.insert(if side.first() { i } else { i + 1 }, (share, Node::Leaf(p)));
                    }
                    _ => kids.iter_mut().for_each(|k| k.1.beside(p, by, side, merge)),
                }
            }
        }
    }

    /// `p` along the window's whole edge on that side.
    fn edge(self, p: Pane, side: Side) -> Node {
        let one = (EDGE_SHARE, Node::Leaf(p));
        let mut kids: Vec<(f32, Node)> = match self {
            Node::Split { row, kids } if row == side.row() => {
                let sum: f32 = kids.iter().map(|k| k.0).sum();
                kids.into_iter().map(|(s, n)| (s / sum * (1.0 - EDGE_SHARE), n)).collect()
            }
            other => vec![(1.0 - EDGE_SHARE, other)],
        };
        kids.insert(if side.first() { 0 } else { kids.len() }, one);
        Node::Split { row: side.row(), kids }
    }

    /// `p` moved: over the box `by` (beside it, or in its place), or to the window's own edge (`by` None).
    pub fn moved(&self, p: Pane, by: Option<Pane>, side: Side) -> Node {
        match (by, side) {
            (Some(by), _) if by == p => self.clone(),
            (Some(by), Side::Middle) => {
                let mut n = self.clone();
                n.swap(p, by);
                n
            }
            (None, Side::Middle) => self.clone(),
            _ => {
                let Some(mut n) = self.clone().without(p) else { return self.clone() };
                match by {
                    Some(by) => {
                        n.beside(p, by, side, true);
                        n
                    }
                    None => n.edge(p, side),
                }
            }
        }
    }

    fn swap(&mut self, a: Pane, b: Pane) {
        match self {
            Node::Leaf(p) if *p == a => *p = b,
            Node::Leaf(p) if *p == b => *p = a,
            Node::Leaf(_) => {}
            Node::Split { kids, .. } => kids.iter_mut().for_each(|k| k.1.swap(a, b)),
        }
    }

    /// The tree with every box in it (a hidden one keeps a place for when it comes back).
    pub fn complete(mut self) -> Node {
        for p in PANES {
            let has = self.panes();
            if has.contains(&p) {
                continue;
            }
            match p {
                Pane::Screen2 if has.contains(&Pane::Screen) => self.beside(p, Pane::Screen, Side::Bottom, false),
                Pane::Usage | Pane::Map if has.contains(&Pane::Screen) => self.beside(p, Pane::Screen, Side::Bottom, false),
                Pane::Feed => self = self.edge(p, Side::Left),
                _ => self = self.edge(p, Side::Right),
            }
        }
        self
    }
}

/// The place of part `k` of a split that has `area`.
fn part_of(row: bool, kids: &[(f32, Node)], area: Rect, seen: Seen, k: usize) -> Rect {
    let shown: Vec<usize> = (0..kids.len()).filter(|&i| kids[i].1.any(seen)).collect();
    let sum: f32 = shown.iter().map(|&i| kids[i].0).sum();
    let gap = GAP[row as usize];
    let room = (if row { area.width() } else { area.height() } - gap * shown.len().saturating_sub(1) as f32).max(1.0);
    let before: f32 = shown.iter().take_while(|&&i| i != k).map(|&i| room * kids[i].0 / sum + gap).sum();
    let len = room * kids[k].0 / sum;
    if row {
        Rect::from_x_y_ranges(area.left() + before..=area.left() + before + len, area.y_range())
    } else {
        Rect::from_x_y_ranges(area.x_range(), area.top() + before..=area.top() + before + len)
    }
}

/// The game screen's column, normal or grand, in a window `w` wide.
fn mid_width(w: f32, big: bool) -> f32 {
    if big { (w * 0.42).clamp(300.0, 1700.0) } else { (w * 0.24).clamp(300.0, 760.0) }
}

/// A ready-made layout (normal, or grand: a wider game screen) in `area`, of a window `win` big: the feed, then the
/// game screen over the agent's box and the map, then the Partie panel. `screen_h`: how tall a screen's box is for
/// its picture, in that width and with that much height at most.
pub(crate) fn preset(area: Rect, win: egui::Vec2, big: bool, seen: Seen, screen_h: &dyn Fn(Pane, f32, f32) -> f32) -> Option<Node> {
    let (feed, party) = (seen(Pane::Feed), seen(Pane::Party));
    let screens: Vec<Pane> = [Pane::Screen, Pane::Screen2].into_iter().filter(|p| seen(*p)).collect();
    let under: Vec<Pane> = [Pane::Usage, Pane::Map].into_iter().filter(|p| seen(*p)).collect();
    let mid = !screens.is_empty() || !under.is_empty();
    let cols = feed as usize + party as usize + mid as usize;
    let room = area.width() - GAP[1] * cols.saturating_sub(1) as f32;
    let party_w = if !party { 0.0 } else if cols == 1 { room } else { ((win.x * 0.28).clamp(360.0, 900.0) - 10.0).min(room) };
    let mid_w = if !mid { 0.0 } else if feed { mid_width(win.x, big) - 4.0 } else { room - party_w };
    let feed_w = (room - party_w - mid_w).max(50.0);
    let mut kids: Vec<(f32, Node)> = Vec::new();
    if feed {
        kids.push((feed_w, Node::Leaf(Pane::Feed)));
    }
    if mid {
        let max_h = win.y * if big { 0.62 } else { 0.42 } / screens.len().max(1) as f32;
        let mut rows: Vec<(f32, Node)> = screens.iter().map(|p| (if under.is_empty() { 1.0 } else { screen_h(*p, mid_w, max_h) }, Node::Leaf(*p))).collect();
        // the grand column: the agent's box and the map side by side, each the whole height left under the screen
        // (one under the other they were both short); the usual column keeps them stacked
        let wide = big && under.len() == 2;
        let parts = screens.len() + if wide { 1 } else { under.len() };
        let rest = (area.height() - rows.iter().map(|r| r.0).sum::<f32>() - GAP[0] * parts.saturating_sub(1) as f32).max(80.0);
        match under[..] {
            [a, b] if wide => rows.push((rest, Node::Split { row: true, kids: vec![(0.5, Node::Leaf(a)), (0.5, Node::Leaf(b))] })),
            [a, b] => {
                rows.push((rest * 0.58 + 8.0, Node::Leaf(a)));
                rows.push((rest * 0.42 - 8.0, Node::Leaf(b)));
            }
            [a] => rows.push((rest, Node::Leaf(a))),
            _ => {}
        }
        kids.push((mid_w, Node::split(false, rows)?));
    }
    if party {
        kids.push((party_w, Node::Leaf(Pane::Party)));
    }
    Node::split(true, kids)
}

#[cfg(test)]
mod tests {
    use super::*;

    const AREA: Rect = Rect { min: pos2(6.0, 40.0), max: pos2(1914.0, 940.0) };

    fn all(p: Pane) -> bool {
        p != Pane::Screen2
    }

    fn usual(big: bool, seen: Seen) -> Node {
        preset(AREA, vec2(1920.0, 1040.0), big, seen, &|_, _, h| h.min(330.0)).unwrap()
    }

    fn rect(n: &Node, seen: Seen, p: Pane) -> Rect {
        n.place(AREA, seen).0.into_iter().find(|r| r.0 == p).unwrap().1
    }

    #[test]
    fn a_layout_fills_the_window_without_overlap() {
        for big in [false, true] {
            for hide in PANES {
                let seen = |p: Pane| p != hide;
                let (got, _) = usual(big, &seen).place(AREA, &seen);
                assert_eq!(got.len(), 5);
                for (k, a) in got.iter().enumerate() {
                    assert!(AREA.expand(0.5).contains_rect(a.1), "{a:?}");
                    assert!(got[k + 1..].iter().all(|b| !a.1.shrink(0.5).intersects(b.1)));
                }
                let filled: f32 = got.iter().map(|r| r.1.area()).sum();
                assert!(filled > AREA.area() * 0.97, "{hide:?} {big} {}", filled / AREA.area());
            }
        }
    }

    #[test]
    fn a_layout_survives_the_settings_file() {
        let n = usual(true, &all).complete();
        assert_eq!(n.panes().len(), 6);
        let back = Node::of_json(&n.json()).unwrap();
        for (p, r) in n.place(AREA, &all).0 {
            assert!((rect(&back, &all, p).min - r.min).length() < 1.0);
        }
        assert!(Node::of_json(&json!({"row": [[1, "map"], [1, "map"]]})).is_none());
        assert!(Node::of_json(&json!({"row": [[1, "nothing"]]})).is_none());
        assert!(Node::of_json(&Value::Null).is_none());
    }

    #[test]
    fn hidden_boxes_leave_no_hole_and_change_nothing_else() {
        // (every box in the tree, the touch screen hidden: the same places as without it)
        let n = usual(false, &all);
        let full = n.clone().complete();
        for (p, r) in n.place(AREA, &all).0 {
            assert!((rect(&full, &all, p).min - r.min).length() < 1.0, "{p:?}");
        }
    }

    #[test]
    fn a_divider_resizes_its_two_parts_and_stops_at_their_smallest() {
        let mut n = usual(false, &all).complete();
        let before = n.place(AREA, &all).0;
        let bars = n.place(AREA, &all).1;
        let bar = bars.iter().find(|b| b.row).unwrap();
        n.drag(bar, AREA, bar.rect.center().x - 100.0, &all);
        assert!((rect(&n, &all, Pane::Feed).width() - (before[0].1.width() - 100.0)).abs() < 1.0);
        assert!((rect(&n, &all, Pane::Party).width() - before.last().unwrap().1.width()).abs() < 1.0);
        let bars = n.place(AREA, &all).1;
        n.drag(bars.iter().find(|b| b.row).unwrap(), AREA, -5000.0, &all);
        assert!((rect(&n, &all, Pane::Feed).width() - Pane::Feed.min().x).abs() < 1.0);
        // (one inside another split)
        let bars = n.place(AREA, &all).1;
        let bar = bars.iter().find(|b| !b.row).unwrap();
        let (y, h) = (bar.rect.center().y, rect(&n, &all, Pane::Screen).height());
        n.drag(bar, AREA, y + 40.0, &all);
        assert!((rect(&n, &all, Pane::Screen).height() - h - 40.0).abs() < 1.0);
    }

    #[test]
    fn a_box_moves_beside_another_to_an_edge_or_in_its_place() {
        let n = usual(false, &all).complete();
        let beside = n.moved(Pane::Map, Some(Pane::Feed), Side::Bottom);
        let (f, m) = (rect(&beside, &all, Pane::Feed), rect(&beside, &all, Pane::Map));
        assert!(m.top() > f.bottom() && (m.width() - f.width()).abs() < 0.1 && (m.height() - f.height()).abs() < 1.0);
        let edge = n.moved(Pane::Feed, None, Side::Bottom);
        let f = rect(&edge, &all, Pane::Feed);
        assert!((f.width() - AREA.width()).abs() < 0.1 && (f.bottom() - AREA.bottom()).abs() < 0.1);
        let swap = n.moved(Pane::Feed, Some(Pane::Party), Side::Middle);
        assert_eq!(rect(&swap, &all, Pane::Feed), rect(&n, &all, Pane::Party));
        for t in [beside, edge, swap] {
            assert_eq!(t.panes().len(), 6);
        }
        assert_eq!(n.moved(Pane::Map, Some(Pane::Map), Side::Left), n);
    }

    #[test]
    fn the_drop_side_is_the_nearest_edge() {
        let r = Rect::from_min_size(pos2(0.0, 0.0), vec2(100.0, 100.0));
        for (p, s) in [((5.0, 50.0), Side::Left), ((95.0, 50.0), Side::Right), ((50.0, 8.0), Side::Top), ((50.0, 90.0), Side::Bottom), ((50.0, 50.0), Side::Middle)] {
            assert_eq!(Side::at(r, pos2(p.0, p.1)), s);
        }
    }
}
