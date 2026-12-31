#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Yoni Gozman
"""Add OpenP2000's listen-only car data to the vendor's MCU application.

    python3 tools/patch.py --list
    python3 tools/patch.py bmw-cic/v3.8 LP2021_bmwCIC_App_v3.8.bin --output DIR

You bring the vendor's own update package. platforms/PLATFORM holds only our code
(hook.c and its built form hook.hex) and where it goes (profile.json). PLATFORM is
the head unit and the vendor's version, such as bmw-cic/v3.8.
The patched package has the vendor's code in it: do not publish or share it.

Nothing is written unless the package is byte for byte the one the profile was
made for, every call to be redirected is the one expected, and the result is
the one that was tested. The file keeps the package's own header and name.

Changed hook.c? Build it (tools/build.sh PLATFORM --write) and add --untested. The
result then reports another version, and nobody has tried it: an MCU that does
not start may not be recoverable. Read README.md first.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLATFORMS = HERE.parent / "platforms"
sys.path.insert(0, str(HERE))
from package import HEADER_SIZE, repack  # noqa: E402

# The first 13 blocks are packaged differently. Nothing is changed there, so they
# are left as they are.
START_BLOCKS_END = 13 * 128


class PatchError(Exception):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def number(text: str) -> int:
    return int(text, 16)


def platforms() -> list[str]:
    return sorted(p.parent.relative_to(PLATFORMS).as_posix() for p in PLATFORMS.glob("*/*/profile.json"))


def load(platform: str, untested: bool = False) -> tuple[dict, bytes]:
    """The profile and our code. Untested: the code is another than the one that was tested."""
    path = PLATFORMS / platform / "profile.json"
    if platform not in platforms():
        raise PatchError(f"no such platform: {platform} (there are: {', '.join(platforms())})")
    profile = json.loads(path.read_text())
    code = bytes.fromhex("".join((path.parent / profile["code"]).read_text().split()))
    if sha256(code) != profile["code_sha256"]:
        raise PatchError(f"{profile['code']} is not the code the profile was made for; tools/build.sh {platform} --write sets both")
    if sha256((path.parent / profile["source"]).read_bytes()) != profile["source_sha256"]:
        raise PatchError(f"{profile['source']} has changed since it was built: run tools/build.sh {platform} --write")
    if untested:
        profile["version"]["patched"] = profile["version"]["untested"]
        profile["patched_sha256"] = None
    elif not profile["patched_sha256"]:
        raise PatchError(f"{platform}: {profile['state']}. Only for a simulator: --untested")
    return profile, code


def bl(at: int, to: int) -> bytes:
    """Thumb-2 BL at address `at`."""
    offset = to - (at + 4)
    if offset % 2 or not -(1 << 24) <= offset < 1 << 24:
        raise PatchError(f"a call from {at:#x} does not reach {to:#x}")
    s, i1, i2 = offset >> 24 & 1, offset >> 23 & 1, offset >> 22 & 1
    return struct.pack("<HH", 0xF000 | s << 10 | offset >> 12 & 0x3FF,
                       0xD000 | (1 - (i1 ^ s)) << 13 | (1 - (i2 ^ s)) << 11 | offset >> 1 & 0x7FF)


def patch_image(image: bytes, profile: dict, code: bytes) -> bytes:
    """The unpacked application with our code behind it and its calls redirected."""
    base, code_at, page = number(profile["base"]), number(profile["code_at"]), profile["flash_page"]
    gap = code_at - base - len(image)
    if not 0 <= gap < 16:
        raise PatchError("our code does not follow the application")
    out = bytearray(image + b"\xff" * gap + code)
    out += b"\xff" * (-len(out) % 4)
    if base + len(out) > number(profile["flash_end"]):
        raise PatchError(f"the patched application ends at {base + len(out):#x}, behind the chip's flash")
    # How many flash pages more than the vendor's the boot loader has to write is said in the profile, not left to chance.
    more = (base + len(out) - 1) // page - (base + len(image) - 1) // page
    if more > profile.get("pages_more", 0):
        raise PatchError(f"the patched application would need {more} more flash page(s) than the vendor's")

    def replace(at: int, old: bytes, new: bytes, what: str) -> None:
        offset = at - base
        if offset < START_BLOCKS_END or image[offset:offset + len(old)] != old or len(old) != len(new):
            raise PatchError(f"{what} is not at {at:#x}")
        out[offset:offset + len(new)] = new

    for call in profile["calls"]:
        at = number(call["at"])
        replace(at, bl(at, number(call["stock"])), bl(at, number(call["hook"])), f"the call ({call['what']})")
    version = profile["version"]
    replace(number(version["at"]), version["stock"].encode(), version["patched"].encode(), "the version")
    return bytes(out)


def patch_package(package: bytes, profile: dict, code: bytes) -> bytes:
    want = profile["package"]
    if sha256(package) != want["sha256"]:
        raise PatchError(f"this is not the {want['file']} the patch was made for\n"
                         f"  expected SHA-256 {want['sha256']}, {want['size']} bytes\n"
                         f"  this file        {sha256(package)}, {len(package)} bytes")
    out = package[:HEADER_SIZE] + repack(patch_image(repack(package[HEADER_SIZE:]), profile, code))
    if profile["patched_sha256"] and sha256(out) != profile["patched_sha256"]:
        raise PatchError("the result is not the package that was tested; nothing is written\n"
                         "  for a hook.c of your own, see --untested in README.md")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("platform", nargs="?")
    parser.add_argument("package", nargs="?", type=Path, help="the vendor's update package")
    parser.add_argument("--output", "-o", type=Path, help="directory for the patched package")
    parser.add_argument("--untested", action="store_true", help="accept code of your own that nobody has tried")
    parser.add_argument("--list", action="store_true", help="the platforms there are")
    args = parser.parse_args()
    if args.list:
        for name in platforms():
            profile = load(name, untested=True)[0]
            print(f"{name}: {profile['platform']}; {profile['state']}\n  needs {profile['package']['file']}")
        return 0
    if not (args.platform and args.package and args.output):
        parser.error("needs a platform, the vendor's package and --output DIR (or --list)")
    try:
        profile, code = load(args.platform, args.untested)
        patched = patch_package(args.package.read_bytes(), profile, code)
        args.output.mkdir(parents=True, exist_ok=True)
        path = args.output / profile["package"]["file"]
        if path.exists() and path.read_bytes() != patched:
            raise PatchError(f"{path} exists and is another file: choose an empty directory")
        path.write_bytes(patched)
    except (PatchError, OSError) as error:
        print(f"patch.py: {error}", file=sys.stderr)
        return 1
    print(f"{path}\n  SHA-256 {sha256(patched)}\n  reports itself as {profile['version']['patched']}\n"
          "  contains the vendor's code: do not share it. Test it with test_image.py before flashing.")
    if args.untested:
        print("  UNTESTED: nobody has run this package. If the MCU does not start with it, the unit may lose\n"
              "  power control, knob and buttons, and no way to recover it has been tested.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
