"""What goto / walk say of the Repel in use (the readers' `repel_steps`), so that its end surprises nobody: a short note
at the end of their answer, when few steps are left, when the way still to go is longer than them, when it ran out.

From Gen 2 on the game refuses another Repel while one works: the note says to use it right after the end, not before
(Gen 1 takes it at once, the steps left are lost)."""
import functools

SOON = 25   # steps left from which the note is given


def left(r):
    """The steps left (0: no Repel in use), None when not known (another screen, a game that does not say)."""
    try:
        return r.repel_steps()
    except Exception:  # noqa: BLE001  (a reader without it, memory being rewritten)
        return None


def note(before, after, route=0, gen=3):
    """The end of the answer: steps left before and after the walk, the way's length in steps (0: not known)."""
    if before == 0 or not before and not after or after is None:
        return ""
    if not after:
        far = f" (il restait {before} pas pour un chemin de {route})" if route > before else ""
        return f" ; le Repousse est terminé{far} : remets-en un avant de continuer dans les herbes / la grotte"
    rest = route - (before - after) if before else 0
    if rest > max(after, 2):   # (stopped on the way; 2: a turn, a ledge count otherwise than a step)
        way = f" pour {rest} pas de chemin : il s'arrêtera en route (message)"
    elif after <= SOON:
        way = " avant qu'il s'arrête (message)"
    else:
        return ""
    how = ("tu peux en remettre un dès maintenant" if gen == 1 else
           "remets-en un juste après (le jeu refuse avant), avant de continuer dans les herbes / la grotte")
    return f" ; Repousse : encore {after} pas{way} : {how}"


def planned(g, steps):
    """goto's first way, in steps (told's note compares it with the steps left)."""
    g.repel_route = getattr(g, "repel_route", 0) or steps


def told(op):
    """Decorator of the ops goto(g, x, y) and walk(g, dx, dy): the note at the end of their answer (once: goto walks
    by calling walk)."""
    @functools.wraps(op)
    def run(g, x, y):
        if getattr(g, "repel_walking", False):
            return op(g, x, y)
        before = left(g.r)
        g.repel_walking, g.repel_route = True, abs(x) + abs(y) if op.__name__ == "walk" else 0
        try:
            msg = op(g, x, y)
        finally:
            g.repel_walking = False
        return msg + note(before, left(g.r), g.repel_route, getattr(g, "gen", 3)) if msg else msg
    return run
