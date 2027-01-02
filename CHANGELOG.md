# Versions

What each version can do, and its risks. They add to the general ones in
[NOTICES.md](NOTICES.md): whoever installs a version takes the full risk.

Builds are counted for each platform by itself. Those without a name are for the BMW CIC.

There are no finished packages to download. You make one yourself from your own copy of the
vendor's file ([README.md](README.md)).

**Risks of every version:**

- The flash can fail, or the MCU may not start after it. The unit may then be unusable, and there
  is no tested way to recover it. Going back to the vendor's own MCU firmware has not been tried.
- The MCU also handles power, knob, buttons, camera and sound. A fault in our code can disturb them.
- Values and warnings can be wrong, late or missing. The car's own instruments always count.

## Porsche PCM 3.0, build 6 (2027-01-01)

Shows as `PCM3.0PDK990106B`, made with `--untested` as `PCM3.0PDK990000B`. For the PCM 3.0 with PDK and the
vendor's v3.3 only. More on [its page](docs/platforms/porsche-pcm30.md). Replaces build 5, which was never flashed.

- Presses from before OpenP2000 asked for the wheel's buttons are no longer told as new ones. Found by Yoni Gozman.
- When OpenP2000 asks for other messages than before, a short tap of that moment can be lost.

All else, the access to the car and the risks are as in build 5.

## Porsche PCM 3.0, build 5 (2026-12-31)

Shows as `PCM3.0PDK990105B`, made with `--untested` as `PCM3.0PDK990000B`. For the PCM 3.0 with PDK and the
vendor's v3.3 only. More on [its page](docs/platforms/porsche-pcm30.md). Replaces build 4, which was never flashed.

- No press of the steering wheel's buttons is lost, however short it is. In build 4 a tap between two reports could be.
- Passes on up to 32 of the car's messages that OpenP2000 asks for, not nine.
- The two phone buttons are for calls and the phone's assistant. That part is OpenP2000's and needs a version with it.

As in build 4:

- What the programmable button (marked with a diamond) does is chosen in OpenP2000, as on the BMW. The vendor's
  application no longer switches the screen when it is pressed.
- Back and the right knob of the steering wheel work like the PCM's own.

**Access to the car:** reads only. It never sends on the car's bus.

**Risks of its own:**

- The PCM hears the steering wheel by itself. What is set there for a button happens too.
- While OpenP2000 asks for messages, all those of the bus reach the MCU, not only the vendor's five. Build 1 did that
  on the car for less than a minute. Hours of it have not been tried.
- That the knob's value `06` means "down", and that fast turns count two steps, is assumed.

**Tried on:** **no unit.** Of its forerunners, builds 1 (messages) and 2 (the programmable button, fixed to "next
track") ran on one car, a 997.2 with PDK, on 2026-12-30. Builds 3 and 4 were never flashed.

## Build 08 (2027-01-01)

Shows as `bmwCIC_OP3808`, made with `--untested` as `bmwCIC_OPTEST`. Needs a version of OpenP2000 after 0.15.0 for the
camera; the rest works as with build 07.

- Can show the front or the rear camera when OpenP2000 asks for it, for cars with both. OpenP2000 repeats the
  wish every second. If it stops, the MCU goes back by itself within 3 seconds.
- Reverse always starts with the rear camera, whatever was asked before.
- Everything of build 07.

**Access to the car:** as build 07. Switching the camera sends nothing on the car's bus.

**Risks of its own:**

- **Our code now stands before the part that switches the cameras' power and the picture.** A fault there can leave the
  reverse camera black, or the wrong picture on the screen. Look behind you, not only at the screen.
- The front camera can be on the screen while you reverse, if you chose it. The screen then does not show what is behind.
- Five more places of the vendor's code lead to ours. The code is 256 bytes longer, in the same page of the
  flash as build 07's.

**Tried on:** one car, an E90 M3 with CIC, on one day (2027-01-02). By the owner's report the cameras switch and the
buttons work; no log was read. **The picture of a front camera is not confirmed:** as far as known that car has none. The
package that ran differs from the one you make in the version text only.

## Build 07 (2026-12-30)

Shows as `bmwCIC_OP3807`. Needs a version of OpenP2000 after 0.13.1 for
the controller's buttons; the rest works as with build 06.

- Can hide single buttons beside the iDrive knob (Radio, CD, Tel, Option and the like) from the original
  radio while OpenP2000's picture is on the screen, so that they do something in OpenP2000. Menu,
  Back and the knob cannot be hidden.
- Everything of build 06.

**Access to the car:** as build 06.

**Risks of its own:**

- **The file is longer than any before.** It uses one more 2 KB page of the chip's flash than the vendor's
  package and build 06. It ends 28 KB before the end of the flash, and `patch.py` checks that. The
  boot loader of the one unit it was tried on took it. If another does not, the MCU may not start.
- A button beside the knob may not lead to the original radio although it should. Menu still does.

**Tried on:** one car, an E90 M3 with CIC, on one day. It was flashed from an SD card and ran, and a button of the steering wheel
worked in OpenP2000. Two buttons beside the knob, NAV and TEL, worked on 2027-01-01, by the owner's report. The package
that ran differs from the one you make in the version text only.

## Build 06 (2026-12-29)

Shows as `bmwCIC_OP3806`. The fault codes need a version of OpenP2000 after 0.12.1; the rest works as with build 05.

- Can ask one of the car's units for its fault codes, and have the unit clear them, when the driver
  chooses it in OpenP2000.
- Everything of build 05. Most of the code was rewritten to make room.

**Access to the car:** reads, changes what the original radio gets, and **sends**: two fixed
diagnosis requests, only when OpenP2000 asks for one.

**Risks of its own:**

- It writes to the car's bus. A fault in our code could disturb other units of the car.
- Clearing erases what a workshop would look for. Note the codes first.
- It clears only while the engine is known to stand still, never the airbags' codes, and it stays
  silent for 2 minutes after another tester was heard. Those are checks in our code, not certified
  safety functions. Use it parked.

- Engine, gearbox and stability control did not answer on the car it ran on: no codes from them does not
  mean that they have none.

**Tried on:** one car, an E90 M3 with CIC, on one day. Six units gave their codes. The junction box had two and none after
clearing. The package that ran differs from the one you make in the version text only.

## Build 05 (2026-12-29)

Shows as `bmwCIC_OP3805`. For OpenP2000 0.11.0 or later; the gauges also work with 0.10.0.

- Can hide single buttons, such as one on the steering wheel, from the original radio while
  OpenP2000's picture is on the screen.
- Everything of build 04.

**Access to the car:** reads. Changes what the original radio gets, if the unit is wired in line with it.

**Risks of its own:**

- A button may not reach the original radio although it should. It should be back within 10 s after
  OpenP2000 stops asking.
- Ignition, gear and reverse, warnings and the like are refused by the MCU. That is a check in our
  code, not a certified safety function.

**Tried on:** one car, an E90 M3 with CIC. The package that ran differs from the one you make in the
version text only.

## Build 04 (2026-12-28)

Shows as `bmwCIC_OP3804`. For OpenP2000 0.10.0 or later.

- Passes on the car's messages that OpenP2000 asks for: gauges, and the car's own warnings.

**Access to the car:** reads.

**Risks of its own:** none known beyond those of every version.

**Tried on:** the same car.

## A new version

Its entry says what it can do, how it has access to the car (reads, changes what the original radio
gets, or sends), its own risks and where it was tried. A GitHub release, if there ever is one, gets
the same text.
