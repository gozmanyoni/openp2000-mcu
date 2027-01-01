# Car data from the P2000's vehicle MCU (experiment)

The P2000 has a second processor, the vehicle MCU, that is wired to the car's
data bus. Its own firmware already receives messages such as engine speed and
oil temperature but does not hand them to the screen. This project adds that
to the vendor's firmware: `tools/patch.py` takes **your copy** of the vendor's update
package and writes a patched one.

> **Experimental, and entirely at your own risk.** This changes the firmware of a
> processor that is wired to your car. If you install it, you take the full risk: for
> the unit, for the car and for how you use it. It can fail, show wrong values or leave
> the unit unusable, and nobody here can repair it. There is no warranty of any kind.
> What a version can do, and what can go wrong with it, differs: read its entry in
> [CHANGELOG.md](CHANGELOG.md) before you install it.
>
> It is not made, checked or approved by the unit's maker or by BMW. There is no vendor
> software in this repository, only our patch and notes. See [NOTICES.md](NOTICES.md).

## Why this exists

This is a hobby project by enthusiasts, for enthusiasts. The goal is to **extend** the
P2000 with telemetry and other useful extras: gauges beside CarPlay and Android Auto,
and the car's own warnings on the screen. It is for people who own such a unit and want
to get more out of it.

- The vendor's firmware keeps doing its job. We add a small extension to it,
  and do not replace it or remove anything from it.
- We studied the firmware only to make this extension work alongside it, and we publish
  our own code and notes, not the vendor's.
- It is not meant for copying or selling the vendor's firmware, for getting paid features
  without paying, or for changing how the car drives.
- If you are the vendor and something here worries you, please open an issue. We would
  much rather work with you, and a built-in way to read this data would be the best
  outcome of all.

## What it is

