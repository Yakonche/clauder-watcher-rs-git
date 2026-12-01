"""Memory structures declared as data.

A `Layout` names the fields of one structure of a game's memory (a party Pokémon, a battle struct, a map object…):
offset, kind and, for arrays, count. `read` decodes every field from one block of bytes at once. The readers fetch
that block their own way (PyBoy memory, the GBA bus, the DS RAM view) and keep the game logic; the offsets live in
one table per structure, with the name the game's sources give it, instead of numbers spread through the code.

    PARTY_MON = Layout("party_struct (pokecrystal)", 0x30,
                       ("species", 0x00), ("item", 0x01), ("moves", 0x02, "u8", 4),
                       ("exp", 0x08, "u24be"), ("hp", 0x22, "u16be"), ("max_hp", 0x24, "u16be"))
    mon = PARTY_MON.read(r.rds(addr, PARTY_MON.size))   # {"species": 156, "moves": [...], "hp": 64, ...}
"""
import struct
from typing import NamedTuple

# kind -> (struct format, size); u24 / u24be are three bytes (Gen 1-2 experience)
KINDS = {
    "u8": ("<B", 1), "s8": ("<b", 1),
    "u16": ("<H", 2), "s16": ("<h", 2), "u32": ("<I", 4), "s32": ("<i", 4),
    "u16be": (">H", 2), "s16be": (">h", 2), "u32be": (">I", 4),
    "u24": (None, 3), "u24be": (None, 3),
    "bytes": (None, 1),   # count = length: the raw bytes
}
# the kinds the one-unpack fast path takes (little-endian struct codes; "bytes" as a string of `count`)
LITTLE = {"u8": "B", "s8": "b", "u16": "H", "s16": "h", "u32": "I", "s32": "i", "bytes": "s"}


class Field(NamedTuple):
    name: str
    offset: int
    kind: str = "u8"
    count: int = 1   # an array of `count` values (or, for "bytes", the length)

    @property
    def size(self):
        return KINDS[self.kind][1] * self.count

    def decode(self, data, base=0):
        at = base + self.offset
        if self.kind == "bytes":
            return bytes(data[at:at + self.count])
        values = [self.one(data, at + k * KINDS[self.kind][1]) for k in range(self.count)]
        return values[0] if self.count == 1 else values

    def one(self, data, at):
        if self.kind == "u24":
            return data[at] | data[at + 1] << 8 | data[at + 2] << 16
        if self.kind == "u24be":
            return data[at] << 16 | data[at + 1] << 8 | data[at + 2]
        fmt, size = KINDS[self.kind]
        return struct.unpack(fmt, bytes(data[at:at + size]))[0]


class Layout:
    """A structure: its name (as the game's sources call it), its size in bytes, its fields."""

    def __init__(self, name, size, *fields):
        self.name, self.size = name, size
        self.fields = {f[0]: Field(*f) for f in fields}
        for f in self.fields.values():
            if f.kind not in KINDS:
                raise ValueError(f"{name}.{f.name}: unknown kind {f.kind!r}")
            if f.offset + f.size > size:
                raise ValueError(f"{name}.{f.name}: past the structure's {size} bytes")
        self._pack()

    def _pack(self):
        """The fast path: the whole structure as one struct.Struct (readers decode some structures many times a
        frame: a bag's slots, the map's objects), when every field is little-endian (or bytes) and none overlap;
        `_slots` maps each field, in declaration order, to its place in the unpacked tuple."""
        self._struct, fmt, pos, at, k = None, "<", 0, {}, 0
        for f in sorted(self.fields.values(), key=lambda f: f.offset):
            if f.kind not in LITTLE or f.offset < pos:
                return
            fmt += f"{f.offset - pos}x" if f.offset > pos else ""
            fmt += f"{f.count}{LITTLE[f.kind]}" if f.count > 1 or f.kind == "bytes" else LITTLE[f.kind]
            n = 1 if f.kind == "bytes" or f.count == 1 else f.count
            at[f.name] = (k, None if n == 1 else n)
            k, pos = k + n, f.offset + f.size
        self._struct = struct.Struct(fmt + (f"{self.size - pos}x" if self.size > pos else ""))
        self._slots = [(name, *at[name]) for name in self.fields]
        self._one = {f.name: (struct.Struct("<" + LITTLE[f.kind]), f.offset) for f in self.fields.values()
                     if f.kind != "bytes" and f.count == 1}

    def _values(self, v):
        return {name: v[i] if n is None else list(v[i:i + n]) for name, i, n in self._slots}

    def read(self, data, base=0):
        """Every field, decoded from `data` (bytes, bytearray, memoryview or a numpy uint8 array) at `base`: one
        unpack when the structure allows it and lies whole in `data`, else field by field (the same values)."""
        if self._struct is not None:
            try:
                return self._values(self._struct.unpack_from(data, base))
            except (struct.error, TypeError, ValueError, BufferError):
                pass   # (data too short, or a buffer struct cannot take: the field-by-field path below)
        return {name: f.decode(data, base) for name, f in self.fields.items()}

    def read_array(self, data, count, base=0):
        """`count` structures one after the other from `base`: [read(data, base + size * i) for i in range(count)]."""
        if self._struct is not None:
            try:
                return [self._values(v) for v in self._struct.iter_unpack(memoryview(data)[base:base + self.size * count])]
            except (struct.error, TypeError, ValueError, BufferError):
                pass
        return [self.read(data, base + self.size * i) for i in range(count)]

    def get(self, data, name, base=0):
        """One field."""
        one = self._one.get(name) if self._struct is not None else None
        if one:
            try:
                return one[0].unpack_from(data, base + one[1])[0]
            except (struct.error, TypeError, ValueError, BufferError):
                pass
        return self.fields[name].decode(data, base)

    def offset(self, name):
        return self.fields[name].offset

    def __repr__(self):
        return f"Layout({self.name!r}, {self.size}, {len(self.fields)} fields)"
