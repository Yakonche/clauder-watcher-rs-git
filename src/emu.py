"""Emulator backends behind one small interface, so server.py drives GB/GBC and GBA the same way.

    tick(n)            run n frames (no frame limiting here: the server paces)
    press(b)/release(b) buttons: a b start select up down left right (+ l r on GBA)
    frame()            current picture, numpy HxWx3 uint8 (GB 144x160, GBA 160x240)
    read(addr, n)      bytes from the bus; u8/u16/u32 helpers
    save_state(path) / load_state(path), stop()

PyBoyEmu keeps `.pyboy` for the Gen 1/2 readers, which use PyBoy's tilemap and banked memory API.
MgbaEmu runs the mGBA libretro core in-process (libretro.py): memory regions come straight from
the core's memory map (pointers into its RAM), the picture from the software framebuffer.
"""
import ctypes
import io
import os
import struct
import time
from pathlib import Path

import numpy as np

import games

GB_BUTTONS = ("a", "b", "start", "select", "up", "down", "left", "right")
GBA_BUTTONS = GB_BUTTONS + ("l", "r")
NDS_BUTTONS = GBA_BUTTONS + ("x", "y")


class FrameClock:
    """The console's clock: the hour the session started at (a real one, written in the recording) plus the frames
    emulated since. A cartridge clock fed with it (Gen 2) tells the same time when the session is played again,
    whatever the speed; at normal speed it is the PC's clock."""

    def __init__(self, base):
        self.base, self.frames, self.calls = float(base), 0, 0

    def time(self):
        self.calls += 1
        return self.base + self.frames / games.GB_FPS


# --- the hour a libretro core asks for -----------------------------------------------------------------------
# A core loaded in this process reads the PC's clock through the C library (`_time64`, imported from msvcrt.dll).
# Its import table is patched once it is loaded: that entry points to a function of ours, which answers with the
# console's clock (FrameClock). So a GBA cartridge clock (Ruby / Sapphire / Emerald) follows the session's hour
# and the frames emulated, and tells the same time when the session is played again.
_CORE_CLOCK = [None]  # the FrameClock of the emulator running now (one core of a kind per process)
_TIME64 = ctypes.CFUNCTYPE(ctypes.c_int64, ctypes.POINTER(ctypes.c_int64))


def _core_time(dest):
    clock = _CORE_CLOCK[0]
    t = int(clock.time() if clock else time.time())
    if dest:
        dest[0] = t
    return t


_core_time_c = _TIME64(_core_time)  # (kept for the life of the process: the core holds its address)
_HOOKED = set()


def hook_import(base, dll, func, target):
    """Replaces the address of `func` (imported from `dll`) in the import table of the module loaded at `base`
    (a 64-bit PE image). True when the entry was found."""
    def u32(a):
        return ctypes.c_uint32.from_address(a).value

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.VirtualProtect.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    opt = base + u32(base + 0x3C) + 24  # the optional header
    if ctypes.c_uint16.from_address(opt).value != 0x20B:  # not PE32+
        return False
    d = base + u32(opt + 112 + 8)  # data directory 1: the import descriptors (20 bytes each)
    while u32(d + 12):
        if ctypes.string_at(base + u32(d + 12)).lower() == dll.lower().encode():
            names, slots = base + (u32(d) or u32(d + 16)), base + u32(d + 16)
            hooked = _hook_thunk(k32, base, names, slots, func, target)
            if hooked is not None:
                return hooked
        d += 20
    return False


def _hook_thunk(k32, base, names, slots, func, target):
    """hook_import, one import descriptor (its name and address tables): True when `func`'s slot now holds
    `target`, False when the slot could not be made writable, None when this descriptor does not import `func`."""
    i = 0
    while True:
        v = ctypes.c_uint64.from_address(names + 8 * i).value
        if not v:
            return None
        if not v >> 63 and ctypes.string_at(base + v + 2) == func.encode():  # (by name, after a 2-byte hint)
            slot, old = slots + 8 * i, ctypes.c_uint32()
            if not k32.VirtualProtect(slot, 8, 4, ctypes.byref(old)):  # PAGE_READWRITE
                return False
            ctypes.c_uint64.from_address(slot).value = target
            k32.VirtualProtect(slot, 8, old.value, ctypes.byref(old))
            return True
        i += 1