- **What it does to the car depends on the version.** Up to build 05 it only reads from the car.
  From build 06 on it can also ask the car's units for their fault codes and have them
  cleared, when the driver chooses it in OpenP2000: see
  [Build 06](#from-build-06-on-it-sends-on-the-cars-bus). [CHANGELOG.md](CHANGELOG.md) has what each can do and its risks.
- **It can hide a button from the CIC, if asked.** From build 05 on, OpenP2000 can ask
  for single buttons, such as one on the steering wheel, to be used for its own screen;
  from build 07 on also for buttons beside the iDrive knob.
  The CIC then sees them as not pressed, only while our picture is on the screen, and
  as usual again within seconds after OpenP2000 stops asking. Ignition, gear, warnings
  and the like cannot be hidden. OpenP2000 asks for it from 0.11.0 on.
- **There is no vendor software here,** only our code and the places it goes to.
  The patched package does contain the vendor's code: keep it to yourself.
- **It is a project of its own.** [OpenP2000](https://github.com/ygoz88/OpenP2000) works without it and contains
  nothing of it. With it, OpenP2000 can show gauges and warnings.
- **It can switch the camera, if asked.** From build 08 on OpenP2000 can ask for the front or the rear camera. Reverse
  always starts with the rear one.
- **It is an experiment.** The version here, build 08, has run on **no unit**, in a simulator only. Build 07 has run on **one car** (an
  E90 M3 with CIC, 2026-12-30), and builds 04 to 06 before it: the gauges show live values,
  a button chosen in OpenP2000 no longer reaches the CIC, and fault codes were read and cleared.
  The buttons beside the iDrive knob, new in build 07, have not been tried on a car.
  Going back to the vendor's own MCU firmware afterwards has not been tried.

| Directory | For | State |
| --- | --- | --- |
| `platforms/bmw-cic/v3.8` | BMW CIC, vendor package `LP2021_bmwCIC_App_v3.8.bin` | build 08 has not run on a unit; build 07 ran on one car |
| `platforms/porsche-pcm30/v3.3` | Porsche PCM 3.0 with PDK, vendor package `LP2050_PCM3x_App_v3.3.bin` | build 5 has not run on a unit; builds 1 and 2 ran on one car. See [its page](docs/platforms/porsche-pcm30.md) |

The message format is in [PROTOCOL.md](docs/PROTOCOL.md) and is the same for every
platform. If it ever changes, the UI says that the MCU needs an update.

## From build 06 on: it sends on the car's bus

- No build before it did: it asks a unit for its fault codes, or to clear them, when the
  driver chooses it in OpenP2000. Use it parked. [CHANGELOG.md](CHANGELOG.md) has its risks.
- **Build 06 has run on one car**, on one day. Six units answered. Engine, gearbox and stability control
  did not, and are not expected to from this bus.
- If you do not want an MCU that can send, use build 05: commit `3b74906`.

**Steps 1 to 4 are for the BMW CIC.** For the Porsche read [its page](docs/platforms/porsche-pcm30.md) first.

## 1. Patch

You need Python 3.9 or later, a checkout of this repository, and the vendor's
package from the unit's seller or maker. Only the exact file the patch was made
for is accepted.

The package is the application in a fixed packaging. `package.py` unpacks it and
packs it again. `patch.py` redirects five calls, changes the version text and puts
our code behind the end; it writes nothing unless the result is byte for byte the
package that was tested.

```sh
python3 tools/patch.py --list
python3 tools/patch.py bmw-cic/v3.8 LP2021_bmwCIC_App_v3.8.bin --output patched
```

The result has the same name and header as the original, which is why it goes
to another directory. Keep the original.

## 2. Test the file

You also need QEMU: `brew install qemu`, or `sudo apt install qemu-system-arm`.

```sh
python3 tools/test_image.py bmw-cic/v3.8 LP2021_bmwCIC_App_v3.8.bin patched/LP2021_bmwCIC_App_v3.8.bin
```

It takes a few seconds and has to end with `all passed`. Do not flash anything
else. It checks that:

- the two packages differ only in five calls, the version text and our code
  behind the end;
- our code, run out of the patched package, passes every car message and every
  command of the original system on to the vendor's code unchanged, except a button
  that is held back;
- it stays silent until asked, stops by itself when the time asked for is over, and
  does not get in the way while the serial line is busy;
- the messages it passes on match the format, damaged commands are
  ignored, and random traffic neither crashes it nor writes to the vendor's
  memory.

**What it cannot tell you:** the vendor's own code does not run in this test. It
says nothing about timing on the real chip, the boot loader, flashing, or
whether your unit's MCU takes this package.

## 3. Before you flash

An MCU that does not start may leave the unit without power control, knob and
buttons, and I know of no tested way to recover it. Only go on if you accept
that. Read [SAFETY.md](https://github.com/ygoz88/OpenP2000/blob/main/docs/SAFETY.md) of OpenP2000 and
[NOTICES.md](NOTICES.md) too.

- The unit must be a P2000 for BMW CIC. Do not use the package on another
  platform or another MCU.
- Note the MCU version the unit shows now (Settings > About).
- Keep the vendor's original package within reach.
- Install [OpenP2000](https://github.com/ygoz88/OpenP2000/releases) 0.10.0 or later for the gauges, 0.11.0 or later for the
  wheel buttons, a version after 0.12.1 for the fault codes; 0.9.2 and earlier have none of them. Both have to speak the same format: with an MCU of build 03 the UI says
  "Update the MCU". The order of the two does not matter.

Flash the MCU the way the vendor describes for its own MCU updates, with the car
parked and a steady supply. On the unit it was tried on, the MCU read the file
from an SD card in the unit's own slot, with nothing else on the card. Do not cut
the power meanwhile.

The package of builds 07 and 08 is one flash page longer than the vendor's. The boot loader
of the one unit it was tried on took build 07; other units are not known.

## 4. In the car

1. Settings > About: the MCU version starts with `bmwCIC_OP3808`, or is `bmwCIC_OPTEST` if it was made with `--untested`.
2. Knob, buttons, reverse camera, sound and calls work as before. If not, stop
   here.
3. Settings > Car > Telemetry is there now; it is not with the original MCU
   firmware. Switch it on: CarPlay reconnects once and the gauges appear.
4. Choose your engine in Settings > Car. It sets the scale of the engine speed,
   and whether a supercharger can be chosen: engines that come with a turbo or a
   supercharger have no such rows. Boost is an **estimate** for a supercharger
   that was added, not a reading; there is none for turbo engines.
5. Settings > Car > Wheel buttons: choose a button of the wheel and what it does. The
   CIC should not react to it while our picture is on the screen, and as usual while its own is.
6. Compare the values with the car's own displays before you rely on them. The
   car's instruments always count.

A useful report has the car, year, engine and gearbox, the MCU version before
and after, which values are right, wrong or `--`, and anything that behaves
differently. Please leave out the chassis number, positions and full logs.

Known from the one car: live values arrive, but each was not yet compared with
the car's own displays. It has no pressure sensors in the wheels, so no
pressures were shown. No diesel has been tried.

## Changing the code

Most changes do not need the MCU: which messages are asked for, what they mean and
how they look is the app's matter ([PROTOCOL.md](docs/PROTOCOL.md)). If yours does:

```sh
sh tools/build.sh bmw-cic/v3.8 --write
python3 tools/test_image.py bmw-cic/v3.8 --without-vendor-code
python3 tools/patch.py bmw-cic/v3.8 LP2021_bmwCIC_App_v3.8.bin --untested --output own
python3 tools/test_image.py bmw-cic/v3.8 LP2021_bmwCIC_App_v3.8.bin own/LP2021_bmwCIC_App_v3.8.bin --untested
```

`build.sh` needs clang and ARM GNU binutils. `patch.py` refuses code that
needs more flash pages than `pages_more` in the profile, or that would end behind the
chip's flash (`flash_end`). Without `--untested`, `patch.py` only
makes the package that was tested. With it, the unit shows `bmwCIC_OPTEST` as the
MCU version. **Nobody has run such a package.** The test finds many mistakes but not
all of them, and a mistake can leave a unit that does not start and that nobody
knows how to recover. Do not pass such a file on.

## Another platform

A platform is a directory `platforms/HEAD-UNIT/VERSION` with three files. The head unit is
the name the MCU gives itself in `16/41`, the version that of the vendor's package:

- `profile.json`: the exact package (size, SHA-256), the calls to redirect, the
  place for our code and the result's SHA-256;
- `hook.c`: our code, with that firmware's addresses;
- `hook.hex`: the same, built (`tools/build.sh PLATFORM`).

`patch.py` and `test_image.py` take everything from there, and
`python3 tools/test_image.py PLATFORM --without-vendor-code` runs the code during
development.

A platform's code is its own: nothing is shared in C. What all of them keep to, and what a new one
needs, is in [docs/PLATFORMS.md](docs/PLATFORMS.md). The screen's side needs a decoder for that car
([PROTOCOL.md](docs/PROTOCOL.md#the-linux-side)).

## What else is here

| | |
| --- | --- |
| [CHANGELOG.md](CHANGELOG.md) | the versions: what each can do, and its risks |
| [PROTOCOL.md](docs/PROTOCOL.md) | the messages between the MCU and Linux |
| [docs/PLATFORMS.md](docs/PLATFORMS.md) | what the platforms have in common, how they differ, and how to add one |
| [docs/platforms/porsche-pcm30.md](docs/platforms/porsche-pcm30.md) | the Porsche PCM 3.0: what its MCU does, risks, state |
| [docs/FINDINGS.md](docs/FINDINGS.md) | what is known of the MCU, its link to Linux, CAN and MOST |
| `tools/analysis/` | tools that inspect update files and exports for Ghidra; they work on files you supply |
| `tests/` | `python3 -m unittest discover -s tests`, without any vendor file |
| [NOTICES.md](NOTICES.md) | warranty, names, what not to send, sources |

GPL-3.0-or-later, see [LICENSE](LICENSE).
