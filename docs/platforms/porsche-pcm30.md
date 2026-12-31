# Porsche PCM 3.0 with PDK

`platforms/porsche-pcm30/v3.3`, for the vendor's `LP2050_PCM3x_App_v3.3.bin` (`PCM3.x_20241024`; a unit shows
`PCM3.0PDK241024B`). By Thomas Hack.

**State:** build 4 has not run on a unit. Builds 1 and 2 ran on one car, a 997.2 with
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
- **Buttons of the steering wheel:** OpenP2000 decides what they do, in Settings > Car > Wheel buttons, as on the BMW.
- **Back and the right knob of the steering wheel** work like Back and the knob of the PCM.

## The buttons of the steering wheel

A press goes out on the car's bus, and two devices hear it: the PCM, and the MCU in the Mr12Volt box. OpenP2000 only
learns what the MCU passes on.

**The programmable button** (marked with a diamond) is the reason for this part. The driver gives it a function in the
PCM, such as "next song". The Mr12Volt box does not know that setting, it only hears that the button was pressed. The
vendor's application then always switches the screen between the PCM and the box, once the box has been
chosen as the source, and says nothing to OpenP2000. So only the MCU can prevent it.

OpenP2000 names the buttons it has a use for (`16/C2`, `16/C3`, see [PROTOCOL.md](../PROTOCOL.md#buttons-from-minor-number-1-flag-bit-0)).
For those:

| The screen shows | Programmable button | Accept call, end call |
| --- | --- | --- |
| the Mr12Volt box | does what is set in OpenP2000; the screen does not switch | do what is set in OpenP2000 |
| the PCM | only the PCM acts; the screen does not switch | as with the vendor's application |

A button without an action in OpenP2000 works as with the vendor's application, and so do all of them within 10 s
after OpenP2000 stops.

**The PCM always hears the button as well** and does what is set there. On the CIC the MCU sits between the car and the
radio and can hide a press; here it only listens. So choose a function in the PCM that does no harm.

**Back and the right knob** are not up to OpenP2000's settings. While the screen shows the Mr12Volt box the MCU reports
them as the PCM's own Back and knob, which OpenP2000 understands already. The knob's steps are too short to
be passed on as messages (`16/42`, ten a second).

| Control | In message `512` | Goes to OpenP2000 as |
| --- | --- | --- |
| Programmable button, accept call, end call | byte 0 = `01`, `02`, `08` | the message itself, `16/42` |
| Back | byte 0 = `04` | `13/21`, key `06` |
| Right knob up, down, pressed | byte 2 = `04`, `06`, `01` | `13/21`, keys `03`, `04`, `05` |

The bytes were recorded on the car, but for `06`: that it means "down" is assumed, and so are two steps for values
from `08` on.

## What it changes in the vendor's application

Four calls and the version text; our code lies behind it, in its last flash page.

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

```sh
python3 tools/test_image.py porsche-pcm30/v3.3 LP2050_PCM3x_App_v3.3.bin own/LP2050_PCM3x_App_v3.3.bin --untested
```

`tools/test_image.py` compares the files and runs our code by itself in QEMU, without the vendor's
([`test_porsche_pcm30.py`](../../tools/test_porsche_pcm30.py)). That is no test on a unit. Thomas Hack's own tests of build 4
run it in another emulator, around the vendor's application. They need that application unpacked in full and are not
in this repository.

`hook.hex` was made with Apple's clang and the `ld.lld` of the Rust toolchain. Whether `tools/build.sh` with GNU
binutils gives the same bytes has not been tried.

## The bus

The MCU is on the car's display bus, 500 kbit/s, not on the drive bus. What its messages mean is the matter of
[OpenP2000](https://github.com/ygoz88/OpenP2000).