def hook_core_time(core_path, clock):
    """The core at `core_path` (loaded here if it is not yet) asks `clock` the time from now on."""
    _CORE_CLOCK[0] = clock
    key = str(core_path).lower()
    if key in _HOOKED:
        return True
    base = ctypes.WinDLL(str(core_path))._handle  # (the same module the session loads: one more reference)
    ok = hook_import(base, "msvcrt.dll", "_time64", ctypes.cast(_core_time_c, ctypes.c_void_p).value)
    if ok:
        _HOOKED.add(key)
    return ok


class PyBoyEmu:
    buttons = GB_BUTTONS

    def __init__(self, name, window=False, rom=None, clock=None):
        from pyboy import PyBoy
        import pyboy.core.cartridge.rtc as rtc
        # PyBoy's cartridge clock asks `time.time()`: it gets the console's clock instead
        self.clock = FrameClock(clock or time.time())
        rtc.time = self.clock
        self.rom = Path(rom or games.rom_path(name))
        self.battery = Path(str(self.rom) + ".ram")
        # sound is always emulated (it is set at start), played only when the dashboard turns it on
        self.pyboy = PyBoy(str(self.rom), window="SDL2" if window else "null", sound_emulated=True)
        self.pyboy.set_emulation_speed(0)
        self.width, self.height = 160, 144
        self.sample_rate = self.pyboy.sound.sample_rate

    def tick(self, n=1):
        """Returns False when a PyBoy window was closed."""
        alive = True
        for _ in range(n):
            self.clock.frames += 1
            alive = self.pyboy.tick() and alive
        return alive

    def press(self, b):
        self.pyboy.button_press(b)

    def release(self, b):
        self.pyboy.button_release(b)

    def frame(self):
        return self.pyboy.screen.ndarray[:, :, :3]

    def audio(self):
        """Sound of the last frame: int16 stereo (PyBoy gives signed 8-bit)."""
        return self.pyboy.sound.ndarray.astype(np.int16) * 256

    def read(self, addr, n=1):
        return bytes(self.pyboy.memory[addr:addr + n])

    def save_state(self, path):
        with open(path, "wb") as f:
            self.pyboy.save_state(f)

    def load_state(self, path):
        self.load_bytes(Path(path).read_bytes())

    def load_bytes(self, data):
        self.pyboy.load_state(io.BytesIO(self.revive_sound(data)))

    def revive_sound(self, data):
        """States saved while sound was not emulated keep the APU frozen (sample targets at 2^31, power
        off): once loaded, no sample is ever produced. Restart its clocks from the saved cycle count.
        Sound block of a PyBoy state: head u64, samples/frame u64, cycles/sample f64, buffer,
        speed_shift u8, cycles_target f64, cycles_target_512Hz f64, cycles_to_interrupt u64, cycles u64,
        last_cycles u64, div_apu_counter u64, div_apu u64, poweron_after_div u8, poweron u8, ..."""
        cps = 4194304 / self.sample_rate
        i = data.find(struct.pack("<d", cps))
        if i < 16:
            return data
        spf = struct.unpack_from("<Q", data, i - 8)[0]
        j = i + 8 + (spf + 1) * 2 + 1
        target, target_512 = struct.unpack_from("<dd", data, j)
        if target < 2 ** 31 or spf > 4096:
            return data
        cycles = struct.unpack_from("<Q", data, j + 24)[0]
        out = bytearray(data)
        struct.pack_into("<ddQ", out, j, cycles + cps, cycles + 8192.0, int(cycles + cps) + 1)
        out[j + 57] = 1  # poweron
        return bytes(out)

    def reset(self):
        """The console switched off and on now: the cartridge keeps its battery RAM exactly as it is at this frame
        (a save half written included) and its clock; everything else starts again from power on. Two throwaway
        PyBoy of the same ROM, fed and read through memory files (never rom/<name>.ram): one takes the current
        state and hands out the cartridge's RAM and clock as PyBoy writes them at power off, the other boots with
        them; its power-on state is loaded here (same PyBoy object: the readers keep their memory view)."""
        from pyboy import PyBoy
        now = io.BytesIO()
        self.pyboy.save_state(now)
        # (blank RAM and clock files: the state loaded right after replaces them)
        off = PyBoy(str(self.rom), window="null", sound_emulated=True, ram_file=io.BytesIO(bytes(0x20000)),
                    rtc_file=io.BytesIO(bytes(64)))
        off.load_state(io.BytesIO(now.getvalue()))
        ram, rtc = io.BytesIO(), io.BytesIO()
        off.stop(save=True, ram_file=ram, rtc_file=rtc)
        on = PyBoy(str(self.rom), window="null", sound_emulated=True, ram_file=io.BytesIO(ram.getvalue()),
                   rtc_file=io.BytesIO(rtc.getvalue()) if rtc.getvalue() else None)
        boot = io.BytesIO()
        on.save_state(boot)
        on.stop(save=False)
        self.load_bytes(boot.getvalue())

    def stop(self, save=True):
        self.pyboy.stop(save=save)  # writes the battery save (rom/<name>.ram)


