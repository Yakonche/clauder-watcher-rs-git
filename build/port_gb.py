"""Ports a Game Boy symbol table (pret .sym) from a ROM to another build of the same game (another language, an
unusual dump), for the ROMs that have no disassembly: French Gold / Silver / Crystal, a Japanese Green dump.

    python build/port_gb.py REF.gb REF.sym TARGET.gb OUT.sym [--names first-names.json] [--check TRUE.sym]

- RAM symbols (WRAM / HRAM): every instruction of the reference ROM that uses a RAM address (ld a,[nn] / ld [nn],a /
  ld hl|de|bc,nn) is looked for in the target ROM by its surrounding bytes (16-bit operands wildcarded); a unique
  match gives that address in the target. A symbol takes the shift most of its own uses agree on, else the shift
  of the closest addresses around it when both sides agree.
- ROM labels (data tables, code): their first bytes (operands wildcarded), unique in the target; text tables differ
  between languages: `--names` gives the first entry of each in the target's charset (hex), found by search.
- `--check` compares the result with a real table of the target (to measure the method on a known pair).
Only what the engine reads needs to be right; the output lists the other symbols too when they port cleanly.
"""
import json
import re
import sys
from collections import Counter

OPS16 = {0x01, 0x08, 0x11, 0x21, 0x31, 0xC2, 0xC3, 0xC4, 0xCA, 0xCC, 0xCD, 0xD2, 0xD4, 0xDA, 0xDC, 0xEA, 0xFA}
RAM_OPS = {0x01, 0x11, 0x21, 0xEA, 0xFA}
OPS8 = {0x3E, 0x06, 0x0E, 0x16, 0x1E, 0x26, 0x2E, 0xE0, 0xF0}  # ld r,n and ldh: the immediate may differ (banks, HRAM)


def load_sym(path):
    out = {}
    for line in open(path, encoding="utf-8"):
        m = re.match(r"([0-9a-f]{2}):([0-9a-f]{4}) (\S+)", line)
        if m:
            out.setdefault(m.group(3), (int(m.group(1), 16), int(m.group(2), 16)))
    return out


def off(bank, a):
    return a if a < 0x4000 else bank * 0x4000 + (a - 0x4000)


