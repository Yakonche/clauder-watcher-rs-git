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


# --- the Game Boy cartridge clock (Gold / Silver / Crystal's MBC3) in PyBoy's states --------------------------------
# PyBoy's RTC is compiled (rtc.pxd: `from cpython cimport time`): it reads the PC's clock in C, so nothing can hand it
# the console's clock (FrameClock). Between two loads it counts CPU cycles (the same on every replay), but a state
# load advances it by the PC's time since the state was saved: a replay loaded its states later than the recording,
# its clock was some seconds off, and the game went another way (2026-12-01: a Crystal replay drifted after ~80 s;
# hRTCSeconds / hSeconds differed from the first frame). So the clock block of every state is rewritten:
# - saved (stamp_rtc): the hour it was saved at is the console's (FrameClock), not the PC's;
# - loaded (settle_rtc): the advance since that hour is done here with the console's clock, the very computation of
#   PyBoy's RTC.load_state (state version >= 21), and PyBoy is told the state was saved in the far future (it then
#   advances nothing; its `max(0, now - saved)`), so the same state loaded at the same frame gives the same clock.
# The block (RTC.save_state): f64 timezero (= saved - elapsed), u8 halt, u8 day carry, u8 seconds, minutes, hours,
# day low, day high, u8 halt, u8 day carry (again), u64 cycles (little endian), f64 saved. Found by its content.
RTC_CPS = 4194304                    # RTC_CYCLES_PER_SECOND: the CPU's clock
RTC_BLOCK = struct.Struct("<d9BQd")  # 8 + 9 + 8 + 8 = 33 bytes
RTC_NEVER = 1e300                    # "saved" in the far future: PyBoy's load advances by max(0, now - saved) = 0
RTC_EPOCHS = (1e8, 8e9)              # a saved hour (epoch seconds) lies within: 1973 - 2223
DOUBLE_EPOCH_TOP = b"\x41"           # the last byte of such a double (exponent 2^17 - 2^33)
SECONDS_PER_DAY = 86400


def _rtc_elapsed(seconds, minutes, hours, day_low, day_high, cycles):
    """The seconds the RTC registers count (RTC.save_state's `elapsed`; compiled, its cycles / CPS divides integers:
    0 below a second)."""
    return seconds + minutes * 60 + hours * 3600 + ((day_high & 1) << 8 | day_low) * SECONDS_PER_DAY + cycles // RTC_CPS


def rtc_block(data):
    """Offset of the cartridge clock block in a PyBoy state (as PyBoy saves it), or None (no clock: Gen 1, or not
    found). Signature: its saved hour within RTC_EPOCHS, halt and day carry written twice, registers in range, and
    timezero = saved - the registers' seconds (so timezero is an epoch too: its top byte is DOUBLE_EPOCH_TOP)."""
    mv = memoryview(data)
    i = data.find(DOUBLE_EPOCH_TOP, 7)
    while i != -1:
        at = i - 7
        if at + RTC_BLOCK.size <= len(data):
            tz, h1, c1, s, m, h, dl, dh, h2, c2, cyc, saved = RTC_BLOCK.unpack_from(mv, at)
            if h1 == h2 <= 1 and c1 == c2 <= 1 and s < 64 and m < 64 and h < 32 and dh <= 1 \
                    and RTC_EPOCHS[0] < saved < RTC_EPOCHS[1] \
                    and abs(saved - tz - _rtc_elapsed(s, m, h, dl, dh, cyc % RTC_CPS)) < 1e-3:
                return at
        i = data.find(DOUBLE_EPOCH_TOP, i + 1)
    return None


def _advance_seconds(regs, seconds):
    """RTC._advance_seconds on regs [seconds, minutes, hours, day_low, day_high, day_carry]."""
    s, m, h, dl, dh, carry = regs
    if seconds > 3600 and s < 60 and m < 60 and h < 24:   # (PyBoy's quick way past an hour)
        total = h * 3600 + m * 60 + s + seconds
        days, total = divmod(total, SECONDS_PER_DAY)
        h, m, s = total // 3600, (total // 60) % 60, total % 60
        day = ((dh & 1) << 8 | dl) + days
        if day > 0x1FF:
            carry, day = 1, day & 0x1FF
        return [s, m, h, day & 0xFF, (day >> 8) & 1, carry]
    while seconds:
        os_, om, oh = s, m, h
        s = 0 if s in (59, 0x3F) else s + 1
        if os_ == 59:
            m = 0 if m in (59, 0x3F) else m + 1
            if om == 59:
                h = 0 if h in (23, 0x1F) else h + 1
                if oh == 23:
                    day = ((dh & 1) << 8 | dl) + 1
                    if day > 0x1FF:
                        day, carry = 0, 1
                    dl, dh = day & 0xFF, (day >> 8) & 1
        seconds -= 1
    return [s, m, h, dl, dh, carry]


