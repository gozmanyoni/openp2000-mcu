#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Yoni Gozman
#
# Builds hook.c for the address in profile.json and compares it with hook.hex, the form that
# patch.py uses. Only needed when hook.c changes:
#   sh cic-v3.8/build.sh            compare
#   sh cic-v3.8/build.sh --write    replace hook.hex and set its addresses and SHA-256 in profile.json
# Needs clang with the ARM target and an ARM GNU ld, objcopy and nm (CROSS, default arm-none-eabi-).
# Another compiler version can give other bytes for the same source: test those before use.
set -eu
cd "$(dirname "$0")"
CROSS=${CROSS:-arm-none-eabi-}
T=$(mktemp -d "${TMPDIR:-/tmp}/hook.XXXXXX"); trap 'rm -rf "$T"' EXIT
AT=$(python3 -c 'import json; print(json.load(open("profile.json"))["code_at"])')
${CLANG:-clang} --target=thumbv7m-none-eabi -mcpu=cortex-m3 -mthumb -Oz -ffreestanding -fno-builtin \
	-fomit-frame-pointer -mllvm -disable-lsr -mllvm -disable-machine-licm -Wall -c hook.c -o "$T/hook.o"
echo "SECTIONS{ . = $AT; .text : { *(.h.*) *(.text*) *(.rodata*) *(.data*) } /DISCARD/ : { *(.ARM.*) *(.comment*) *(.note*) } }" > "$T/l.ld"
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
	echo "hook.hex and profile.json are set. This code is untested: patch.py takes it only with --untested"
elif cmp -s "$T/hook.hex" hook.hex; then echo "hook.hex is what hook.c gives"
else echo "hook.hex is not what this compiler makes of hook.c" >&2; exit 1; fi
