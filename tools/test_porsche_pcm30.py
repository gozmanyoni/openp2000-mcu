# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Yoni Gozman
"""The tests of platforms/porsche-pcm30, run by test_image.py.

QEMU's board has no CAN controller. The one register of it that our code reads, which filter
banks are on, is played by a word of RAM: the address in the code is changed for that, and
nothing else. What the vendor's code does with a key or a filter is not run, only what it is told.
"""

from __future__ import annotations

import random
import struct

import test_image
from test_image import FORMAT, GROUP, RAM, Failure, asked, expect, on, passed_on, serial

BANKS_ON = 0x4000661C
BANKS = RAM + 0x9000                                # in its place
VENDORS = 0x1F                                      # the banks the vendor uses
WHEEL = 0x512
SWITCH, ACCEPT, BACK, END = 1, 2, 4, 8              # the wheel's first byte
UP, DOWN, PUSH = 4, 6, 1                            # its third byte
KEY_UP, KEY_DOWN, KEY_PUSH, KEY_BACK = 0x06, 0x07, 0x0C, 0x0D      # as the vendor's code numbers them
HOLD = 0x80


class Mcu(test_image.Mcu):
    def __init__(self, board, profile):
        self.keys: list[int] = []
        self.filters: list[tuple] = []
        base, size = int(profile["code_at"], 16), 0x800
        code = board.read(base, size)
        if code.count(struct.pack("<I", BANKS_ON)) != 1:
            raise Failure("the address of the filter banks is not in the code once")
        board.write(base + code.index(struct.pack("<I", BANKS_ON)), struct.pack("<I", BANKS))
        board.write(BANKS, struct.pack("<I", VENDORS))
        self.variant(board, profile, 2)
        super().__init__(board, profile)
        self.at_rest()

    @staticmethod
    def variant(board, profile, n: int) -> None:
        board.write(int(profile["test"]["variant"], 16), bytes([n]))

    def ours(self, on: bool) -> None:
        self.board.write(self.at["picture"], bytes([on]))

    def vendor(self, pc: int, r: list[int]) -> bool:
        if pc == self.at["key"]:
            self.keys.append(r[0] & 255)
        elif pc == self.at["filter"]:
            f = struct.unpack("<5H4B", self.board.read(r[0], 14))
            self.filters.append(f)
            banks, = struct.unpack("<I", self.board.read(BANKS, 4))
            self.board.write(BANKS, struct.pack("<I", banks | 1 << f[5] if f[8] else banks & ~(1 << f[5])))
        else:
            return False
        return True

    def banks(self) -> int:
        return struct.unpack("<I", self.board.read(BANKS, 4))[0]

    def can(self, ident: int, data: bytes, **more) -> None:
        super().can(ident, data, **more)
        if ident == WHEEL and data and not more.get("extended"):       # the vendor's code keeps the first byte
            self.board.write(self.at["wheel"], (more.get("shown") or data)[:1])

    def wheel(self, buttons: int, knob: int = 0, shown: int | None = None) -> None:
        """shown: the buttons the vendor's code gets, if not the same."""
        self.can(WHEEL, bytes([buttons, 0, knob, 0]), shown=None if shown is None else bytes([shown, 0, knob, 0]))

    def at_rest(self) -> None:
        self.wheel(0)
        self.keys.clear()

    def tick(self, n: int = 1) -> list[bytes]:
        before = len(self.sent)
        for _ in range(n):
            self.call("every 100 ms", ())
        return self.sent[before:]

    def told(self, n: int = 3) -> list[int]:
        """The wheel's first byte in each 16/42 of n tenths of a second."""
        return [data[0] for key, _, data in passed_on(self.tick(n)) if key == WHEEL]

    def hold(self, *buttons: int, seconds: int = 10) -> None:
        self.command(GROUP, 0xC2, rules(*buttons))
        self.command(GROUP, 0xC3, on(seconds))

    def listen(self, *slots: tuple) -> None:
        self.command(GROUP, 0xC1, asked(*(slots or ((WHEEL, 1),))))
        self.command(GROUP, 0xC0, on())
        self.at_rest()
        self.tick(3)


