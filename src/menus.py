"""The games' menus as one model, and one engine that moves their cursors: a planner and a driver.

A Menu is a count of items (or the items themselves) laid out in a grid: `cols` 1 is a vertical list, `rows` 1 a
horizontal one (horizontal=True: one row, x = i). Index i sits at x = i % cols, y = i // cols (major="col":
x = i // rows, y = i % rows); a place can also be given as (x, y) (a free grid: cols=None, the region map); a list's
count can stay unknown (None) when it does not wrap. Options, each one a quirk of some game's menu:
- `wrap` (or `wrap_x` / `wrap_y`, per axis): the cursor goes round; `tie`: the way taken when both ways round are as
  long ("forward": right / down, as every loop did);
- `order`: the axis walked first ("xy": left / right first, the Gen 3 battle menus; "yx": up / down first);
- `fold`: an index past the grid is read modulo its size on each axis (a cursor byte the game tests by its bits);
- `cells`: the places that exist (a press skips the missing ones, as Sky's name keyboard does);
- `page`: two page keys (`page_keys`) jump that many rows, stopping at the ends;
- `stride` / `fine`: a normal press moves `stride` places, the `fine` token one (the region map's held arrow);
- `keys`: the button (or token) each way is pressed with, when it is not the way's own name.

The planner: plan(menu, cur, target) -> the keys, shortest; blind(menu, target, home) -> the keys from an unknown
place (the home keys first); search(start, goal, moves) -> breadth first over any moves; seq(keys) -> a press
sequence ("up*3"). The drivers: drive(read, press, ...) is the closed loop (read the cursor, press the first key
of the plan, read again: until there, out of tries, lost, stuck, or a Stop) -> Result; walk(read, press, target,
menu) is the open loop (one read, the whole plan pressed, one check). The waits between presses are the press
callback's own (each loop keeps its hold / after frames), the screen's waits the read callback's (WAIT).
"""
WAYS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


