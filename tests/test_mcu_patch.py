# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Yoni Gozman
"""patch.py and test_image.py, without any vendor file."""
import copy
import hashlib
import json
import random
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT / "tools")]
import patch as mcu  # noqa: E402
import test_image  # noqa: E402


def load(platform: str):
    """As patch.py has it; a profile that nobody has run on a unit only as untested, with its own version text."""
    profile = json.loads((mcu.PLATFORMS / platform / "profile.json").read_text())
    if profile["patched_sha256"]:
        return mcu.load(platform)
    code = mcu.load(platform, untested=True)[1]
    return profile, code


def made_up(platform: str):
    """A profile and a package of random bytes that it fits."""
    profile, code = load(platform)
    profile["patched_sha256"] = profile["patched_sha256"] or "0" * 64
    profile = copy.deepcopy(profile)
    base = mcu.number(profile["base"])
    image = bytearray(random.Random(1).randbytes(profile["package"]["size"] - mcu.HEADER_SIZE))
    for call in profile["calls"]:
        at = mcu.number(call["at"])
        image[at - base:at - base + 4] = mcu.bl(at, mcu.number(call["stock"]))
    at = mcu.number(profile["version"]["at"]) - base
    image[at:at + len(profile["version"]["stock"])] = profile["version"]["stock"].encode()
    package = profile["package"]["header"].encode() + mcu.repack(bytes(image))
    profile["package"]["sha256"] = hashlib.sha256(package).hexdigest()
    return profile, code, bytes(image), package


class McuPatchTests(unittest.TestCase):
    def test_only_the_calls_and_the_version_change(self):
        for platform in mcu.platforms():
            with self.subTest(platform):
                profile, code, image, package = made_up(platform)
                patched = mcu.patch_image(image, profile, code)
                encoded = package[:mcu.HEADER_SIZE] + mcu.repack(patched)
                profile["patched_sha256"] = hashlib.sha256(encoded).hexdigest()
                self.assertEqual(mcu.patch_package(package, profile, code), encoded)
                self.assertIn("bytes changed", test_image.check_files(package, encoded, profile, code))
                self.assertIn(code, patched[len(image):])
                damaged = bytearray(encoded)
                damaged[0x3000] ^= 1
                with self.assertRaises(test_image.Failure):
                    test_image.check_files(package, bytes(damaged), profile, code)

    def test_another_package_or_result_is_refused(self):
        profile, code, image, package = made_up("bmw-cic/v3.8")
        with self.assertRaisesRegex(mcu.PatchError, "not the package that was tested"):
            mcu.patch_package(package, profile, code)
        with self.assertRaisesRegex(mcu.PatchError, "made for"):
            mcu.patch_package(package[:-1] + b"\0", profile, code)
        with self.assertRaisesRegex(mcu.PatchError, "the call"):
            at = mcu.number(profile["calls"][0]["at"]) - mcu.number(profile["base"])
            mcu.patch_image(image[:at] + bytes(4) + image[at + 4:], profile, code)
        with self.assertRaisesRegex(mcu.PatchError, "behind the chip's flash"):
            mcu.patch_image(image, profile, code + bytes(1 << 17))

    def test_untested_code_is_asked_for_and_reports_itself(self):
        for platform in mcu.platforms():
            with self.subTest(platform):
                profile, code, image, package = made_up(platform)
                with self.assertRaisesRegex(mcu.PatchError, "--untested"):
                    mcu.patch_package(package, profile, code)
                untested = mcu.load(platform, untested=True)[0]
                self.assertNotEqual(untested["version"]["patched"], profile["version"]["patched"])
                self.assertEqual(len(untested["version"]["patched"]), len(profile["version"]["stock"]))
                untested["package"] = profile["package"]
                patched = mcu.repack(mcu.patch_package(package, untested, code)[mcu.HEADER_SIZE:])
                at = mcu.number(profile["version"]["at"]) - mcu.number(profile["base"])
                self.assertEqual(patched[at:at + len(untested["version"]["patched"])].decode(), untested["version"]["patched"])

    def test_a_build_for_the_simulator_is_never_taken_for_a_unit(self):
        """Without the hash of a tested package only as untested; and in no more flash pages than the profile says."""
        for platform in mcu.platforms():
            raw = json.loads((mcu.PLATFORMS / platform / "profile.json").read_text())
            with self.subTest(platform):
                if not raw["patched_sha256"]:
                    with self.assertRaisesRegex(mcu.PatchError, "--untested"):
                        mcu.load(platform)
                untested, code = mcu.load(platform, untested=True)
                image = made_up(platform)[2]
                patched = mcu.patch_image(image, untested, code)
                self.assertIn(code, patched)
                page, base = untested["flash_page"], mcu.number(untested["base"])
                more = (base + len(patched) - 1) // page - (base + len(image) - 1) // page
                self.assertEqual(more, untested.get("pages_more", 0))
                self.assertLessEqual(base + len(patched), mcu.number(untested["flash_end"]))
                with self.assertRaisesRegex(mcu.PatchError, "flash page"):
                    mcu.patch_image(image, untested, code + bytes(page))

    def test_calls_are_encoded_as_the_architecture_says(self):
        self.assertEqual(mcu.bl(0x08000000, 0x08000004).hex(), "00f000f8")
        self.assertEqual(mcu.bl(0x08000000, 0x08000000).hex(), "fff7feff")
        with self.assertRaises(mcu.PatchError):
            mcu.bl(0x08000000, 0x20000000)

    @unittest.skipUnless(shutil.which("qemu-system-arm"), "needs qemu-system-arm")
    def test_our_code_in_qemu(self):
        for platform in mcu.platforms():
            with self.subTest(platform):
                profile, code = load(platform)
                if "test" not in profile:
                    self.skipTest("its code has no test here yet")
                self.assertEqual(test_image.run_tests(test_image.empty_image(profile, code), profile,
                                                      shutil.which("qemu-system-arm")), 0)


if __name__ == "__main__":
    unittest.main()
