#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Yoni Gozman
"""Test a patched MCU package before it goes near a unit.

    python3 tools/test_image.py bmw-cic/v3.8 VENDOR_PACKAGE PATCHED_PACKAGE
    python3 tools/test_image.py bmw-cic/v3.8 --without-vendor-code

Add --untested for a package that patch.py made with --untested.

1. The files: only the calls and the version text differ from the vendor's
   application, and our code is behind it.
2. The code: QEMU (qemu-system-arm, a plain Cortex-M3 board) runs every patched
   call out of the patched package itself. Car messages and serial commands go
   in; what comes out is compared with docs/PROTOCOL.md. Wherever our code calls
   the vendor's, the test stops, checks what is handed over and returns.

Not covered, because the vendor's application is not started: the vendor's own
code, timing on the real chip, the boot loader and flashing. The second form
needs no vendor file: it runs our code alone, for development and CI.

The tests of the code are for a platform with a "test" part in its profile.json.
Without one only the files are compared, and the result is a failure. The tests here
are the CIC's; "tests" in that part names the file with those of another platform.

Needs Python 3.9 and QEMU (brew install qemu, apt install qemu-system-arm).
"""

from __future__ import annotations

import argparse
import importlib
import random
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import patch as mcu
from package import HEADER_SIZE, repack

GROUP = 0x16
FLASH, FLASH_END = 0x08000000, 0x08020000
RAM = 0x20000000
R11, SP, LR, PC, XPSR = 11, 13, 14, 15, 25


class Failure(Exception):
    pass


