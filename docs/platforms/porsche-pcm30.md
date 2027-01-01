# Porsche PCM 3.0 with PDK

`platforms/porsche-pcm30/v3.3`, for the vendor's `LP2050_PCM3x_App_v3.3.bin` (`PCM3.x_20241024`; a unit shows
`PCM3.0PDK241024B`). By Thomas Hack.

**State:** build 6 has not run on a unit, builds 3 to 5 were never flashed. Builds 1 and 2 ran on one car, a 997.2 with
PDK, on 2026-12-30: the unit's boot loader took a changed and longer file from the microSD card. Going back to
the vendor's firmware has not been tried. Read [NOTICES.md](../../NOTICES.md) and the risks in
[CHANGELOG.md](../../CHANGELOG.md).

The vendor's package also serves the PCM 3.0 without PDK and the PCM 3.1. There this code leaves the filter of
the CAN controller alone, so it passes on nothing beyond what the vendor lets in. **Nobody has run it there. Do
not flash it on those.**

## What it does

- **Messages:** up to 32 of the car's messages, as [PROTOCOL.md](../PROTOCOL.md) says. The vendor's
  application lets in five (`111`, `211`, `304`, `370`, `512`). While Linux asks, one free place of the filter lets in
  every message with an 11 bit id, and our code picks those asked for. The vendor's code ignores the others. Build 1 ran
  that way on the car while its buttons were recorded.
- **Buttons of the steering wheel:** OpenP2000 decides what they do. The programmable button is set in Settings > Car >
  Wheel buttons, as on the BMW. The two phone buttons are not: they are for calls and the phone's assistant.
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
| the Mr12Volt box | does what is set in OpenP2000; the screen does not switch | accept: answers a call, else starts the assistant. End: ends or rejects a call, else the assistant |
| the PCM | only the PCM acts; the screen does not switch | as with the vendor's application |

A programmable button without an action in OpenP2000 works as with the vendor's application, and so do all of them within 10 s
after OpenP2000 stops. No press is lost, however short it is: every change is told to OpenP2000 in order.
Only when OpenP2000 changes its list of messages, those not told yet are dropped; the last state is always told.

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
from `08` on. A value that comes again without `00` in between counts as one step. Whether the car ever sends that on a
fast turn is not known: the recording kept changes only. In it every step had its `00`.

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
([`test_porsche_pcm30.py`](../../tools/test_porsche_pcm30.py)). That is no test on a unit. Thomas Hack's own tests of build 6
run it in another emulator, around the vendor's application. They need that application unpacked in full and are not
in this repository.

`hook.hex` of build 6 was made with Apple clang 21.0.0 (clang-2100.4.1.1) and the `ld.lld` and `rust-objcopy` of Rust 1.97.1,
as `CROSS`'s `ld` and `objcopy`. 4 bytes are left in the flash page. Another version of clang gives other
bytes, which may not fit and which nobody has tested. Build 4 was made with Debian clang 19.1.7.

## The bus

The MCU is on the car's display bus, 500 kbit/s, not on the drive bus. What its messages mean is the matter of
[OpenP2000](https://github.com/ygoz88/OpenP2000).