def bank_addr(o):
    return (0, o) if o < 0x4000 else (o // 0x4000, 0x4000 + o % 0x4000)


def pattern(ctx):
    """Regex for these bytes with 16-bit operands (and 8-bit immediates) wildcarded."""
    parts, i = [], 0
    while i < len(ctx):
        b = ctx[i]
        parts.append(re.escape(bytes([b])))
        if b in OPS16 and i + 2 < len(ctx):
            parts.append(b"..")
            i += 3
        elif b in OPS8 and i + 1 < len(ctx):
            parts.append(b".")
            i += 2
        else:
            i += 1
    return re.compile(b"".join(parts), re.S)


def find_unique(rx, data, lo=0, hi=None):
    hi = len(data) if hi is None else hi
    it = rx.finditer(data, lo, hi)
    first = next(it, None)
    if first is None or next(it, None) is not None:
        return None
    return first.start()


def ram_pairs(ref, tgt, before=10, after=12):
    """{ref RAM address: Counter(target address)} from the instructions that use it."""
    pairs = {}
    nb = len(ref) // 0x4000
    for i in range(before, len(ref) - after - 3):
        b = ref[i]
        if b not in RAM_OPS:
            continue
        a = ref[i + 1] | ref[i + 2] << 8
        if not (0xC000 <= a < 0xE000 or 0xFF80 <= a < 0xFFFF):
            continue
        rx = pattern(ref[i - before:i + 3 + after])
        bank = i // 0x4000
        # the same bank first (most code keeps its bank), then everywhere
        lo, hi = (0, 0x4000) if bank == 0 else (max(0x4000, (bank - 1) * 0x4000), min(len(tgt), (bank + 2) * 0x4000))
        j = find_unique(rx, tgt, lo, hi)
        if j is None and nb and bank:
            j = find_unique(rx, tgt)
        if j is None:
            continue
        k = j + before
        if tgt[k] != b:
            continue
        t = tgt[k + 1] | tgt[k + 2] << 8
        pairs.setdefault(a, Counter())[t] += 1
    return pairs


def port_ram(sym, pairs):
    ram = sorted((a, n) for n, (bk, a) in sym.items() if 0xC000 <= a < 0xE000 or 0xFF80 <= a < 0xFFFF)
    deltas = {a: c.most_common(1)[0][0] - a for a, c in pairs.items()}
    known = sorted(deltas)
    out = {}
    import bisect
    for idx, (a, name) in enumerate(ram):
        if a in pairs:  # the address itself is used: what its uses say
            out[name] = (sym[name][0], pairs[a].most_common(1)[0][0], "exact")
            continue
        nxt = next((b for b, _ in ram[idx + 1:] if b > a), a + 1)
        own = Counter()
        for x in known[bisect.bisect_left(known, a):bisect.bisect_left(known, nxt)]:
            own[deltas[x]] += sum(pairs[x].values())
        if own:
            out[name] = (sym[name][0], a + own.most_common(1)[0][0], "uses")
            continue
        i = bisect.bisect_left(known, a)
        below = deltas[known[i - 1]] if i > 0 else None
        above = deltas[known[i]] if i < len(known) else None
        if below is not None and below == above:
            out[name] = (sym[name][0], a + below, "around")
        elif below is not None and (above is None or a - known[i - 1] < 8):
            out[name] = (sym[name][0], a + below, "below")
    return out


def code_refs(ref, tgt, wanted, before=10, after=12):
    """{(bank, address) of a ROM label: Counter((bank, address) in the target)} from `ld r16, label` in the label's own
    bank (or bank 0) of the reference, found again in the target by their surrounding bytes."""
    found = {}
    for i in range(before, len(ref) - after - 3):
        if ref[i] not in (0x01, 0x11, 0x21):
            continue
        a = ref[i + 1] | ref[i + 2] << 8
        if not 0x4000 <= a < 0x8000:
            continue
        key = (i // 0x4000, a)
        if key not in wanted:
            continue
        j = find_unique(pattern(ref[i - before:i + 3 + after]), tgt)
        if j is None or tgt[j + before] != ref[i]:
            continue
        k = j + before
        found.setdefault(key, Counter())[(k // 0x4000, tgt[k + 1] | tgt[k + 2] << 8)] += 1
    return found


def port_rom(sym, ref, tgt, names):
    out, left = {}, {}
    for name, (bank, a) in sym.items():
        if a >= 0x8000 or name.startswith(".") or "." in name:
            continue
        o = off(bank, a)
        if name in names:
            pat = bytes.fromhex(names[name])
            hits = [m.start() for m in re.finditer(re.escape(pat), tgt)]
            if len(hits) == 1:
                out[name] = (*bank_addr(hits[0]), "name")
            continue
        ctx = ref[o:o + 24]
        j = find_unique(pattern(ctx), tgt) if len(ctx) == 24 and len(set(ctx)) >= 6 else None
        if j is not None:
            out[name] = (*bank_addr(j), "bytes")
        elif 0x4000 <= a:
            left[(bank, a)] = name
    # what its bytes do not give (pointer tables, text...): the code that loads its address
    for key, c in code_refs(ref, tgt, set(left)).items():
        (bank, a), _ = c.most_common(1)[0]
        out[left[key]] = (bank, a, "code")
    return out


def main(argv):
    ref_rom, ref_sym, tgt_rom, out_path = argv[:4]
    opts = dict(zip(argv[4::2], argv[5::2]))
    ref, tgt = open(ref_rom, "rb").read(), open(tgt_rom, "rb").read()
    sym = load_sym(ref_sym)
    names = json.load(open(opts["--names"], encoding="utf-8")) if "--names" in opts else {}
    pairs = ram_pairs(ref, tgt)
    out = port_ram(sym, pairs)
    out.update(port_rom(sym, ref, tgt, names))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"; ported from {ref_sym} by build/port_gb.py ({len(out)} symbols)\n")
        for name, (bank, a, how) in sorted(out.items(), key=lambda kv: (kv[1][0], kv[1][1])):
            f.write(f"{bank:02x}:{a:04x} {name}\n")
    print(f"{len(pairs)} RAM addresses matched, {len(out)} symbols written")
    if "--check" in opts:
        true = load_sym(opts["--check"])
        want = [w for w in opts.get("--want", "").split(",") if w]
        for label, pool in (("all", list(out)), ("wanted", want)):
            ok = bad = miss = 0
            for n in pool:
                if n not in true:
                    continue
                if n not in out:
                    miss += 1
                elif (out[n][1], out[n][0] if out[n][1] >= 0x4000 and out[n][1] < 0x8000 else 0) == \
                        (true[n][1], true[n][0] if 0x4000 <= true[n][1] < 0x8000 else 0):
                    ok += 1
                else:
                    bad += 1
                    if label == "wanted":
                        print(f"  WRONG {n}: {out[n]} true {true[n]}")
            print(f"check {label}: ok {ok}, wrong {bad}, missing {miss}")
        for n in want:
            if n not in out:
                print(f"  MISSING {n}")


if __name__ == "__main__":
    main(sys.argv[1:])