class Board:
    """A Cortex-M3 with the image in its flash, driven over QEMU's GDB port."""

    def __init__(self, image: bytes, base: int, qemu: str):
        self.dir = tempfile.TemporaryDirectory()
        path = Path(self.dir.name) / "image"
        path.write_bytes(image)
        listener = Path(self.dir.name) / "gdb"
        self.process = subprocess.Popen(
            [qemu, "-M", "netduino2", "-display", "none", "-monitor", "none", "-serial", "none", "-S",
             "-chardev", f"socket,id=gdb,path={listener},server=on,wait=off", "-gdb", "chardev:gdb",
             "-device", f"loader,file={path},addr={base:#x},force-raw=on"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(10)
        for _ in range(200):
            try:
                self.socket.connect(str(listener))
                break
            except OSError:
                if self.process.poll() is not None:
                    raise Failure("QEMU did not start: " + self.process.stderr.read().decode()) from None
                time.sleep(0.02)
        else:
            raise Failure("QEMU's GDB port did not open")
        self.buffer = b""
        self.ask("?")

    def close(self) -> None:
        self.socket.close()
        self.process.kill()
        self.process.wait()
        self.process.stderr.close()
        self.dir.cleanup()

    def ask(self, text: str) -> str:
        self.socket.sendall(b"$%s#%02x" % (text.encode(), sum(text.encode()) & 255))
        try:
            while True:
                start = self.buffer.find(b"$")
                end = self.buffer.find(b"#", start)
                if start >= 0 and 0 <= end <= len(self.buffer) - 3:
                    reply, self.buffer = self.buffer[start + 1:end], self.buffer[end + 3:]
                    self.socket.sendall(b"+")
                    return reply.decode()
                data = self.socket.recv(65536)
                if not data:
                    raise Failure("QEMU ended: the code crashed")
                self.buffer += data
        except TimeoutError:
            raise Failure("the code did not come back: it hangs or crashed") from None

    def do(self, text: str) -> None:
        if self.ask(text) != "OK":
            raise Failure(f"QEMU refused {text[:20]}")

    def read(self, at: int, size: int) -> bytes:
        return b"".join(bytes.fromhex(self.ask(f"m{at + o:x},{min(1024, size - o):x}")) for o in range(0, size, 1024))

    def write(self, at: int, data: bytes) -> None:
        for o in range(0, len(data), 1024):
            part = data[o:o + 1024]
            self.do(f"M{at + o:x},{len(part):x}:{part.hex()}")

    def register(self, n: int) -> int:
        return struct.unpack("<I", bytes.fromhex(self.ask(f"p{n:x}")))[0]

    def set_register(self, n: int, value: int) -> None:
        self.do(f"P{n:x}={struct.pack('<I', value).hex()}")

    def registers(self) -> list[int]:
        return list(struct.unpack("<16I", bytes.fromhex(self.ask("g"))[:64]))

    def stop_at(self, at: int) -> None:
        self.do(f"Z0,{at:x},2")

    def run(self) -> int:
        self.ask("c")
        return self.register(PC)


SHOW = "camera and picture"


class Mcu:
    """The patched calls, with the vendor's functions answered by the test."""

    def __init__(self, board: Board, profile: dict):
        self.board, self.profile = board, profile
        t = profile["test"]
        self.at = {k: mcu.number(v) for k, v in t.items() if str(v).startswith("0x")}
        self.calls = {c["what"]: mcu.number(c["at"]) for c in profile["calls"]}
        self.stock: dict[int, list[str]] = {}            # a function can be called from several places
        for c in profile["calls"]:
            self.stock.setdefault(mcu.number(c["stock"]), []).append(c["what"])
        self.sent: list[bytes] = []
        self.asked: list[tuple[int, bytes]] = []        # what went out on the car's bus
        self.mailbox = True
        routines = {self.at[k] for k in ("send", "xor", "can", "key", "filter") if k in self.at}
        for at in {*self.stock, *routines, *(a + 4 for a in self.calls.values())}:
            board.stop_at(at)
        # Above the stack top, far from the code's own state: what is handed to the code.
        self.box = RAM + 0x8000
        board.write(self.at["state"], b"\xa5" * 0x800)     # RAM is not empty after a restart
        self.ready(True)
        self.busy(False)
        self.ours(True)
        self.call("init", ())

    def ready(self, on: bool) -> None:
        self.board.write(self.at["ready"], bytes([on]))

    def busy(self, on: bool) -> None:
        self.board.write(self.at["tx_busy"], bytes([on]))

    def ours(self, on: bool) -> None:
        """Our picture is on the screen, or the car's."""
        self.board.write(self.at["picture"], struct.pack("<I", on << self.profile["test"]["picture_bit"]))

    def call(self, what: str, args: tuple[int, ...]) -> None:
        """One patched call. The vendor's function has to get the same arguments, once."""
        b, start, stack = self.board, self.calls[what], self.at["stack_top"] - 0x100
        for n in range(4, 12):
            b.set_register(n, 0x11111111 * n)
        for n in range(4):
            b.set_register(n, args[n] if n < len(args) else 0xDEAD0000 + n)
        b.set_register(SP, stack)
        b.set_register(XPSR, 1 << 24)
        b.set_register(PC, start)
        handed = stops = 0
        while (pc := b.run()) != start + 4:
            stops += 1
            if stops > 50:
                raise Failure(f"{what}: it goes round and round")
            r = b.registers()
            if pc in self.stock:
                if what not in self.stock[pc] or tuple(r[:len(args)]) != args:
                    raise Failure(f"{what}: the vendor's function gets something else")
                handed += 1
                if what == SHOW:
                    self.seen = b.read(self.at["view"], 1)[0]
            elif pc == self.at["send"]:
                head = b.read(r[0], 3)
                self.sent.append(head + b.read(r[0] + 3, head[2]))
                b.set_register(0, 1)
            elif pc == self.at.get("can"):
                ident, ext, ide, rtr, size = struct.unpack("<IIBBB", b.read(r[1], 11))
                if r[0] != 0x40006400 or what != "main loop" or (ext, ide, rtr, size) != (0, 0, 0, 8):
                    raise Failure(f"{what}: an odd message for the car")
                if self.mailbox:
                    self.asked.append((ident, b.read(r[1] + 11, 8)))
                b.set_register(0, 0 if self.mailbox else 4)
            elif pc == self.at["xor"]:
                x = 0
                for v in b.read(r[0], r[1]):
                    x ^= v
                b.set_register(0, x)
            elif not self.vendor(pc, r):
                raise Failure(f"{what}: stopped at {pc:#x}, a crash")
            b.set_register(PC, r[LR] & ~1)
        r = b.registers()
        if r[SP] != stack or any(r[n] != 0x11111111 * n for n in range(4, 12)):
            raise Failure(f"{what}: registers or stack not as before")
        ours = what == "serial command" and self.is_ours
        if handed != (0 if ours else 1):
            raise Failure(f"{what}: the vendor's function was called {handed} times")

    is_ours = False

    def vendor(self, pc: int, r: list[int]) -> bool:
        """Another function of the vendor's that a platform's code calls; False: there is none here."""
        return False

    def can(self, ident: int, data: bytes, cic: bool = False, extended: bool = False, remote: bool = False,
            shown: bytes | None = None) -> None:
        """A message; shown: what the vendor's code, and so the other bus, gets if not the same."""
        frame = struct.pack("<IIBBB", 0 if extended else ident, ident if extended else 0, extended, remote, len(data)) + data.ljust(8, b"\0") + b"\0"
        self.board.write(self.box, frame)
        self.call("CAN message from the CIC" if cic else "CAN message from the car", (self.box,))
        want = frame if shown is None else frame[:11] + shown.ljust(8, b"\0") + frame[19:]
        got = self.board.read(self.box, len(frame))
        if got != want:
            raise Failure(f"{ident:x} {data.hex()} reaches the vendor's code as {got[11:19].hex()}, expected {want[11:19].hex()}")

    def raw(self, frame: bytes, ours: bool) -> None:
        self.board.write(self.box, frame)
        self.is_ours = ours
        self.call("serial command", (self.box, len(frame)))
        if not ours and self.board.read(self.box, len(frame)) != frame:
            raise Failure("a serial command was changed on its way to the vendor's code")

    def command(self, group: int, cmd: int, payload: bytes, ours: bool = True) -> None:
        self.raw(serial(group, cmd, payload), ours)

    seen = 0                                              # the camera the vendor's code was shown last

    def camera(self, own: int, n: int = 1, gear: int = 0) -> int:
        """n tenths of a second with the vendor's own view; the camera on the screen then."""
        for _ in range(n):
            self.board.write(self.at["view"], bytes([own]))
            self.board.write(self.at["gear"], bytes([gear]))
            self.call(SHOW, ())
            if self.board.read(self.at["view"], 1)[0] != own:
                raise Failure("the vendor's own view was changed")
            self.tick()
        return self.seen

    def tick(self, n: int = 1) -> list[bytes]:
        """n tenths of a second of the main loop; what was sent meanwhile."""
        before = len(self.sent)
        for _ in range(n):
            for count in (49, 0):       # the vendor's 2 ms count, which goes round at 50
                self.board.write(self.at["tick"], bytes([count]))
                self.call("main loop", ())
        return self.sent[before:]


def serial(group: int, cmd: int, payload: bytes) -> bytes:
    frame = bytes([0xFA, 0, group, cmd, len(payload)]) + payload
    x = 0
    for v in frame:
        x ^= v
    return frame + bytes([x, 0xAF])


FORMAT = 2
CIC, EXTENDED = 1 << 29, 1 << 31


def asked(*slots: tuple, first: int = 0, total: int | None = None) -> bytes:
    """The payload of 16/C1; a slot is (key, interval in 0.1 s[, mask, value])."""
    return bytes([FORMAT, first + len(slots) if total is None else total, first]) + b"".join(
        struct.pack(">IBBB", *(*slot, 0, 0)[:4]) for slot in slots)


def on(seconds: int = 30) -> bytes:
    return bytes([FORMAT, seconds])


def passed_on(frames: list[bytes]) -> list[tuple[int, int, bytes]]:
    """What the 16/42 frames say: key, age in s, bytes."""
    out = []
    for f in frames:
        if f[1] != 0x42:
            continue
        expect("the format of 16/42", (f[0], f[3]), (GROUP, FORMAT))
        if len(f) > 60:
            raise Failure(f"a frame of {len(f) + 4} bytes: the vendor's send buffer has 64")
        at = 4
        while at < len(f):
            key, age, size = struct.unpack(">IBB", f[at:at + 6].ljust(6, b"\xff"))
            if size > 8 or at + 6 + size > len(f):
                raise Failure(f"16/42 is cut off: {f.hex()}")
            out.append((key, age, f[at + 6:at + 6 + size]))
            at += 6 + size
    return out


HIDE = 0x80
IDLE, SOURCE, RECIRC, LOUDER, VOICE = (bytes.fromhex(x) for x in ("c00c", "c04c", "c01c", "c80c", "c00d"))   # 1D6, from a public list
RULES = ((0x1D6, HIDE | 1, 0x40, 0), (0x1D6, 1, 0x10, 0), (0x1D6, HIDE | 0, 0x08, 0))      # hide source and louder, count recirculate


def rules(*entries: tuple, first: int = 0, total: int | None = None) -> bytes:
    """The payload of 16/C2; a rule is (key, byte and what to do, mask, at rest)."""
    return asked(*entries, first=first, total=total)


def presses(frames: list[bytes]) -> list[tuple[int, list[int]]]:
    """What the 16/43 frames say: which are down, how often each was pressed."""
    out = []
    for f in frames:
        if f[1] == 0x43:
            expect("the format of 16/43", (f[0], f[2], f[3], len(f)), (GROUP, 3 + f[4], FORMAT, 6 + f[4]))
            out.append((f[5], list(f[6:])))
    return out


CAR = {ident: bytes.fromhex(data) for ident, data in {     # what a car sends
    0x0AA: "0102032870170000", 0x0A8: "01800c0000000000", 0x1D0: "808a00cd00000000", 0x3B4: "acf3",
    0x330: "102701361b1b201a", 0x2CA: "7500", 0x31D: "00fe"}.items()}


def expect(what: str, got, want) -> None:
    if got != want:
        show = lambda v: [x.hex() if isinstance(x, bytes) else x for x in v] if isinstance(v, list) else v
        raise Failure(f"{what}: {show(got)}, expected {show(want)}")


def test_silent_until_asked(m: Mcu) -> None:
    for ident, data in CAR.items():
        m.can(ident, data)
    expect("without a request", m.tick(15), [])
    m.command(GROUP, 0xC1, asked(*((ident, 1) for ident in CAR)))
    for ident, data in CAR.items():
        m.can(ident, data)
    expect("with a list alone", m.tick(15), [])


def test_says_what_it_can(m: Mcu) -> None:
    m.command(0x13, 0x59, b"\2\0", ours=False)
    t = m.profile["test"]
    name = t["platform"].encode()
    want = bytes([GROUP, 0x41, 8 + len(name), FORMAT, t["minor"], *t["build"].to_bytes(2, "big"), t["slots"], t["buses"], *t["flags"].to_bytes(2, "big")]) + name
    expect("after 13/59", m.tick(3), [want])
    m.raw(serial(0x13, 0x59, b"\2\0")[:-2] + b"\0\xaf", ours=False)
    expect("after a damaged 13/59", m.tick(3), [])


def test_passes_on_what_was_asked_for(m: Mcu) -> None:
    m.command(GROUP, 0xC1, asked((0x31D, 1), (CIC | 0x34A, 1), (0x336, 1, 0x0F, 1), (0x2FC, 1), (EXTENDED | 0x12345678, 1), (0x700, 1)))
    m.command(GROUP, 0xC0, on())
    m.can(0x31D, b"\1\xfe")
    m.can(0x34A, b"\1" * 8)                         # the other bus
    m.can(0x336, bytes([0x10, 9, 9, 9]))            # another part of the list
    m.can(0x336, b"")
    m.can(0x2FC, b"\x81" * 7, extended=True)
    m.can(0x2FC, b"\x81" * 7, remote=True)
    m.can(0x123, b"\1" * 8)
    expect("only what was asked for", passed_on(m.tick(5)), [(0x31D, 0, b"\1\xfe")])
    m.can(0x34A, bytes(range(8)), cic=True)
    m.can(0x336, bytes([0x11, 164, 0]))
    m.can(0x12345678, b"\5" * 8, extended=True)
    m.can(0x700, b"")
    expect("the other bus, a part, a long id, no bytes", passed_on(m.tick(2)),
           [(CIC | 0x34A, 0, bytes(range(8))), (0x336, 0, bytes([0x11, 164, 0])), (EXTENDED | 0x12345678, 0, b"\5" * 8), (0x700, 0, b"")])


def test_keeps_to_the_interval(m: Mcu) -> None:
    m.command(GROUP, 0xC1, asked((0x0AA, 2), (0x1D0, 10), (0x0A8, 0)))
    m.command(GROUP, 0xC0, on())
    got = []
    for n in range(40):
        for ident in (0x0AA, 0x1D0, 0x0A8):
            m.can(ident, bytes([n]) * 8)
        got += [(n, *x) for x in passed_on(m.tick())]
    expect("how often each came in 4 s", [sum(x[1] == i for x in got) for i in (0x0AA, 0x1D0, 0x0A8)], [20, 4, 40])
    expect("always the latest", [x for x in got if x[3] != bytes([x[0]]) * 8], [])


def test_tells_the_age(m: Mcu) -> None:
    """What does not come any more is told again every 5 s, so a reader that starts late has it."""
    m.command(GROUP, 0xC1, asked((0x31D, 1)))
    m.command(GROUP, 0xC0, on())
    m.can(0x31D, b"\0\xfe")
    expect("once, and again with its age", passed_on(m.tick(120)), [(0x31D, 0, b"\0\xfe"), (0x31D, 5, b"\0\xfe"), (0x31D, 10, b"\0\xfe")])
    m.tick(120)
    for _ in range(21):
        m.command(GROUP, 0xC0, on(60))
        last = m.tick(120)
    expect("an age ends at 255 s", {x[1] for x in passed_on(last)}, {255})


def test_all_slots(m: Mcu) -> None:
    slots = m.profile["test"]["slots"]
    keys = [(0x100 + n) | (CIC if n % 3 == 0 else 0) for n in range(slots)]
    for first in range(0, slots, 7):
        m.command(GROUP, 0xC1, asked(*((k, 10) for k in keys[first:first + 7]), first=first, total=slots))
    m.command(GROUP, 0xC0, on())
    for turn in range(3):
        for n, key in enumerate(keys):
            m.can(key & 0x7FF, bytes([turn, n] * 4), cic=bool(key & CIC))
        frames = m.tick(10)
        expect("each of them once a second", sorted(passed_on(frames)), sorted((k, 0, bytes([turn, n] * 4)) for n, k in enumerate(keys)))
        expect("in as few frames as fit", len(frames), -(-slots // 4))


def test_another_list(m: Mcu) -> None:
    m.command(GROUP, 0xC1, asked((0x31D, 1), (0x2FC, 1)))
    m.command(GROUP, 0xC0, on())
    m.can(0x31D, b"\1\xfe")
    m.can(0x2FC, b"\x81")
    m.tick(2)
    m.command(GROUP, 0xC1, asked((0x31D, 20), (0x2FA, 1)))
    m.can(0x2FC, b"\x82")
    m.can(0x2FA, b"\xd0")
    m.can(0x31D, b"\0\xfe")
    expect("the new one counts, and the old interval no more", passed_on(m.tick(10)), [(0x2FA, 0, b"\xd0")])
    expect("what stays keeps what it heard", passed_on(m.tick(11)), [(0x31D, 1, b"\0\xfe")])
    for other in ((0x336, 1, 0x0F, 1), (0x336, 1, 0x1F, 0), (CIC | 0x336, 1, 0x0F, 0), (0x337, 1, 0x0F, 0), (0x236, 1, 0x0F, 0), (EXTENDED | 0x336, 1, 0x0F, 0)):
        m.command(GROUP, 0xC1, asked((0x336, 1, 0x0F, 0)))
        m.can(0x336, b"\x10\1")
        m.command(GROUP, 0xC1, asked(other))
        expect("what an earlier list heard is not told as another", passed_on(m.tick(60)), [])
    m.command(GROUP, 0xC1, asked())
    m.can(0x31D, b"\1\xfe")
    expect("an empty list ends it", passed_on(m.tick(60)), [])


def test_ends_by_itself(m: Mcu) -> None:
    m.command(GROUP, 0xC1, asked((0x0AA, 10)))
    m.command(GROUP, 0xC0, on(30))
    count = 0
    for _ in range(33):
        m.can(0x0AA, CAR[0x0AA])
        count += len(m.tick(10))
    expect("30 s after the request", count, 30)
    m.command(GROUP, 0xC0, on(0xFF))
    m.can(0x0AA, CAR[0x0AA])
    expect("asked again", len(m.tick(1)), 1)
    m.command(GROUP, 0xC0, on(0))
    m.can(0x0AA, CAR[0x0AA])
    expect("switched off", m.tick(20), [])


def test_bad_requests(m: Mcu) -> None:
    slots = m.profile["test"]["slots"]
    good = serial(GROUP, 0xC0, on())
    m.raw(good[:-2] + bytes([good[-2] ^ 1]) + good[-1:], ours=False)
    m.raw(good[:-1] + b"\0", ours=False)
    m.can(0x0AA, CAR[0x0AA])
    for payload in (b"", b"\2", bytes([1, 30]), bytes([3, 30]), on() + b"\0"):
        m.command(GROUP, 0xC0, payload)
    expect("no bad request switches it on", m.tick(12), [])
    m.command(GROUP, 0xC1, asked((0x31D, 1)))
    m.command(GROUP, 0xC0, on())
    for payload in (b"", asked((0x0AA, 1))[:-1], b"\1" + asked((0x0AA, 1))[1:], b"\3" + asked((0x0AA, 1))[1:], bytes([FORMAT, 1]),
                    asked((0x0AA, 1), total=slots + 1), asked((0x0AA, 1), first=1, total=1), asked((0x0AA, 1), first=255, total=slots)):
        m.command(GROUP, 0xC1, payload)
    m.can(0x0AA, CAR[0x0AA])
    m.can(0x31D, CAR[0x31D])
    expect("no bad list takes the place of the good one", passed_on(m.tick(12)), [(0x31D, 0, CAR[0x31D])])


def test_never_in_the_way(m: Mcu) -> None:
    """Not while Linux is not ready or the vendor's code is sending."""
    m.command(GROUP, 0xC1, asked((0x0AA, 1)))
    m.command(GROUP, 0xC0, on())
    m.command(0x13, 0x59, b"\2\0", ours=False)
    m.can(0x0AA, CAR[0x0AA])
    m.busy(True)
    expect("while the line is busy", m.tick(5), [])
    m.busy(False)
    m.ready(False)
    expect("while Linux is not ready", m.tick(5), [])
    m.ready(True)
    expect("afterwards", [f[1] for f in m.tick(5)], [0x41, 0x42])


def test_holds_back_a_button(m: Mcu) -> None:
    m.command(GROUP, 0xC2, rules(*RULES))
    m.can(0x1D6, SOURCE)
    m.can(0x1D6, IDLE)
    expect("rules alone do and say nothing", m.tick(5), [])
    m.command(GROUP, 0xC3, on(3))
    expect("where the counters stand", presses(m.tick()), [(0, [0, 0, 0])])
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.can(0x1D6, SOURCE, shown=IDLE)
    expect("a press counts once", presses(m.tick(3)), [(1, [1, 0, 0])])
    m.can(0x1D6, IDLE)
    expect("let go", presses(m.tick(3)), [(0, [1, 0, 0])])
    m.command(GROUP, 0xC3, on(3))
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.can(0x1D6, IDLE)
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.can(0x1D6, IDLE)
    expect("no quick tap is lost", presses(m.tick()), [(0, [3, 0, 0])])
    m.can(0x1D6, RECIRC)
    expect("one that is only counted passes", presses(m.tick()), [(2, [3, 1, 0])])
    m.can(0x1D6, b"\xc8\x5c", shown=b"\xc0\x1c")
    expect("several at once, each by its own rule", presses(m.tick()), [(7, [4, 1, 1])])
    m.can(0x1D6, IDLE)
    for data in (VOICE, b"\xe0\x0c", b"\xd0\x0c", b"\xc4\x0c", b"\xc1\x0c", b""):
        m.can(0x1D6, data)
    m.can(0x1D6, SOURCE[:0] + b"\xc0")                 # too short for the byte
    m.can(0x1D7, SOURCE)
    m.can(0x1D6, SOURCE, cic=True)                     # never what the CIC sends to the car
    m.can(0x1D6, SOURCE, extended=True)
    m.can(0x1D6, SOURCE, remote=True)
    expect("nothing else counts", presses(m.tick(3)), [(0, [4, 1, 1])])


def test_at_rest_need_not_be_zero(m: Mcu) -> None:
    m.command(GROUP, 0xC2, rules((0x1EE, HIDE | 7, 0x0F, 0x0C)))
    m.command(GROUP, 0xC3, on(3))
    m.can(0x1EE, b"\x55" * 7 + b"\xa3", shown=b"\x55" * 7 + b"\xac")
    m.can(0x1EE, b"\x55" * 7 + b"\xac")
    expect("pressed once", presses(m.tick())[-1], (0, [1]))


def test_holding_back_ends_by_itself(m: Mcu) -> None:
    m.command(GROUP, 0xC2, rules(*RULES))
    m.command(GROUP, 0xC3, on(2))
    m.tick(21)
    m.can(0x1D6, SOURCE)
    m.can(0x1D6, IDLE)
    expect("2 s after the last word from Linux", m.tick(20), [])
    m.command(GROUP, 0xC3, on(11))
    m.command(GROUP, 0xC3, on(255))
    m.can(0x1D6, SOURCE)
    m.can(0x1D6, IDLE)
    expect("no longer than 10 s can be asked for", m.tick(5), [])
    m.command(GROUP, 0xC3, on(10))
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.can(0x1D6, IDLE)
    m.command(GROUP, 0xC3, on(0))
    m.can(0x1D6, SOURCE)
    m.can(0x1D6, IDLE)
    m.command(GROUP, 0xC3, on(10))
    m.command(GROUP, 0xC2, rules())
    m.can(0x1D6, SOURCE)


def test_a_press_is_never_cut(m: Mcu) -> None:
    """The CIC sees a press as a whole or not at all, whatever changes while the button is down."""
    m.command(GROUP, 0xC2, rules(*RULES))
    m.can(0x1D6, SOURCE)
    m.command(GROUP, 0xC3, on(1))
    m.can(0x1D6, SOURCE)
    m.command(GROUP, 0xC2, rules(*RULES))
    m.can(0x1D6, SOURCE)
    expect("one that was not held back does not count", presses(m.tick()), [(0, [0, 0, 0])])
    m.can(0x1D6, IDLE)
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.ours(False)
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.tick(12)
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.can(0x1D6, IDLE)
    m.can(0x1D6, SOURCE)


def test_only_with_our_picture(m: Mcu) -> None:
    m.command(GROUP, 0xC2, rules(*RULES))
    m.command(GROUP, 0xC3, on(10))
    m.ours(False)
    m.can(0x1D6, SOURCE)
    m.can(0x1D6, IDLE)
    expect("the car's picture: passed on and not counted", presses(m.tick())[-1], (0, [0, 0, 0]))
    m.ours(True)
    m.ready(False)
    m.can(0x1D6, SOURCE)
    m.can(0x1D6, IDLE)
    m.ready(True)
    m.can(0x1D6, SOURCE, shown=IDLE)


def test_bad_rules(m: Mcu) -> None:
    good, count = (0x1D6, HIDE | 1, 0x40, 0), m.profile["test"]["rules"]
    m.command(GROUP, 0xC2, rules(good))
    m.command(GROUP, 0xC3, on(10))
    m.tick()
    never = (0x0C8, 0x130, 0x1B8, 0x1C2, 0x1D2, 0x1F6, 0x1F7, 0x21A, 0x24A, 0x264, 0x273, 0x302, 0x31D, 0x336, 0x365, 0x36D, 0x380,
             0x388, 0x3AF, 0x3F9, 0x480, 0x4E2, 0x5E7, 0x6F1, 0x7FF, 0x800, CIC | 0x1EE, EXTENDED | 0x1EE)
    bad = [rules((key, HIDE, 1, 0)) for key in never]
    # the controller: not Menu or Back, not another byte (the knob and its tilts), not only counted
    bad += [rules((0x267, *rule)) for rule in ((HIDE | 5, 1, 0), (HIDE | 5, 2, 0), (HIDE | 5, 0xFF, 0), (HIDE | 3, 0x0F, 0), (HIDE | 4, 0xC0, 0),
                                               (5, 0x10, 0), (HIDE | 5, 0x10, 0x10), (HIDE, 1, 0))]
    bad += [rules((0x1EE, HIDE, 1, 0), (0x130, HIDE, 1, 0)), rules((0x1EE, HIDE | 8, 1, 0)), rules((0x1EE, HIDE | 0x40, 1, 0)),
            rules((0x1EE, HIDE, 0, 0)), rules((0x1EE, HIDE, 1, 2)), rules((0x1EE, HIDE, 1, 0))[:-1], b"\1" + rules((0x1EE, HIDE, 1, 0))[1:],
            rules((0x1EE, HIDE, 1, 0), total=count + 1), rules((0x1EE, HIDE, 1, 0), first=1, total=1), b"", b"\2", b"\2\1"]
    for payload in bad:
        m.command(GROUP, 0xC2, payload)
    for key in (*never[:25], 0x1EE):
        m.can(key, b"\xff" * 8)
    m.can(0x1D6, SOURCE, shown=IDLE)
    m.can(0x1D6, IDLE)
    expect("the good rule stays", presses(m.tick()), [(0, [1])])
    many = [(0x100 + n, HIDE | n, 1 << n, 0) for n in range(count)]
    for first in range(0, count, 2):
        m.command(GROUP, 0xC2, rules(*many[first:first + 2], first=first, total=count))
    for n in range(count):
        m.can(0x100 + n, b"\xff" * 8, shown=b"\xff" * n + bytes([255 ^ 1 << n]) + b"\xff" * (7 - n))
    expect("as many as there may be, two at a time", presses(m.tick())[-1], (255, [1] * count))


def test_both_together(m: Mcu) -> None:
    """The relay tells what the car sent, not what the CIC is shown."""
    m.command(GROUP, 0xC1, asked(*((0x100 + n, 1) for n in range(7)), first=0, total=32))
    m.command(GROUP, 0xC1, asked((0x1D6, 1), first=31, total=32))
    m.command(GROUP, 0xC0, on())
    m.command(GROUP, 0xC2, rules(*RULES))
    m.command(GROUP, 0xC3, on(3))
    m.can(0x1D6, SOURCE, shown=IDLE)
    frames = m.tick(3)
    expect("the message as it came", passed_on(frames), [(0x1D6, 0, SOURCE)])
    expect("and the press", presses(frames), [(1, [1, 0, 0])])


def test_the_controllers_buttons(m: Mcu) -> None:
    """267: counter in byte 2, state in 3 (1 pressed, 2 held, 0 let go), C0 and the button in 4 and 5."""
    at = lambda count, state, *what: bytes([0xE1, 0xFD, count, state, *what])
    m.command(GROUP, 0xC1, asked((0x267, 1)))
    m.command(GROUP, 0xC0, on())
    m.command(GROUP, 0xC2, rules((0x267, HIDE | 5, 0x10, 0), (0x267, HIDE | 5, 0x20, 0)))
    m.command(GROUP, 0xC3, on(10))
    m.tick()
    m.can(0x267, at(1, 1, 0xC0, 0x10), shown=at(1, 0, 0xC0, 0x10))
    m.can(0x267, at(2, 2, 0xC0, 0x10), shown=at(2, 0, 0xC0, 0x10))
    m.can(0x267, at(3, 0, 0xC0, 0x10))
    frames = m.tick(3)
    expect("the press, not what follows it", passed_on(frames), [(0x267, 0, at(1, 1, 0xC0, 0x10))])
    expect("counted once", presses(frames)[-1], (0, [1, 0]))
    for n, data in enumerate((at(0, 1, 0xC0, 1), at(0, 0, 0xC0, 1), at(0, 1, 0xC0, 2), at(0, 2, 0xC0, 2), at(0, 0, 0xC0, 2),
                              at(0, 1, 0xDE, 0), at(0, 0, 0xDE, 0), at(0, 0x11, 0xDD, 0), at(0, 0x41, 0xDD, 0), at(0, 0, 0xDD, 0), at(0, 1, 0xC0, 8))):
        m.can(0x267, at(10 + n, *data[3:]))
    m.can(0x267, at(30, 1, 0xC0, 0x20), shown=at(30, 0, 0xC0, 0x20))
    expect("another of them", presses(m.tick(3))[-1], (2, [1, 1]))
    m.can(0x267, at(31, 0, 0xC0, 0x20))
    m.tick(60)
    m.ours(False)
    m.can(0x267, at(32, 1, 0xC0, 0x10))
    m.can(0x267, at(33, 2, 0xC0, 0x10))
    m.ours(True)
    m.can(0x267, at(34, 2, 0xC0, 0x10))
    m.can(0x267, at(35, 0, 0xC0, 0x10))
    expect("the car's picture: Linux does not hear it", [x for x in passed_on(m.tick(3)) if x[2][2] >= 32], [])
    m.command(GROUP, 0xC2, rules((0x267, HIDE | 5, 0xFC, 0)))
    m.can(0x267, at(40, 1, 0xC0, 8), shown=at(40, 0, 0xC0, 8))
    m.can(0x267, at(41, 0, 0xC0, 8))
    m.can(0x267, at(42, 1, 0xC0, 1))


READ, CLEAR = 1, 2
SENT, REFUSED, RUNNING, OTHER, UNSENT = range(5)
TURNS, STANDS = CAR[0x0AA], bytes.fromhex("0102030000000000")


def codes(unit: int, job: int) -> bytes:
    """The payload of 16/C4."""
    return bytes([FORMAT, unit, job])


def answers(frames: list[bytes]) -> list[tuple[int, int, int, list[bytes]]]:
    """What the 16/44 frames say: unit, job, result, the unit's messages (length, then what follows F1)."""
    out = []
    for f in frames:
        if f[1] == 0x44:
            expect("the format of 16/44", (f[0], f[3], len(f) % 8, len(f) <= 55), (GROUP, FORMAT, 7, True))
            out.append((f[4], f[5], f[6], [f[i:i + 8] for i in range(7, len(f), 8)]))
    return out


def test_reads_fault_codes(m: Mcu) -> None:
    m.command(GROUP, 0xC4, codes(0x12, READ))
    expect("the request", (answers(m.tick()), m.asked), ([(0x12, READ, SENT, [])], [(0x6F1, bytes.fromhex("12041802ffff0000"))]))
    first = bytes.fromhex("f1100a5803279e24")
    for other in (0x611, 0x613, 0x712):
        m.can(other, first)
    m.can(0x612, first, cic=True)
    m.can(0x612, b"\xf2" + first[1:])
    m.can(0x612, first, remote=True)
    m.can(0x612, first, extended=True)
    expect("others are not the answer", (answers(m.tick()), len(m.asked)), ([], 1))
    m.can(0x612, first)
    expect("the first part", answers(m.tick()), [(0x12, READ, SENT, [b"\x08" + first[1:]])])
    expect("and: go on", m.asked[1:], [(0x6F1, bytes.fromhex("1230000000000000"))])
    m.can(0x612, bytes.fromhex("f12127a72429"))
    expect("a short one", answers(m.tick()), [(0x12, READ, SENT, [bytes.fromhex("062127a724290000")])])
    m.tick(60)
    m.can(0x612, first)
    expect("too late", (answers(m.tick(2)), len(m.asked)), ([], 2))


def test_a_long_answer(m: Mcu) -> None:
    """The longest there is, as fast as the bus carries it, while the serial line is busy."""
    m.command(GROUP, 0xC4, codes(0x72, READ))
    m.tick()
    m.busy(True)
    parts = [bytes([0xF1, 0x10, 0xFF, 0x58, 84, 1, 2, 3])] + [bytes([0xF1, 0x20 | n & 15, *([n] * 6)]) for n in range(1, 43)]
    for part in parts:
        m.can(0x672, part)
    expect("nothing waits for the serial line", (m.tick(), len(m.asked)), ([], 2))
    m.busy(False)
    got = [p for a in answers(m.tick(5)) for p in a[3]]
    expect("every part, in order", got, [b"\x08" + p[1:] for p in parts])
    for n in range(80):
        m.can(0x672, bytes([0xF1, 0x20 | n & 15, *([n] * 6)]))
    got = [p for a in answers(m.tick(6)) for p in a[3]]
    expect("more than fit: the last are missing", [p[2] for p in got], list(range(64)))


def test_clears_only_with_the_engine_off(m: Mcu) -> None:
    def clear(unit: int = 0x12) -> int:
        m.command(GROUP, 0xC4, codes(unit, CLEAR))
        return answers(m.tick())[0][2]
    expect("engine not known", clear(), RUNNING)
    m.can(0x0AA, TURNS)
    expect("engine on", clear(), RUNNING)
    m.can(0x0AA, STANDS, cic=True)
    expect("not from the head unit's side", clear(), RUNNING)
    m.can(0x0AA, STANDS[:5])
    expect("a short one says nothing", clear(), RUNNING)
    expect("nothing went out", m.asked, [])
    m.can(0x0AA, STANDS)
    expect("engine off", (clear(), m.asked), (SENT, [(0x6F1, bytes.fromhex("120314ffff000000"))]))
    m.can(0x0AA, STANDS)
    expect("never the airbag unit", clear(0x01), REFUSED)
    m.can(0x0AA, STANDS)
    m.tick(11)
    expect("not known any more", (clear(), len(m.asked)), (RUNNING, 1))


def test_only_its_own_requests(m: Mcu) -> None:
    m.can(0x0AA, STANDS)
    for unit, job in [(0x12, 0), (0x12, 3), (0x12, 255), (0x63, READ), (0xE0, READ), (0xEF, CLEAR), (0xF1, READ), (0xFF, READ)]:
        m.command(GROUP, 0xC4, codes(unit, job))
        expect(f"{unit:02x}, job {job}", answers(m.tick()), [(unit, job, REFUSED, [])])
    for payload in (b"", b"\2", b"\2\x12", b"\2\x12\1\0", b"\1\x12\1", b"\3\x12\1"):
        m.command(GROUP, 0xC4, payload)
    m.raw(serial(GROUP, 0xC4, codes(0x12, READ))[:-2] + b"\0\xaf", ours=False)
    expect("not whole, or damaged", (m.tick(3), m.asked), ([], []))


def test_gives_way_to_another_tester(m: Mcu) -> None:
    for cic in (False, True):
        m.can(0x6F1, bytes.fromhex("12021a8000000000"), cic=cic)
        m.command(GROUP, 0xC4, codes(0x12, READ))
        expect("another tester", (answers(m.tick()), m.asked), ([(0x12, READ, OTHER, [])], []))
        m.tick(1205)
    m.command(GROUP, 0xC4, codes(0x12, READ))
    expect("two minutes after it", (answers(m.tick())[0][2], len(m.asked)), (SENT, 1))


def test_no_room_on_the_bus(m: Mcu) -> None:
    m.mailbox = False
    m.command(GROUP, 0xC4, codes(0x12, READ))
    expect("it waits a second", m.tick(8), [])
    expect("and gives up", (answers(m.tick(4)), m.asked), ([(0x12, READ, UNSENT, [])], []))
    m.command(GROUP, 0xC4, codes(0x12, READ))
    m.mailbox = True
    expect("the next one goes", (answers(m.tick())[0][2], len(m.asked)), (SENT, 1))
    m.mailbox = False
    m.can(0x612, bytes.fromhex("f1100a5803279e24"))
    m.tick(2)
    m.mailbox = True
    m.tick()
    expect("go on is sent as soon as it can be, once", len(m.asked), 2)


def test_never_asks_by_itself(m: Mcu) -> None:
    for ident, data in CAR.items():
        m.can(ident, data)
    for unit in (0x00, 0x12, 0x29, 0x60):
        m.can(0x600 + unit, bytes.fromhex("f1100a5803279e24"))
    m.command(GROUP, 0xC1, asked((0x612, 1)))
    m.command(GROUP, 0xC0, on())
    m.command(GROUP, 0xC2, rules(*RULES))
    m.command(GROUP, 0xC3, on(3))
    m.tick(20)
    expect("nothing on the car's bus", m.asked, [])


REAR, FRONT = 1, 2


def look(view: int, seconds: int, turn: int = 0) -> bytes:
    """The payload of 16/C5."""
    return bytes([FORMAT, view, seconds, turn])


def shown(m: Mcu) -> list[tuple[int, int, int]]:
    """What the 16/45 frames since the last time say: on the screen, without Linux, round."""
    out = []
    for f in m.sent:
        if f[1] == 0x45:
            expect("the format of 16/45", (f[0], f[2], f[3], len(f)), (GROUP, 5, FORMAT, 8))
            out.append(tuple(f[4:7]))
    m.sent.clear()
    return out


def test_a_camera_on_request(m: Mcu) -> None:
    expect("nothing asked", (m.camera(0, 3), m.camera(REAR, 3), m.camera(0, 3), shown(m)), (0, REAR, 0, []))
    m.command(GROUP, 0xC5, look(0, 0))
    m.tick()
    now = shown(m)[-1][2]
    expect("one reverse so far", now, 1)
    m.command(GROUP, 0xC5, look(FRONT, 3, now))
    expect("front", m.camera(0), FRONT)
    expect("told", shown(m)[-1], (FRONT, 0, now))
    expect("for 3 s", (m.camera(0, 28), m.camera(0, 3)), (FRONT, 0))
    expect("its end", shown(m), [(0, 0, now)])
    for _ in range(8):
        m.command(GROUP, 0xC5, look(FRONT, 3, now))
        expect("prolonged", m.camera(0, 10), FRONT)
    m.command(GROUP, 0xC5, look(REAR, 3, now))
    expect("the other one", m.camera(0, 5), REAR)
    m.command(GROUP, 0xC5, look(0, 0, 99))
    expect("an end counts in every round", m.camera(0), 0)
    m.tick()
    m.sent.clear()
    for gear in (2, 2, 0, 1):
        m.camera(0, 2, gear)
    expect("the gear when it changes", [f[7] for f in m.sent], [2, 0, 1])


def test_reverse_starts_with_the_rear_camera(m: Mcu) -> None:
    m.command(GROUP, 0xC5, look(FRONT, 5))
    m.camera(0, 5)
    shown(m)
    expect("rear at once", m.camera(REAR), REAR)
    expect("a new round", shown(m), [(REAR, REAR, 1)])
    m.command(GROUP, 0xC5, look(FRONT, 5, 0))
    expect("a wish from before is void", m.camera(REAR, 3), REAR)
    expect("and answered", shown(m), [(REAR, REAR, 1)])
    m.command(GROUP, 0xC5, look(FRONT, 3, 1))
    expect("front in reverse", m.camera(REAR, 20), FRONT)
    expect("when Linux stops", m.camera(REAR, 12), REAR)
    m.command(GROUP, 0xC5, look(FRONT, 3, 1))
    expect("front stays when reverse ends", (m.camera(REAR, 3), m.camera(0, 5)), (FRONT, FRONT))
    expect("and reverse once more", m.camera(REAR), REAR)


def test_a_press_leaves_the_camera(m: Mcu) -> None:
    presses = [what for what in m.calls if what.startswith("a press leaves")]
    expect("places it is called from", len(presses), 4)
    for n, what in enumerate(presses):
        m.command(GROUP, 0xC5, look(FRONT, 5, n))
        expect("front", m.camera(0, 2), FRONT)
        m.call(what, ())
        m.command(GROUP, 0xC5, look(FRONT, 5, n))
        expect("gone, and not back by a late wish", m.camera(0, 3), 0)
        expect("the next round", shown(m)[-1], (0, 0, n + 1))


def test_bad_wishes_for_a_camera(m: Mcu) -> None:
    for payload in (b"", b"\2", b"\2\2", b"\2\2\3", look(FRONT, 3) + b"\0", b"\1\2\3\0", b"\3\2\3\0", look(3, 3), look(255, 3),
                    look(0, 3), look(FRONT, 6), look(FRONT, 255)):
        m.command(GROUP, 0xC5, payload)
        expect(f"nothing for {payload.hex()}", (m.camera(0, 2), shown(m)), (0, []))
    m.raw(serial(GROUP, 0xC5, look(FRONT, 3))[:-2] + b"\0\xaf", ours=False)
    expect("damaged", (m.camera(0, 2), shown(m)), (0, []))
    m.command(GROUP, 0xC5, look(FRONT, 5))
    m.camera(0, 2)
    m.command(GROUP, 0xC5, look(3, 3))
    expect("a bad one leaves the good one", m.camera(0, 2), FRONT)
    m.command(0x13, 0x59, b"\2\0", ours=False)
    m.camera(0, 60)
    shown(m)
    m.camera(REAR, 3)
    expect("a new start of Linux is told nothing until it asks", shown(m), [])


def test_random_traffic(m: Mcu) -> None:
    """Anything goes in: well-formed frames come out and the vendor's RAM is left alone."""
    rnd = random.Random(1)
    told = 0
    before = m.board.read(RAM + 0x20, m.at["stack_top"] - 0x400 - RAM - 0x20)
    ids = [*CAR, 0x31D, 0x336, 0x34A, 0x7FF, 0]
    for turn in range(500):
        kind = rnd.randrange(8)
        if kind < 5:
            m.can(rnd.choice(ids), rnd.randbytes(rnd.randrange(9)), rnd.random() < .3, rnd.random() < .1, rnd.random() < .1)
        elif kind == 5:
            frame = bytearray(serial(GROUP, rnd.choice((0xC0, 0xC1, 0xC6)), bytes([rnd.choice((FORMAT, FORMAT, 1))]) + rnd.randbytes(rnd.randrange(56))))
            if rnd.random() < .5:
                frame[-2] ^= 1 + rnd.randrange(255)
            m.raw(bytes(frame), frame == serial(frame[2], frame[3], bytes(frame[5:-2])) and frame[3] != 0xC6)
        elif kind == 6:
            total = rnd.randrange(m.profile["test"]["slots"] + 1)
            first = rnd.randrange(total + 1)
            m.command(GROUP, 0xC1, asked(*((rnd.choice(ids) | rnd.choice((0, 0, CIC, EXTENDED)), rnd.randrange(4), rnd.choice((0, 0, 15)), rnd.randrange(16))
                                           for _ in range(min(7, total - first))), first=first, total=total))
            m.command(GROUP, 0xC0, on(rnd.randrange(1, 60)))
        else:
            told += len(passed_on(m.tick(rnd.randrange(1, 4))))
    after = m.board.read(RAM + 0x20, len(before))
    busy = m.at["tx_busy"] - RAM - 0x20
    expect("the vendor's RAM", after[:busy] + after[busy + 1:] == before[:busy] + before[busy + 1:], True)
    expect("messages were passed on", told > 50, True)
    expect("nothing on the car's bus", m.asked, [])


def check_files(vendor: bytes, patched: bytes, profile: dict, code: bytes) -> str:
    want = mcu.patch_package(vendor, profile, code)
    expect("the header", patched[:HEADER_SIZE], vendor[:HEADER_SIZE])
    old, new = (repack(p[HEADER_SIZE:]) for p in (vendor, patched))
    allowed = set()
    for at, size in [(c["at"], 4) for c in profile["calls"]] + [(profile["version"]["at"], len(profile["version"]["stock"]))]:
        offset = mcu.number(at) - mcu.number(profile["base"])
        allowed |= set(range(offset, offset + size))
    changed = {i for i, (a, b) in enumerate(zip(old, new)) if a != b}
    if not changed <= allowed:
        raise Failure(f"{len(changed - allowed)} bytes of the vendor's application differ that should not")
    if patched != want:
        raise Failure("this is not the package patch.py makes")
    return f"{len(changed)} bytes changed in {len(profile['calls'])} calls and the version, {len(code)} bytes of ours behind it"


def empty_image(profile: dict, code: bytes) -> bytes:
    """Our code and the calls to it, with nothing of the vendor's around them."""
    base = mcu.number(profile["base"])
    image = bytearray(b"\xff" * (mcu.number(profile["code_at"]) - base) + code)
    for call in profile["calls"]:
        at = mcu.number(call["at"])
        image[at - base:at - base + 4] = mcu.bl(at, mcu.number(call["hook"]))
    return bytes(image)


def run_tests(image: bytes, profile: dict, qemu: str) -> int:
    failed = 0
    sys.modules.setdefault("test_image", sys.modules[__name__])       # one module, also when run as a program
    names = vars(importlib.import_module(profile["test"].get("tests", "test_image")))
    for name, test in [(n, f) for n, f in names.items() if n.startswith("test_") and callable(f)]:
        started, result = time.time(), "PASS"
        board = Board(image, mcu.number(profile["base"]), qemu)
        try:
            test(names["Mcu"](board, profile))
        except (Failure, IndexError) as failure:      # IndexError: nothing was sent
            failed += 1
            result = f"FAIL {failure}\n    "
        finally:
            board.close()
        print(f"{result} {name[5:].replace('_', ' ')} ({time.time() - started:.1f} s)", flush=True)
    return failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("platform")
    parser.add_argument("vendor", nargs="?", type=Path, help="the vendor's package")
    parser.add_argument("patched", nargs="?", type=Path, help="the package patch.py wrote")
    parser.add_argument("--without-vendor-code", action="store_true", help="only our code, no package needed")
    parser.add_argument("--untested", action="store_true", help="the package was made with patch.py --untested")
    args = parser.parse_args()
    if args.without_vendor_code == bool(args.patched):
        parser.error("give the vendor's package and the patched one, or --without-vendor-code")
    qemu = shutil.which("qemu-system-arm")
    try:
        profile, code = mcu.load(args.platform, args.untested)
        if args.patched:
            patched = args.patched.read_bytes()
            print("PASS the files:", check_files(args.vendor.read_bytes(), patched, profile, code))
            image = repack(patched[HEADER_SIZE:])
        else:
            image = empty_image(profile, code)
        if "test" not in profile:
            raise Failure(f"{args.platform} has no test of its code here yet: the code was not tested")
        if not qemu:
            raise Failure("qemu-system-arm is not installed: the code was not tested")
        failed = run_tests(image, profile, qemu)
    except (mcu.PatchError, Failure, OSError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    print("all passed" if not failed else f"{failed} failed: do not flash this")
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
