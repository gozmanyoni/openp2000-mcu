#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Yoni Gozman
#
# Builds a platform's hook.c for the address in its profile.json and compares it with hook.hex, the
# form that patch.py uses. Only needed when hook.c changes:
#   sh tools/build.sh bmw-cic/v3.8            compare
#   sh tools/build.sh bmw-cic/v3.8 --write    replace hook.hex and set its addresses and SHA-256 in profile.json
# Needs clang with the ARM target and an ARM GNU ld, objcopy and nm (CROSS, default arm-none-eabi-).
# Another compiler version can give other bytes for the same source: test those before use.
# A hook.c can declare the vendor's functions as "stock_NAME(...); /* @08001234 */" instead of calling
# them through a pointer; the linker then gets their addresses from there.
set -eu
[ -n "${1:-}" ] || { echo "usage: sh tools/build.sh PLATFORM [--write]" >&2; exit 2; }
cd "$(dirname "$0")/../platforms/$1"
CROSS=${CROSS:-arm-none-eabi-}
T=$(mktemp -d "${TMPDIR:-/tmp}/hook.XXXXXX"); trap 'rm -rf "$T"' EXIT
AT=$(python3 -c 'import json; print(json.load(open("profile.json"))["code_at"])')
${CLANG:-clang} --target=thumbv7m-none-eabi -mcpu=cortex-m3 -mthumb -Oz -ffreestanding -fno-builtin \
	-fomit-frame-pointer -mllvm -disable-lsr -mllvm -disable-machine-licm -Wall -c hook.c -o "$T/hook.o"
sed -nE 's/.*[ *](stock_[a-z0-9_]+)\(.*@([0-9a-f]{8}).*/\1 = 0x\2;/p' hook.c > "$T/l.ld"
echo "SECTIONS{ . = $AT; .text : { *(.h.*) *(.text*) *(.rodata*) *(.data*) } /DISCARD/ : { *(.ARM.*) *(.comment*) *(.note*) } }" >> "$T/l.ld"
"${CROSS}ld" -T "$T/l.ld" "$T/hook.o" -o "$T/hook.elf"
"${CROSS}objcopy" -O binary "$T/hook.elf" "$T/hook.bin"
python3 -c 'import sys; d = open(sys.argv[1], "rb").read(); print("\n".join(d[i:i + 32].hex() for i in range(0, len(d), 32)))' "$T/hook.bin" > "$T/hook.hex"
if [ "${1:-}" = --write ]; then
	cp "$T/hook.hex" hook.hex
	"${CROSS}nm" "$T/hook.elf" > "$T/names"
	python3 - "$T/hook.bin" "$T/names" <<'END'
import hashlib, json, sys
names = {n: int(at, 16) & ~1 for at, _, n in (l.split() for l in open(sys.argv[2]) if len(l.split()) == 3)}
profile = json.load(open("profile.json"))
for call in profile["calls"]:
    call["hook"] = f"{names[call['symbol']]:#010x}"
profile["source_sha256"] = hashlib.sha256(open("hook.c", "rb").read()).hexdigest()
profile["code_sha256"] = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()
with open("profile.json", "w") as f:
    f.write(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")
END
	echo "hook.hex and profile.json are set. This code is untested: tools/patch.py takes it only with --untested"
elif cmp -s "$T/hook.hex" hook.hex; then echo "hook.hex is what hook.c gives"
else echo "hook.hex is not what this compiler makes of hook.c" >&2; exit 1; fi