def rules(*buttons: int, **more) -> bytes:
    return asked(*((WHEEL, HOLD, b, 0) for b in buttons), **more)


test_says_what_it_can = test_image.test_says_what_it_can
test_silent_until_asked = test_image.test_silent_until_asked


def test_passes_on_what_was_asked_for(m: Mcu) -> None:
    ids = [0x120 + i for i in range(32)]
    for first in range(0, 32, 7):
        m.command(GROUP, 0xC1, asked(*((i, 1) for i in ids[first:first + 7]), first=first, total=32))
    m.command(GROUP, 0xC0, on())
    for i in ids:
        m.can(i, bytes([i & 255] * 8))
    m.can(0x120, b"\xee" * 8, extended=True)
    m.can(0x120, b"\xee" * 8, remote=True)
    m.can(0x111, b"\xee" * 8)
    expect("all 32, each once", sorted(passed_on(m.tick(10))), [(i, 0, bytes([i & 255] * 8)) for i in ids])
    m.can(0x120, b"\1")
    m.busy(True)
    expect("never waits for the serial line", m.tick(3), [])
    m.busy(False)
    expect("and tells it then", passed_on(m.tick(1)), [(0x120, 0, b"\1")])


def test_drops_a_list_that_is_not_right(m: Mcu) -> None:
    m.listen((0x111, 1))
    for payload in (asked((0x222, 1), total=33), asked((0x800, 1)), asked((1 << 29 | 0x222, 1)), asked((1 << 31 | 0x222, 1)),
                    asked((0x222, 1))[:-1], b"\1" + asked((0x222, 1))[1:], b"\2", b""):
        m.command(GROUP, 0xC1, payload)
    m.can(0x222, b"\2")
    m.can(0x111, b"\1")
    expect("the list before stays", passed_on(m.tick(3)), [(0x111, 0, b"\1")])


def test_filter_is_the_vendors_again(m: Mcu) -> None:
    m.tick(3)
    m.command(GROUP, 0xC1, asked((0x111, 1), (0x222, 1)))
    m.tick(2)
    expect("a list alone lets nothing in", m.banks(), VENDORS)
    m.filters.clear()
    m.command(GROUP, 0xC0, on(1))
    m.tick()
    expect("one bank, the vendor's as they were", m.banks(), VENDORS | 1 << 5)
    expect("every 11 bit id, no 29 bit id and no request", m.filters, [(0, 0, 0, 6, 0, 5, 0, 1, 1)])
    m.filters.clear()
    m.tick(5)
    expect("set once", m.filters, [])
    m.board.write(BANKS, struct.pack("<I", VENDORS))
    m.tick()
    expect("set again after the vendor cleared all", m.banks(), VENDORS | 1 << 5)
    m.tick(10)
    expect("the vendor's when the time is over", m.banks(), VENDORS)
    expect("never a bank of the vendor's", {f[5] for f in m.filters}, {5})


def test_other_cars_keep_their_filter(m: Mcu) -> None:
    for n in (0, 1):
        m.variant(m.board, m.profile, n)
        m.listen((0x111, 1))
        expect(f"variant {n}", (m.filters, m.banks()), ([], VENDORS))


def test_holds_buttons_back(m: Mcu) -> None:
    m.wheel(SWITCH)                                 # not asked for: as with the vendor's application
    m.listen()
    m.hold(SWITCH, ACCEPT, END)
    for button in (SWITCH, ACCEPT, END):
        m.wheel(button, shown=0)
        expect(f"{button}: Linux gets it", m.told(), [button])
        m.wheel(0)
        expect(f"{button}: and its end", m.told(), [0])
    m.hold(ACCEPT)
    m.wheel(SWITCH)
    m.wheel(SWITCH | ACCEPT, shown=SWITCH)
    m.wheel(0)
    m.ready(False)
    m.wheel(ACCEPT)                                 # nobody there to act on it


