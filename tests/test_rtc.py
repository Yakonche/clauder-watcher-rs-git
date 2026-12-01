"""The Game Boy cartridge clock in PyBoy's states (emu.settle_rtc / stamp_rtc): a state loaded at the same console
hour gives the same clock, whatever the PC's hour (a replay stays on the recorded game). Offline, no ROM.

python -m unittest test_rtc   (from src\\)"""
import unittest

from emu import RTC_BLOCK, RTC_CPS, RTC_NEVER, rtc_block, settle_rtc, stamp_rtc

SAVED = 1796159718.385807   # (the block of a real Crystal state: day 20, 23:17:17, saved at that hour)


def state(seconds=17, minutes=17, hours=23, day=20, cycles=1062167, saved=SAVED, halt=0, pad=200598):
    """Bytes like a PyBoy state: anything, then RTC.save_state's block, then anything."""
    elapsed = seconds + minutes * 60 + hours * 3600 + day * 86400 + cycles // RTC_CPS
    block = RTC_BLOCK.pack(saved - elapsed, halt, 0, seconds, minutes, hours, day & 0xFF, day >> 8, halt, 0, cycles,
                           saved)
    return bytes(range(256)) * (pad // 256) + b"\x41" * (pad % 256) + block + b"\x41\x00" * 50


def regs(data):
    at = rtc_block(data)
    _, halt, carry, s, m, h, dl, dh, _, _, cyc, saved = RTC_BLOCK.unpack_from(data, at)
    return (s, m, h, dl | dh << 8, carry, cyc), saved


class RtcTest(unittest.TestCase):
    def test_found(self):
        self.assertEqual(rtc_block(state()), 200598)
        self.assertIsNone(rtc_block(bytes(5000)))                # (Gen 1: no clock)
        self.assertIsNone(rtc_block(state()[:200598] + bytes(40)))

    def test_settle_advances_by_the_console_clock(self):
        # loaded 100.5 s after it was saved: 23:17:17 + 100 s and half a second of cycles
        data = settle_rtc(state(), SAVED + 100.5)
        r, saved = regs_settled(data)
        self.assertEqual(r[:4], (57, 18, 23, 20))
        self.assertEqual(r[5], 1062167 + RTC_CPS // 2)
        self.assertEqual(saved, RTC_NEVER)                      # (PyBoy's own load then adds nothing)
        # the same state loaded at the same console hour: the same clock, every time
        self.assertEqual(settle_rtc(state(), SAVED + 100.5), data)

    def test_day_rollover(self):
        r, _ = regs_settled(settle_rtc(state(seconds=59, minutes=59, hours=23, day=0x1FF, cycles=0), SAVED + 1))
        self.assertEqual(r, (0, 0, 0, 0, 1, 0))                 # day 511 + 1: day 0, the carry set
        r, _ = regs_settled(settle_rtc(state(cycles=0), SAVED + 3 * 86400 + 7200))   # (past an hour: quick way)
        self.assertEqual(r[:4], (17, 17, 1, 24))

    def test_halted_clock_stays(self):
        r, _ = regs_settled(settle_rtc(state(halt=1), SAVED + 5000))
        self.assertEqual(r[:4], (17, 17, 23, 20))

    def test_never_back(self):
        r, _ = regs_settled(settle_rtc(state(), SAVED - 50))
        self.assertEqual(r[:4], (17, 17, 23, 20))

    def test_stamp(self):
        data = stamp_rtc(state(), 1800000000.25)
        r, saved = regs(data)
        self.assertEqual(saved, 1800000000.25)
        self.assertEqual(r[:4], (17, 17, 23, 20))
        # (still PyBoy's block: timezero = saved - the registers' seconds)
        self.assertEqual(rtc_block(data), 200598)
        self.assertEqual(stamp_rtc(bytes(100), 5.0), bytes(100))


def regs_settled(data):
    """The registers of a settled block (its hours are RTC_NEVER: rtc_block does not take it)."""
    _, halt, carry, s, m, h, dl, dh, _, _, cyc, saved = RTC_BLOCK.unpack_from(data, 200598)
    return (s, m, h, dl | dh << 8, carry, cyc), saved


if __name__ == "__main__":
    unittest.main()