def settle_rtc(data, now):
    """The state `data` with its cartridge clock advanced to the console's hour `now` (as PyBoy's load would with
    the PC's) and its saved hour set to RTC_NEVER; unchanged without a clock block."""
    at = rtc_block(data)
    if at is None:
        return data
    tz, halt, carry, s, m, h, dl, dh, _, _, cyc, saved = RTC_BLOCK.unpack_from(data, at)
    cyc %= RTC_CPS
    regs = [s & 0x3F, m & 0x3F, h & 0x1F, dl, dh & 1, carry & 1]
    if not halt:
        elapsed = max(0.0, now - saved)
        whole = int(elapsed)
        cyc += int((elapsed - whole) * RTC_CPS)
        regs = _advance_seconds(regs, whole + cyc // RTC_CPS)
        cyc %= RTC_CPS
    s, m, h, dl, dh, carry = regs
    out = bytearray(data)
    RTC_BLOCK.pack_into(out, at, RTC_NEVER, halt & 1, carry, s, m, h, dl, dh, halt & 1, carry, cyc, RTC_NEVER)
    return bytes(out)


def stamp_rtc(data, now):
    """The state `data` as saved at the console's hour `now` (PyBoy wrote the PC's): saved = now, timezero = now -
    the registers' seconds; unchanged without a clock block."""
    at = rtc_block(data)
    if at is None:
        return data
    _, halt, carry, s, m, h, dl, dh, h2, c2, cyc, _ = RTC_BLOCK.unpack_from(data, at)
    out = bytearray(data)
    tz = now - _rtc_elapsed(s, m, h, dl, dh, cyc % RTC_CPS)
    RTC_BLOCK.pack_into(out, at, tz, halt, carry, s, m, h, dl, dh, h2, c2, cyc, now)
    return bytes(out)


class FrameClock:
    """The console's clock: the hour the session started at (a real one, written in the recording) plus the frames
    emulated since. The states' cartridge clock (Gen 2) is set with it (settle_rtc / stamp_rtc): the same when the
    session is played again, whatever the speed; at normal speed it is the PC's clock."""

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
        # (the cartridge clock follows it through the states: settle_rtc / stamp_rtc)
        self.clock = FrameClock(clock or time.time())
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

    def save_bytes(self):
        buf = io.BytesIO()
        self.pyboy.save_state(buf)
        return stamp_rtc(buf.getvalue(), self.clock.time())

    def save_state(self, path):
        Path(path).write_bytes(self.save_bytes())

    def fast(self, n):
        """n frames as fast as the PC goes (a replay's jump): only the last one is drawn. The cartridge clock is
        only read at a state's save or load (stamp_rtc, settle_rtc): its frames can be counted at once."""
        if n > 0:
            self.clock.frames += n
            self.pyboy.tick(n, True)

    def load_state(self, path):
        self.load_bytes(Path(path).read_bytes())

    def load_bytes(self, data):
        self.pyboy.load_state(io.BytesIO(settle_rtc(self.revive_sound(data), self.clock.time())))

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

    def save_bytes(self):
        buf = bytearray(self.core.serialize_size())
        if not self.core.serialize(buf):
            raise RuntimeError("mGBA could not save its state")
        return bytes(buf)

    def save_state(self, path):
        Path(path).write_bytes(self.save_bytes())

    def fast(self, n):
        """n frames as fast as the PC goes (a replay's jump): the sound made meanwhile is thrown away. The
        console's clock is counted frame by frame (the core may read it at any moment)."""
        clock = getattr(self, "clock", None)
        for i in range(n):
            if clock:
                clock.frames += 1
            self.session.run()
            if i % 600 == 599 and self.sound.buffer:
                del self.sound.buffer[:]
        if self.sound.buffer:
            del self.sound.buffer[:]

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

    def __init__(self, name, window=False, rom=None, clock=None, gl=False):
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
        # `gl`: the 3D graphics drawn by the graphics card, at `scale` times the console's size (the owner's
        # display setting); without it, or without a card that can, by the core itself. The same game either way:
        # the memory stays the same to the byte (checked on Platinum and White), so do the states and the replays
        self.gl, self.scale, self.count, self._read = self.open_gl() if gl else None, 1, 0, (-1, None)
        builder = (SessionBuilder.defaults(str(self.CORE)).with_content(str(self.rom))
                   .with_paths(ExplicitPathDriver(corepath=str(self.CORE), system=str(self.CORE.parent / "system"),
                                                  assets=str(self.save_dir), save=str(self.save_dir), playlist=str(self.save_dir)))
                   .with_options({**self.OPTIONS, **(self.GL_OPTIONS if self.gl else {}), **start,
                                  "melonds_firmware_language": lang})
                   .with_video(self.gl or ArrayVideoDriver()).with_input(IterableInputDriver(inputs))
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

    # "opengl", not "compute": the latter's memory drifts from the software renderer's, a replay would too
    GL_OPTIONS = {"melonds_render_mode": "opengl", "melonds_opengl_resolution": "3",
                  "melonds_opengl_better_polygons": "enabled", "melonds_opengl_filtering": "nearest"}

    @staticmethod
    def open_gl():
        """The video driver of the OpenGL renderer, or None (no such graphics card, or `"gl": false` in dev.json)."""
        if not games._CFG.get("gl", True):
            return None
        try:
            import gl_video
            return gl_video.GlVideo()
        except Exception as e:  # noqa: BLE001  (no OpenGL 3.3: the core draws by itself, at the console's size)
            print(f"gl: {e!r}", flush=True)
            return None

    def set_scale(self, n):
        """3D graphics at n times the console's size from the next frame on (1 = the console's own). The renderer
        itself never changes while the game runs: the core stops for good when it does."""
        n = min(max(int(n), 1), games.HD_MAX)
        if self.gl and n != self.scale:
            old, self.scale = self.drawn, n
            if self.drawn == old:
                return n
            opts = self.session.options
            opts._variables[b"melonds_opengl_resolution"] = str(self.drawn).encode()
            opts._variables_dirty = True
        return self.scale

    @property
    def drawn(self):
        """The size the graphics card really draws at: 3 for 1, the console's pixels being then its middle ones. The
        cracks between the pieces of a scenery are one pixel wide at any size and are filled (gl_video.CRACK): at 1
        a sprite's own one-pixel holes would be filled as well."""
        return 3 if self.scale == 1 else self.scale

    def tick(self, n=1):
        self.count += n
        return super().tick(n)

    def fast(self, n):
        self.count += n
        super().fast(n)

    def picture(self):
        """The two screens for the window: `scale` times 256x384."""
        px = self.raw()
        k = px.shape[1] // 256
        return px[k // 2::k, k // 2::k] if self.scale == 1 and k > 1 else px

    def raw(self):
        """The two screens as the graphics card drew them (`drawn` times 256x384), read once a frame."""
        if not self.gl:
            return super().frame()
        if self._read[0] != self.count:
            px = self.gl.read()
            if px is None:
                return self._frame
            self._read = (self.count, px)
        return self._read[1]

    def frame(self):
        """The two screens at the console's size, in the colours the core's own renderer gives (6 bits a channel,
        the two high ones repeated in the low ones): a pixel is the mean of the four in the middle of its square."""
        if not self.gl:
            return super().frame()
        px = self.raw()
        k = px.shape[1] // 256
        if k > 1:
            a, b = (k - 1) // 2, k // 2
            s = px[a::k, a::k].astype(np.uint16) + px[a::k, b::k] + px[b::k, a::k] + px[b::k, b::k]
            px = (s >> 2).astype(np.uint8)
        return px | (px >> 6)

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
        if self.gl:
            self.gl.leave()
        self.session.__exit__(None, None, None)
        if self.gl:
            self.gl.close()


def create(name, window=False, rom=None, clock=None, gl=False):
    """rom: another copy of the game's ROM to run (a replay runs a copy, with the battery of the recording).
    clock: the hour (epoch) the console starts at; None = now. gl: a DS's 3D graphics drawn by the graphics card, for
    the window that shows them (NdsEmu.set_scale)."""
    if gl and games.GAMES[name]["platform"] == "nds":
        return NdsEmu(name, window, rom, clock, gl=True)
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