def test_while_the_pcm_is_shown(m: Mcu) -> None:
    m.listen()
    m.ours(False)
    m.wheel(SWITCH)
    expect("without 16/C3 Linux gets it", m.told(), [SWITCH])
    m.at_rest()
    m.tick(3)
    m.hold(SWITCH, ACCEPT)
    m.wheel(SWITCH, shown=0)
    expect("with it, not", m.told(), [0])
    m.ours(True)
    m.wheel(SWITCH, shown=0)
    expect("nor when the screen changes meanwhile", m.told(), [0])
    m.wheel(0)
    m.ours(False)
    m.wheel(ACCEPT)
    expect("the phone's buttons stay the vendor's", m.told(), [0])


def test_a_press_is_never_cut_in_two(m: Mcu) -> None:
    m.wheel(SWITCH)
    m.hold(SWITCH)
    m.wheel(SWITCH)
    m.wheel(0)
    m.hold(SWITCH, seconds=1)
    m.wheel(SWITCH, shown=0)
    m.tick(12)
    m.wheel(SWITCH, shown=0)
    m.wheel(0)
    m.wheel(SWITCH)                                 # the time is over: the vendor's again


def test_ends_by_itself(m: Mcu) -> None:
    m.hold(SWITCH)
    m.command(GROUP, 0xC3, on(11))                  # more than allowed: dropped
    m.tick(99)
    m.wheel(SWITCH, shown=0)
    m.wheel(0)
    m.tick(1)
    m.wheel(SWITCH)
    m.wheel(0)
    m.hold(SWITCH)
    m.command(GROUP, 0xC3, on(0))
    m.wheel(SWITCH)


def test_drops_rules_that_are_not_right(m: Mcu) -> None:
    m.hold(SWITCH)
    for payload in (rules(BACK), rules(ACCEPT, SWITCH | BACK), rules(0), asked((0x511, HOLD, ACCEPT, 0)), asked((WHEEL, HOLD | 1, ACCEPT, 0)),
                    asked((WHEEL, 0, ACCEPT, 0)), asked((WHEEL, HOLD, ACCEPT, ACCEPT)), rules(ACCEPT, total=9), rules(ACCEPT)[:-1]):
        m.command(GROUP, 0xC2, payload)
    m.command(GROUP, 0xC2, rules(ACCEPT, total=2))  # the rest of the list never comes
    m.wheel(SWITCH, shown=0)
    m.wheel(0)
    m.wheel(ACCEPT)
    m.wheel(0)
    m.command(GROUP, 0xC2, rules(END, first=1))
    m.wheel(ACCEPT, shown=0)
    m.wheel(END, shown=0)
    m.wheel(SWITCH)


def test_back_and_knob_are_keys(m: Mcu) -> None:
    def keys(*messages: tuple) -> list[int]:
        for message in messages:
            m.wheel(*message)
        got = m.keys[:]
        m.at_rest()
        return got
    expect("Back, once", keys((BACK,), (BACK,), (0,)), [KEY_BACK])
    expect("up", keys((0, UP), (0, UP)), [KEY_UP])
    expect("down", keys((0, DOWN)), [KEY_DOWN])
    expect("pressed", keys((0, PUSH)), [KEY_PUSH])
    expect("two steps", keys((0, 0x08), (0, 0), (0, 0x0E)), [KEY_UP] * 2 + [KEY_DOWN] * 2)
    expect("the other buttons are none", keys((SWITCH,), (ACCEPT,), (END,)), [])
    m.ours(False)
    expect("the PCM is shown", keys((BACK,), (0, UP)), [])
    m.ours(True)
    m.ready(False)
    expect("Linux is not ready", keys((BACK,), (0, UP)), [])


def test_no_press_is_lost(m: Mcu) -> None:
    """Each change of the first byte is told in order, one in each 16/42, however short a press is."""
    def tap(n: int = 1) -> None:
        for _ in range(n):
            m.wheel(SWITCH, shown=0)
            m.wheel(0)
    m.listen()
    m.hold(SWITCH)
    tap()
    expect("one tap", m.told(), [SWITCH, 0])
    m.busy(True)
    tap(2)
    m.tick(3)
    m.busy(False)
    expect("two while the serial line is busy", m.told(5), [SWITCH, 0, SWITCH, 0])
    tap(20)
    m.wheel(SWITCH, shown=0)
    expect("more than there is room for: the last state is right", m.told(20)[-1], SWITCH)
    m.wheel(0)
    m.tick(3)
    m.command(GROUP, 0xC0, on(0))
    tap()
    m.tick()
    m.command(GROUP, 0xC0, on())
    m.wheel(0)
    expect("nothing from the time when nobody asked", SWITCH in m.told(), False)