class Menu:
    def __init__(self, count=None, *, items=None, cols=1, rows=None, horizontal=False, wrap=False, wrap_x=None,
                 wrap_y=None, order="xy", tie="forward", fold=False, cells=None, major="row", page=0,
                 page_keys=("left", "right"), stride=1, fine=None, keys=None):
        self.items = list(items) if items is not None else None
        self.count = len(self.items) if self.items is not None else count
        if horizontal:
            cols, rows, major = self.count, 1, "col"
        self.cols = cols
        if rows is None and cols and self.count is not None:
            rows = -(-self.count // cols)
        self.rows = rows
        self.wrap_x = wrap if wrap_x is None else wrap_x
        self.wrap_y = wrap if wrap_y is None else wrap_y
        self.order, self.tie, self.fold, self.major = order, tie, fold, major
        self.cells = set(cells) if cells is not None else None
        self.page, self.page_keys = page, page_keys
        self.stride, self.fine = stride, fine
        self.keys = dict(keys or {})

    def index(self, item):
        """The index of an item (by its label)."""
        return self.items.index(item)

    def xy(self, i):
        """The (x, y) of an index (or of a place given as (x, y))."""
        if isinstance(i, tuple):
            return i
        if self.major == "col":
            x, y = divmod(i, self.rows)
        else:
            y, x = divmod(i, self.cols)
        if self.fold:
            x, y = x % self.cols, y % self.rows
        return x, y

    def at(self, x, y):
        """The index of a place."""
        return x * self.rows + y if self.major == "col" else y * self.cols + x

    def key(self, way):
        return self.keys.get(way, way)

    def step(self, i, way):
        """Where one press of `way` takes the cursor from index i (holes skipped, round when the axis wraps; the
        same place at an edge)."""
        if way in (self.page_keys if self.page else ()):
            n = self.page if way == self.page_keys[1] else -self.page
            return min(max(i + n, 0), self.count - 1)
        dx, dy = WAYS[way]
        x, y = self.xy(i)
        span = max(self.cols, self.rows)
        for _ in range(span):
            nx, ny = x + dx, y + dy
            if self.wrap_x:
                nx %= self.cols
            if self.wrap_y:
                ny %= self.rows
            if not (0 <= nx < self.cols and 0 <= ny < self.rows):
                return i
            x, y = nx, ny
            if self.cells is None or self.at(x, y) in self.cells:
                break
        return self.at(x, y)

    def moves(self, i):
        """(way, index) for every press from index i that moves the cursor."""
        for way in tuple(WAYS) + (self.page_keys if self.page else ()):
            j = self.step(i, way)
            if j != i:
                yield way, j


def _axis(c, t, n, wrap, tie, back, fwd):
    """The ways along one axis from c to t."""
    if c == t:
        return []
    if wrap and n:
        d = (t - c) % n
        if d == 0:   # (an index outside the menu, a read gone wrong: one press forward, as the loops did)
            return [fwd]
        if d < n - d or (d == n - d and tie == "forward"):
            return [fwd] * d
        return [back] * (n - d)
    return [fwd] * (t - c) if t > c else [back] * (c - t)


def _strided(ways, stride, fine):
    """A run of one way with presses that move `stride` places, the rest with the short press `fine`."""
    if stride == 1 or not ways:
        return ways
    n, way = len(ways), ways[0]
    return [way] * (n // stride) + [fine.format(way)] * (n % stride)


def plan(menu, cur, target):
    """The keys that take the cursor from `cur` to `target` (indexes or (x, y)), shortest: each axis in `order`,
    round when it wraps (ties: `tie`); a menu with holes or page keys: breadth first (search)."""
    if menu.cells is not None or menu.page:
        return [menu.key(w) for w in search(cur, target, menu.moves) or []]
    (cx, cy), (tx, ty) = menu.xy(cur), menu.xy(target)
    xs = _strided(_axis(cx, tx, menu.cols, menu.wrap_x, menu.tie, "left", "right"), menu.stride, menu.fine)
    ys = _strided(_axis(cy, ty, menu.rows, menu.wrap_y, menu.tie, "up", "down"), menu.stride, menu.fine)
    return [menu.key(w) for w in (xs + ys if menu.order == "xy" else ys + xs)]


def blind(menu, target, home=1):
    """The keys from a place not read: `home` presses toward the first place on each axis (left, then up: an edge
    stops the cursor), then the plan from there."""
    ways = (["left"] * home if menu.cols and menu.cols > 1 else []) + ["up"] * home
    return [menu.key(w) for w in ways] + plan(menu, 0, target)


def search(start, goal, moves):
    """Breadth first: the fewest ways from `start` to `goal`, `moves(place)` giving (way, next place) in the order
    they are tried; None when the goal is out of reach."""
    seen, todo = {start: []}, [start]
    for at in todo:   # (the list grows while it is walked)
        if at == goal:
            return seen[at]
        for way, there in moves(at):
            if there not in seen:
                seen[there] = seen[at] + [way]
                todo.append(there)
    return None


def seq(keys):
    """Keys as a press sequence (Game.run_seq): a run of one key as "key*n"."""
    out = []
    for k in keys:
        if out and out[-1][0] == k:
            out[-1][1] += 1
        else:
            out.append([k, 1])
    return " ".join(k if n == 1 else f"{k}*{n}" for k, n in out)


# the driver ---------------------------------------------------------------------------------------------------
WAIT = "<wait>"   # read(): the screen is moving (the read waited itself): nothing pressed, the try counted


class Stop:
    """read() or step(): stop here, `why` said (Result.why "stop", Result.said)."""

    def __init__(self, said=""):
        self.said = said


class Result:
    """ok; why: "there", "lost" (read gave None), "tries", "stuck", "stop", "refused" (press gave False), "final"
    (the check after the tries); at: the cursor last read; key: the key last chosen; presses: how many."""

    def __init__(self, ok, why, at=None, key=None, presses=0, said=""):
        self.ok, self.why, self.at, self.key, self.presses, self.said = ok, why, at, key, presses, said

    def __bool__(self):
        return self.ok

    def __repr__(self):
        return f"Result({self.ok}, {self.why!r}, at={self.at!r}, key={self.key!r}, presses={self.presses})"


def drive(read, press, target=None, *, menu=None, tries, step=None, done=None, stay=None, lost="fail",
          final=False, stuck=0, same=None, burst=False):
    """The closed loop: up to `tries` times, read the cursor (read(): its place, None when lost, WAIT, a Stop),
    stop when there (done(cur), else cur == target), else press the first key toward the target (step(cur): a key,
    keys, None or a Stop; else plan(menu, cur, target)); `burst`: all of them in one press(keys). Nothing to press
    while not there: `stay` (a key) or nothing. lost: "fail" (at once) or "stop" (out of the loop: the final check).
    stuck: that many reads in a row at the same place (same(cur)) stop. press() returning False stops ("refused").
    final: after the tries (or a "stop" loss), one more read (True) or final() decides; "always": there too (the loops
    that left on the target, then checked it with one more read)."""
    there = done or (lambda c: c == target)
    at, key, presses, prev, still = None, None, 0, None, 0
    for _ in range(tries):
        cur = read()
        if isinstance(cur, str) and cur == WAIT:
            continue
        if isinstance(cur, Stop):
            return Result(False, "stop", at, key, presses, cur.said)
        if cur is None:
            if lost == "stop":
                break
            return Result(False, "lost", None, key, presses)
        at = cur
        if there(cur):
            if final == "always":
                break
            return Result(True, "there", cur, key, presses)
        keys = step(cur) if step else plan(menu, cur, target)
        if isinstance(keys, Stop):
            return Result(False, "stop", cur, key, presses, keys.said)
        keys = [keys] if isinstance(keys, str) else list(keys or [])
        if stuck:
            here = same(cur) if same else cur
            still = still + 1 if here == prev else 0
            if still >= stuck:
                return Result(False, "stuck", cur, key, presses)
            prev = here
        if not keys and stay is not None:
            keys = [stay]
        if not keys:
            continue
        key = keys if burst else keys[0]
        presses += 1
        if press(key) is False:
            return Result(False, "refused", cur, key, presses)
    if final:
        cur = final() if callable(final) else read()
        return Result(cur is not None and there(cur), "final", cur, key, presses)
    return Result(False, "tries", at, key, presses)


def walk(read, press, target, menu, *, valid=None, check=True):
    """The open loop: one read, the whole plan pressed (nothing when valid(at) says the read is not a place of the
    menu), then one read to check (`check`=False: not when the first read was not valid) -> True when there."""
    at = read()
    ok = valid(at) if valid else at is not None
    for k in plan(menu, at, target) if ok else ():
        press(k)
    if not ok and not check:
        return False
    return read() == target
