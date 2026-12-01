"""The ops by name: a registry instead of an if / elif chain (server.Game's agent ops and dashboard ops, play4's and
ram_pmd's commands).

An op is declared once, on what runs it:

    @GAME.op("walk", args=lambda c: (int(c.get("dx", 0)), int(c.get("dy", 0))))
    def walk(self, dx, dy): ...

- `args`: the command (its dict) -> the handler's arguments; none when omitted, CMD: the command itself.
- `only` / `refusal`: the op's own condition (a console, a generation...) and the answer when it does not hold
  ("{op}" in it: the op's name); checked before the arguments are read.
- `quiet`: the op answers no message ("") whatever the handler returns (press, tick, touch...).
A method is looked up on the object when the op runs (a subclass's override wins); a module's function in its module
(Registry(home=__name__)), so a function replaced there is the one called. A table entry that a decorator does not fit:
`REG.add(names, target, ...)`, the target a name or a function f(owner, *args).
"""
import sys


def CMD(cmd):
    """args=CMD: the handler gets the command (its dict) itself."""
    return (cmd,)


class Op:
    """One op of a registry: how to read its arguments and what runs it."""
    __slots__ = ("name", "target", "home", "args", "only", "refusal", "quiet", "origin")

    def __init__(self, name, target, home, args=None, only=None, refusal="", quiet=False, origin=None):
        self.name, self.target, self.home = name, target, home
        self.args, self.only, self.refusal, self.quiet, self.origin = args, only, refusal, quiet, origin

    def handler(self, owner):
        """What runs the op for this owner (a Game, or the game a module's function gets), called with its args."""
        if callable(self.target):
            return lambda *a: self.target(owner, *a)
        if self.home is None:   # a method: the owner's own (late bound)
            return getattr(owner, self.target)
        f = getattr(sys.modules[self.home], self.target)   # a module's function: the module's current one
        return lambda *a: f(owner, *a)

    def __call__(self, owner, op, cmd):
        if self.only is not None and not self.only(owner):
            return self.refusal.format(op=op)
        args = self.args(cmd) if self.args else ()
        out = self.handler(owner)(*args)
        return "" if self.quiet else out


class Registry:
    """op name -> Op. home=None: the handlers are methods of the owner; home=a module's name: its functions
    f(g, ...)."""

    def __init__(self, name, home=None):
        self.name, self.home, self.table = name, home, {}

    def op(self, *names, **how):
        """Decorator: the function / method runs these ops (it is returned unchanged)."""
        def register(f):
            self._put(names, f.__name__, (f.__module__, f.__qualname__), how)
            return f
        return register

    def add(self, names, target, **how):
        """Table form: `names` (one or a tuple) run by `target`, a name in the registry's home (or a method's name) or a
        function f(owner, *args)."""
        names = (names,) if isinstance(names, str) else tuple(names)
        if callable(target):
            line = getattr(getattr(target, "__code__", None), "co_firstlineno", 0)
            origin = (target.__module__, target.__qualname__, line)
        else:
            origin = (self.home, target)
        self._put(names, target, origin, how)

    def _put(self, names, target, origin, how):
        if not names:
            raise ValueError(f"{self.name}: an op needs a name")
        for n in names:
            old = self.table.get(n)
            if old is not None and old.origin != origin:   # (the same one again: its module reloaded)
                raise ValueError(f"{self.name}: op {n!r} registered twice ({old.origin} and {origin})")
            self.table[n] = Op(n, target, self.home, origin=origin, **how)

    def get(self, op):
        """The op's entry, or None (an op that is no name at all included: a list sent as op)."""
        try:
            return self.table.get(op)
        except TypeError:
            return None

    def __contains__(self, op):
        return self.get(op) is not None

    def names(self):
        return sorted(self.table)

    def call(self, owner, op, cmd):
        """Run the op (ValueError `unknown op ...` when the registry has no such op)."""
        entry = self.get(op)
        if entry is None:
            raise ValueError(f"unknown op {op!r}")
        return entry(owner, op, cmd)


GAME = Registry("game")   # server.Game's agent ops (./g ...), declared in server.py and the game_* mixins
DASH = Registry("dash")   # server.Game's dashboard ops (answered at once, even during a command): server.py