def test_old_presses_are_not_told(m: Mcu) -> None:
    """What the wheel did before Linux asked for 512 is not told later. The same list again loses nothing."""
    other, both = ((0x211, 1),), ((0x211, 1), (WHEEL, 1))

    def taps(*buttons: int) -> None:
        for b in buttons:
            m.wheel(b)
            m.wheel(0)

    def ask(slots: tuple) -> None:                  # two entries in a frame, as OpenP2000 sends them
        for first in range(0, max(1, len(slots)), 2):
            m.command(GROUP, 0xC1, asked(*slots[first:first + 2], first=first, total=len(slots)))
    m.listen(*other)
    for what, before, after in (("not asked for yet", other, both), ("taken off the end and back", other, both), ("an empty list between", (), both),
                                ("in the second frame", other, (*other, (0x304, 1), (WHEEL, 1))), ("the same once more", other, (*other, (0x304, 1), (WHEEL, 1)))):
        ask(before)
        taps(ACCEPT, END, SWITCH)
        m.tick(10)
        ask(after)
        m.wheel(0)
        expect(what, set(m.told(20)), {0})
    m.listen(*both)
    m.busy(True)
    taps(ACCEPT, ACCEPT)
    ask(both)
    m.busy(False)
    expect("the same list again", m.told(6), [ACCEPT, 0, ACCEPT, 0])
    m.busy(True)
    taps(ACCEPT)
    m.wheel(END)
    ask(((0x304, 1), (WHEEL, 1)))
    m.busy(False)
    expect("another list: the last state is right", m.told(6)[-1:], [END])


def test_random_traffic(m: Mcu) -> None:
    """Anything goes in: well-formed frames come out, and nothing but our own state is written."""
    rnd = random.Random(1)
    wheel = m.at["wheel"] - RAM - 0x20
    size, told = m.at["stack_top"] - 0x400 - RAM - 0x20, 0
    before = m.board.read(RAM + 0x20, size)
    for _ in range(1500):
        kind = rnd.randrange(8)
        if kind < 4:                                # not the wheel: what the vendor gets of it is for the tests above
            m.can(rnd.choice((0x111, 0x211, 0x304, 0x7FF, 0)), rnd.randbytes(rnd.randrange(9)), extended=rnd.random() < .1, remote=rnd.random() < .1)
        elif kind == 4:
            m.wheel(0, rnd.randrange(16))
        elif kind == 5:
            frame = bytearray(serial(GROUP, rnd.choice((0xC0, 0xC1, 0xC2, 0xC3, 0xC4)), bytes([rnd.choice((FORMAT, FORMAT, 1))]) + rnd.randbytes(rnd.randrange(56))))
            damaged = rnd.random() < .5
            if damaged:
                frame[-2] ^= 1 + rnd.randrange(255)
            m.raw(bytes(frame), not damaged and frame[3] != 0xC4)
        elif kind == 6:
            total = rnd.randrange(m.profile["test"]["slots"] + 1)
            first = rnd.randrange(total + 1)
            m.command(GROUP, 0xC1, asked(*((rnd.choice((0x111, 0x211, 0x304, WHEEL)), rnd.randrange(4), rnd.choice((0, 0, 15)), rnd.randrange(16))
                                           for _ in range(min(7, total - first))), first=first, total=total))
            m.command(GROUP, 0xC0, on(rnd.randrange(1, 60)))
        else:
            told += len(passed_on(m.tick(rnd.randrange(1, 4))))
    after = m.board.read(RAM + 0x20, size)
    expect("the vendor's RAM", after[:wheel] + after[wheel + 1:] == before[:wheel] + before[wheel + 1:], True)
    expect("behind our state", m.board.read(m.at["state"] + 0x400, 0x400) == b"\xa5" * 0x400, True)
    expect("messages were passed on", told > 50, True)
