# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Yoni Gozman
"""The packaging of the vendor's MCU update files.

A package is a 16-byte header with the platform and version, then the
application packed with a fixed pattern. Packing and unpacking are the same step.
"""

HEADER_SIZE = 16
PATTERN = bytes.fromhex(
    "8757fb392198cb0559189f2c2d660d1e"
    "ea3182af076b7c991a2a3c7770f08655"
    "20015862cc1ca1c3687570487a273e92"
    "663942843b6f718389050f19aa6b3353"
    "9025366fbefc63ca0691820729841289"
    "081710131117201215020d1988480607"
    "31fd9697cf3a94598a253e077a3b680d"
    "3e504f38a36a49532936376d540c92fc"
)


def repack(data: bytes) -> bytes:
    """Unpack the application, or pack it again."""
    return bytes(byte ^ PATTERN[index % len(PATTERN)] for index, byte in enumerate(data))
