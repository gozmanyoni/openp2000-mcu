# Versions

What each version can do, and its risks. They add to the general ones in
[NOTICES.md](NOTICES.md): whoever installs a version takes the full risk.

There are no finished packages to download. You make one yourself from your own copy of the
vendor's file ([README.md](README.md)).

**Risks of every version:**

- The flash can fail, or the MCU may not start after it. The unit may then be unusable, and there
  is no tested way to recover it. Going back to the vendor's own MCU firmware has not been tried.
- The MCU also handles power, knob, buttons, camera and sound. A fault in our code can disturb them.
- Values and warnings can be wrong, late or missing. The car's own instruments always count.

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