class MgbaEmu:
    buttons = GBA_BUTTONS
    CORE = games.ROOT / "cores" / "mgba_libretro.dll"

    def __init__(self, name, window=False, rom=None, clock=None):
        from libretro import SessionBuilder
        from libretro.api.input import JoypadState
        from libretro.drivers import ArrayAudioDriver, ArrayVideoDriver, IterableInputDriver
        # the cartridge clock (Gen 3) asks the C library the time: it gets the console's clock instead
        self.clock = FrameClock(clock or time.time())
        self.clock_hooked = hook_core_time(self.CORE, self.clock)
        self.held = set()
        held, joypad = self.held, JoypadState

        def inputs():
            while True:
                yield joypad(**{b: True for b in held})

        self.rom = Path(rom or games.rom_path(name))
        self.sav = self.battery = self.rom.with_suffix(".sav")
        self.sound = ArrayAudioDriver()  # the samples are taken (and the buffer emptied) every frame
        builder = (SessionBuilder.defaults(str(self.CORE)).with_content(str(self.rom))
                   .with_video(ArrayVideoDriver()).with_input(IterableInputDriver(inputs))
                   .with_audio(self.sound)
                   .with_log(None))  # the core's log lines would end up in the server's stdout
        self.session = builder.build()
        self.session.__enter__()
        self.core = self.session.core
        self.width, self.height = 240, 160
        self.session.run()  # the core publishes its memory map during the first frame
        # memory regions: (start, end, numpy view) from the core's memory map
        self.regions = []
        mm = self.session.memory_maps
        for i in range(mm.num_descriptors if mm else 0):
            d = mm.descriptors[i]
            if d.ptr and d.len:
                buf = (ctypes.c_ubyte * d.len).from_address(d.ptr + d.offset)
                self.regions.append((d.start, d.start + d.len, np.frombuffer(buf, np.uint8)))
        self.sram = self.core.get_memory(0)  # RETRO_MEMORY_SAVE_RAM: the cartridge battery save
        if self.sram is not None and self.sav.exists():
            data = self.sav.read_bytes()[:len(self.sram)]
            self.sram[:len(data)] = data
            self.core.reset()
        self._frame = np.zeros((160, 240, 3), np.uint8)

    def tick(self, n=1):
        clock = getattr(self, "clock", None)  # (the DS has its own: an emulated clock set at start)
        for _ in range(n):
            if clock:
                clock.frames += 1
            self.session.run()
        return True

    def press(self, b):
        self.held.add(b)

    def release(self, b):
        self.held.discard(b)

    def frame(self):
        # ArrayVideoDriver.screenshot() converts pixel by pixel in Python (13 ms): read the raw
        # framebuffer it keeps instead. mGBA's libretro core sends RGB565 rows of `pitch` bytes.
        drv = self.session.video
        raw, w, h, pitch = drv._frame, drv._last_width, drv._last_height, drv._last_pitch
        if raw is None or not w:
            return self._frame
        if int(drv.pixel_format) == 2:  # RGB565
            v = np.frombuffer(raw, np.uint16)[:pitch * h // 2].reshape(h, pitch // 2)[:, :w]
            out = np.empty((h, w, 3), np.uint8)
            out[:, :, 0] = (v >> 11) * 255 // 31
            out[:, :, 1] = ((v >> 5) & 63) * 255 // 63
            out[:, :, 2] = (v & 31) * 255 // 31
            self._frame = out
        else:  # XRGB8888 little-endian: bytes B, G, R, X
            px = np.frombuffer(raw, np.uint8)[:pitch * h].reshape(h, pitch)[:, :w * 4].reshape(h, w, 4)
            self._frame = px[:, :, 2::-1]
        return self._frame

    @property
    def sample_rate(self):
        info = self.sound.system_av_info
        return int(info.timing.sample_rate) if info else 32768

    def audio(self):
        """Sound of the last frame (int16 stereo); empties the driver's buffer, which otherwise grows."""
        buf = self.sound.buffer
        if not buf:
            return None
        out = np.frombuffer(buf, np.int16).reshape(-1, 2).copy()
        del buf[:]
        return out

    def _region(self, addr):
        for start, end, view in self.regions:
            if start <= addr < end:
                return start, view
        raise ValueError(f"address {addr:#010x} is not mapped")

    def read(self, addr, n=1):
        start, view = self._region(addr)
        return view[addr - start:addr - start + n].tobytes()

    def save_state(self, path):
        buf = bytearray(self.core.serialize_size())
        if not self.core.serialize(buf):
            raise RuntimeError("mGBA could not save its state")
        Path(path).write_bytes(bytes(buf))

    def load_state(self, path):
        self.load_bytes(Path(path).read_bytes())

    def load_bytes(self, data):
        if not self.core.unserialize(data):
            raise RuntimeError("mGBA could not load the state")

    def stop(self, save=True):
        if save and self.sram is not None:
            self.sav.write_bytes(bytes(self.sram))
        self.session.__exit__(None, None, None)


class NdsEmu(MgbaEmu):
    """Nintendo DS: the melonDS DS libretro core. One picture holds both screens, the top one over the bottom one
    (256x384); the bottom one takes the stylus: `touch(x, y)` in its own pixels (0..255, 0..191), `untouch()`."""
    buttons = NDS_BUTTONS
    CORE = games.ROOT / "cores" / "melondsds_libretro.dll"
    OPTIONS = {
        "melonds_network_mode": "disabled",          # no Wi-Fi emulation: the PC's network cards are left alone
        "melonds_mic_input": "silence",
        "melonds_show_cursor": "disabled",           # no cursor drawn on the picture where the stylus is
        "melonds_touch_mode": "touch",
        "melonds_number_of_screen_layouts": "1",
        "melonds_screen_layout1": "top-bottom",
        "melonds_firmware_username": "melonDS DS",   # (its default takes the Windows user's name)
        "melonds_threaded_renderer": "disabled",
        "melonds_show_unsupported_features": "disabled", "melonds_show_bios_warnings": "disabled",
        "melonds_show_current_layout": "disabled", "melonds_show_mic_state": "disabled",
        "melonds_show_camera_state": "disabled", "melonds_show_lid_state": "disabled",
        "melonds_show_sensor_reading": "disabled",
    }

    def __init__(self, name, window=False, rom=None, clock=None):
        from libretro import SessionBuilder
        from libretro.api.input import JoypadState
        from libretro.api.input.pointer import Pointer, PointerState
        from libretro.drivers import ArrayAudioDriver, ArrayVideoDriver, ExplicitPathDriver, IterableInputDriver
        from libretro.drivers.input.iterable import PortState
        self.held = set()
        self.pointer = None  # the stylus on the bottom screen, in libretro's coordinates; None = lifted
        me, joypad = self, JoypadState

        def inputs():
            while True:
                t = me.pointer
                yield PortState(joypad=joypad(**{b: True for b in me.held}),
                                pointer=PointerState(pointers=(Pointer(x=t[0], y=t[1], pressed=True),)) if t else PointerState())

        self.rom = Path(rom or games.rom_path(name))
        # the core's own folders (it writes nothing there: see the cartridge's save below)
        self.save_dir = (games.RUNTIME / "replay" / "save") if rom else games.ROOT / "states" / name / "battery"
        self.save_dir.mkdir(parents=True, exist_ok=True)
        # the cartridge's save: melonDS DS keeps it in the frontend's SAVE_RAM buffer and never writes a file of its
        # own (an in-game save lived only in the emulator's states). Our file: states/<game>/battery/cartridge.sav;
        # a replay (another copy of the ROM in runtime/replay) reads the recording's first one beside that copy
        self.sav = self.battery = self.rom.with_suffix(".sav") if rom else self.save_dir / "cartridge.sav"
        self.sound = ArrayAudioDriver()
        lang = {"F": "fr", "E": "en", "J": "ja"}.get(games.GAMES[name]["lang"], "auto")
        # the console's clock starts at the hour given (the session's, kept in the recording), not at "now" read
        # by the core a moment later: a replay boots at the same second
        t = time.localtime(clock or time.time())
        start = {"melonds_start_time_mode": "absolute",
                 **{f"melonds_start_time_absolute_{k}": str(v) for k, v in
                    (("year", t.tm_year), ("month", t.tm_mon), ("day", t.tm_mday), ("hour", t.tm_hour),
                     ("minute", t.tm_min), ("second", t.tm_sec))}}
        builder = (SessionBuilder.defaults(str(self.CORE)).with_content(str(self.rom))
                   .with_paths(ExplicitPathDriver(corepath=str(self.CORE), system=str(self.CORE.parent / "system"),
                                                  assets=str(self.save_dir), save=str(self.save_dir), playlist=str(self.save_dir)))
                   .with_options({**self.OPTIONS, **start, "melonds_firmware_language": lang})
                   .with_video(ArrayVideoDriver()).with_input(IterableInputDriver(inputs))
                   .with_audio(self.sound).with_log(None))
        self.session = builder.build()
        self.session.__enter__()
        self.core = self.session.core
        self.width, self.height = 256, 384
        # (before the first frame: the core installs the save it finds in the buffer then)
        self.sram = self.core.get_memory(0)
        if self.sram is not None and self.battery.exists():
            data = self.battery.read_bytes()[:len(self.sram)]
            self.sram[:len(data)] = data
        self.session.run()
        self.regions = []
        mm = self.session.memory_maps
        for i in range(mm.num_descriptors if mm else 0):
            d = mm.descriptors[i]
            if d.ptr and d.len:
                buf = (ctypes.c_ubyte * d.len).from_address(d.ptr + d.offset)
                self.regions.append((d.start, d.start + d.len, np.frombuffer(buf, np.uint8)))
        self._frame = np.zeros((384, 256, 3), np.uint8)

    def touch(self, x, y):
        """The stylus down on (or moved to) the bottom screen's pixel (x, y). Pointer coordinates span the whole
        picture (-0x7FFF..0x7FFF), of which the bottom screen is the lower half."""
        x, y = min(max(int(x), 0), 255), min(max(int(y), 0), 191)
        self.pointer = (round((x / 255 * 2 - 1) * 0x7FFF), round(((192 + y) / 383 * 2 - 1) * 0x7FFF))

    def untouch(self):
        self.pointer = None

    def stop(self, save=True):
        if save and self.sram is not None:   # (written whole, through a temporary file: never half a save)
            tmp = self.battery.with_suffix(".tmp")
            tmp.write_bytes(bytes(self.sram))
            os.replace(tmp, self.battery)
        self.session.__exit__(None, None, None)


def create(name, window=False, rom=None, clock=None):
    """rom: another copy of the game's ROM to run (a replay runs a copy, with the battery of the recording).
    clock: the hour (epoch) the console starts at; None = now."""
    kind = {"gba": MgbaEmu, "nds": NdsEmu}.get(games.GAMES[name]["platform"], PyBoyEmu)
    return kind(name, window, rom, clock)


class Bus:
    """Little-endian reads for the GBA readers (GB readers use PyBoy's memory directly)."""

    def __init__(self, emu):
        self.emu = emu

    def bytes(self, addr, n):
        return self.emu.read(addr, n)

    def u8(self, addr):
        return self.emu.read(addr, 1)[0]

    def u16(self, addr):
        return int.from_bytes(self.emu.read(addr, 2), "little")

    def u32(self, addr):
        return int.from_bytes(self.emu.read(addr, 4), "little")

    def s16(self, addr):
        return int.from_bytes(self.emu.read(addr, 2), "little", signed=True)
