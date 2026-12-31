# Porsche PCM 3.0 with PDK

`platforms/porsche-pcm30/v3.3`, for the vendor's `LP2050_PCM3x_App_v3.3.bin` (`PCM3.x_20241024`; a unit shows
`PCM3.0PDK241024B`). By Thomas Hack.

**State:** build 3 has run in an emulator only. Builds 1 and 2 ran on one car, a 997.2 with
PDK, on 2026-12-30: the unit's boot loader took a changed and longer file from the microSD card. Going back to
the vendor's firmware has not been tried. Read [NOTICES.md](../../NOTICES.md) and the risks in
[CHANGELOG.md](../../CHANGELOG.md).

The vendor's package also serves the PCM 3.0 without PDK and the PCM 3.1. There this code leaves the filter of
the CAN controller alone, so it passes on nothing beyond what the vendor lets in. **Nobody has run it there. Do
not flash it on those.**

## What it does

- **Messages:** up to nine of the car's messages, as [PROTOCOL.md](../PROTOCOL.md) says. The vendor's
  application lets in five (`111`, `211`, `304`, `370`, `512`). Those asked for use the filter's free places, 5 to 13,
  one each, and give them back when the time is over.
- **Three controls of the steering wheel** (`512`), only after `13/59` and while our picture is on the screen:

| Control | Message | Goes to Linux as |
| --- | --- | --- |
| Diamond | byte 0 = `01` | `13/21`, key `09`, next track |
| Back | byte 0 = `04` | key `06`, Back |
| Right knob up, down, pressed | byte 2 = `04`, `06`, `01` | keys `03`, `04`, `05`, as the PCM's own knob |

The bytes were recorded on the car, but for `06`: that it means "down" is assumed, and so are two steps for values
from `08` on.

## Why the MCU decides about these buttons

On the CIC the MCU sits between the car and the head unit and can hide a button, so the app chooses which. Here
it only listens: **the PCM gets every press by itself, and neither the MCU nor the app can prevent that.** If the
PCM has a function for the diamond, choose one there that does no harm.

It is done in the MCU for two other reasons:

1. **The vendor's application acts on the diamond too:** it switches between our picture and the PCM's. Only
   code in the MCU can stop that. Ours hands it a value it ignores.
2. **The keys arrive as the PCM's own do** (`13/21`), so OpenP2000 needs nothing new for them, and no tap is
   lost while the app is busy.

The price is that another function for a button needs another MCU build.

## What it changes in the vendor's application

Four calls and the version text; our 1260 bytes lie behind it, in its last flash page.

| Call | At | Vendor's function |
| --- | --- | --- |
| start | `0800a8a6` | `0800a888` |
| message of the car | `08005248` | `0800a0f8` |
| every 100 ms | `0800a930` | `0800feac` |
| command from Linux | `080065a2` | `080061c0` |

## Making and testing it

```sh
python3 tools/patch.py porsche-pcm30/v3.3 LP2050_PCM3x_App_v3.3.bin --untested --output own
```

`tools/test_image.py` compares the files, but **has no test of this platform's code yet** and says so. Build 3 passed
its 25 tests in another emulator, around the vendor's application. They need that application unpacked in
full and are not in this repository.

`hook.hex` was made with Apple's clang and the `ld.lld` of the Rust toolchain. Whether `tools/build.sh` with GNU
binutils gives the same bytes has not been tried.

With the version text `PCM3.x_20990103` in place of the untested one the package is byte for byte build 3, SHA-256
`a0e335258d5622841b3887ca0754e2de012533336f3bb6661d2b3eec4a0cc4a0`.

## The bus

The MCU is on the car's display bus, 500 kbit/s, not on the drive bus. What its messages mean is the matter of
[OpenP2000](https://github.com/ygoz88/OpenP2000).
