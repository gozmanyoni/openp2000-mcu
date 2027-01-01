# Car data between the MCU and Linux: format 2

The MCU is a relay. Linux tells it which messages of the car it wants, and
it passes those on as they are. It knows nothing of their meaning: that is the
app's matter, with one decoder for each family of cars. So a new car, another
value or a wrong scale needs an app update and no MCU flash.

The format is the same for every platform. This is an experiment; the
format has run in one car (2026-12-28), and so has holding back buttons (minor
number 1, 2026-12-29), see [README.md](../README.md). What minor numbers 3 and 4 add has run in a
simulator only.

## Rules of every version so far

- The MCU sends nothing of this until Linux asks, and stops by itself when the
  time it was given is over.
- It never waits for the serial line; the vendor's own messages go first.
- Up to minor number 1 no frame here can make it send on the car's bus. From minor number 2 on
  (build 06, on one car since 2026-12-29) there are exactly two things it can send, and only when Linux asks
  for one: see [Asking the car something](#asking-the-car-something-from-minor-number-2-flag-bit-1)
  and [CHANGELOG.md](../CHANGELOG.md).
- What the CIC gets is changed in one case only: a button that Linux asked to hold
  back, while our picture is on the screen, for 10 s at most after Linux last said so.
- The camera's picture is changed in one case only: Linux asked for the front or the rear camera, for
  5 s at most after it last said so. Nothing of this goes on the car's bus.
- Positions and the chassis number are never written to a log.

## Frames

They travel on the serial link the unit already has (115200 baud), in the
vendor's framing: `FA`, sequence, group, command, length, payload, XOR of all
before it, `AF`. All of ours are in group `16`, with commands the vendor's
firmware does not use. Numbers of several bytes are big-endian. The first byte of
each payload is the format, `02`.

A whole frame has **at most 64 bytes**, so a payload at most 57: the send buffer
of the CIC's MCU application and the check in our Linux kernel allow no more.
**Linux to MCU, keep to 24**: longer ones did not arrive on the one car tried, most
likely because our kernel's serial driver overfills the port's 16 byte buffer. So
the list goes out two entries at a time.

| Direction | Frame | Payload after the format |
| --- | --- | --- |
| MCU to Linux | `16/41` what I can do | minor number, build (2), slots, buses, flags (2), platform as text |
| Linux to MCU | `16/C1` the list | slots in the whole list, first slot in this frame, then up to 7 entries (2 as sent) |
| Linux to MCU | `16/C0` go on | for how many seconds, 1 to 255; 0 stops at once |
| MCU to Linux | `16/42` messages | up to 4 messages |
| Linux to MCU | `16/C2` rules for buttons | rules in all, first rule in this frame, then the entries (2 as sent) |
| Linux to MCU | `16/C3` hold back | for how many seconds, 1 to 10; 0 stops at once |
| MCU to Linux | `16/43` presses | number of rules, which are down (one bit each, bit 0 the first), then a counter for each |
| Linux to MCU | `16/C4` fault codes | unit, job |
| MCU to Linux | `16/44` fault codes | unit, job, result, then up to 6 parts of 8 bytes |
| Linux to MCU | `16/C5` show a camera | camera, seconds, round |
| MCU to Linux | `16/45` camera | shown, the MCU's own, round, gear |

**`16/41`** comes once after each `13/59` (Linux is ready). Slots is how many
messages the MCU can pass on (32 on both platforms; the PCM 3.0's build 4 had 9). A longer list is dropped as a whole. Flag bit 0: it takes rules for buttons. Bit 1: it can ask for fault codes. Bit 2: it can show a camera. The platform is the maker, `-` and the
head unit, in small letters: `bmw-cic`, `porsche-pcm30`. The app picks its decoder by the maker.

**A key** names a message: 4 bytes, bits 0-28 the CAN id, bits 29-30 the bus,
bit 31 set for a 29 bit id. Bus 0 is the car's, bus 1 the head unit's side.

**`16/C1`**: an entry is 7 bytes:

| Bytes | |
| --- | --- |
| 4 | key |
| 1 | the shortest time between two of them, in 0.1 s. 0 is as 1 |
| 1, 1 | mask and value: only messages whose first byte, masked, is the value. Mask 0: all |

The list takes the place of the one before, slot by slot. An entry that is the
same in the same slot keeps what it has heard, so the list can be sent again at
any time. A list of 0 slots is an empty one.

**`16/C0`** starts the passing on, or prolongs it. The app sends list and request
every 10 s, for 30 s.

**`16/42`**: a message is its key (4), its age in seconds (1; 255 is that or
more), its length (1) and that many bytes. A slot is sent when it has heard
something new and its time has passed, always the latest. If nothing new comes it
is told again every 5 s with its age, for a reader that starts late.

Example: "the car's `31D`, once a second at most", for 30 s, and an answer:

```text
FA 00 16 C1 0A 02 01 00  00 00 03 1D 0A 00 00  xor AF
FA 00 16 C0 02 02 1E 32 AF
FA .. 16 42 09 02  00 00 03 1D 00 02 00 FE  xor AF
```

A frame of ours that is not right (another format, a wrong length, more slots
than there are) is dropped, and what was asked for before stays.

## Buttons (from minor number 1, flag bit 0)

A steering wheel button can do something in the UI without the CIC acting on it
too. Which ones is up to the app, so another button needs no MCU flash.

**`16/C2`**: up to 8 rules, 7 bytes each, sent like the list of messages:

| Bytes | |
| --- | --- |
| 4 | key. Only 11 bit ids of the car's bus |
| 1 | bits 0-2: which byte of the message. Bit 7: hold back; without it, the button is only counted |
| 1 | mask: the button's bits in that byte |
| 1 | those bits when it is not pressed |

**`16/C3`** switches it on, or prolongs it. It has a time of its own, much shorter
than that of `16/C0`, so that a button works as usual again soon after Linux stops.
The app should send 3 s every second, and only while it really shows something the
button is for.

- A button is held back only while our picture is on the screen and Linux is
  ready. The CIC then gets the message with those bits as if not pressed; the
  other bits and all other messages are as the car sent them.
- A press is held back as a whole or not at all. One that began before is let
  through to its end, and one that is held back stays so until it is let go. To
  change the rules, send `16/C3` with 0 first.
- **`16/43`** comes when one is pressed or let go, and once at the start: its
  counters then are where to count from. They go round after 255. No tap is lost,
  however short. A press that is let through although its rule says hold back is
  not counted.
- `16/42` tells what the car sent, not what the CIC was shown.
- The vendor's code in the MCU sees what the CIC sees. If voice is held back, its
  own key for voice (`13/21`, 17) does not come either.
- **Refused by the MCU**, whatever Linux sends: `0C8`, `130`, `1B8`, `1C2`, `1D2`, `1F6`,
  `1F7`, `21A`, `24A`, `264`, `273`, `302`, `31D`, `336`, `365`, `36D`, `380`, `388`, `3AF`,
  `3F9` and everything from `480` on. These are ignition, gear and reverse, the
  knob, warnings, the car's type and number, sleep and diagnosis. A frame with one of
  them is dropped as a whole.
- `267`, the controller, is refused as well up to minor number 2. From 3 on see
  [below](#the-controllers-buttons-from-minor-number-3).
- Not for a message with a checksum: the MCU does not work out a new one.
- **Only the CIC does not see the button.** Other units of the car hear the wheel
  directly, so recirculate, for one, would most likely still work.

Example: hold back "source" on the wheel (`1D6`, second byte, bit 6). The names
of the bits are from a public list; not each was checked in a car.

```text
FA 00 16 C2 0A 02 01 00  00 00 01 D6 81 40 00  xor AF
FA 00 16 C3 02 02 03 xor AF
FA .. 16 43 04 02 01 01 01  xor AF        pressed, for the first time
```

### The controller's buttons (from minor number 3)

**In build 07. It has run on a car, but this part has been tried in a simulator only.** With the vendor's application a short press of
a button beside the knob, except Back, shows the CIC's picture. A rule can hold single ones back,
so that the picture stays and OpenP2000 can use the button.

`267` as the E series sends it: byte 2 counts, the low half of byte 3 is 1 pressed, 2 held, 0 let go,
byte 4 is `C0` for a button, byte 5 says which.

- Only byte 5 and only with "hold back" (`85`), the value at rest 0. Not bit 0 (Menu) or bit 1
  (Back). Any other rule for `267` drops the frame as a whole. So Menu always works as before, and
  so do the knob, its push and its tilts.
- The CIC gets the message with byte 3 as 0, the way the vendor's code hides Back from it.
- `16/42` passes on presses of `267` only (byte 3 is 1), and only while our picture is on the
  screen: what the driver does in the CIC's menus is not for Linux. The app hears no release.
- **Before it sends such a rule the app must look at the minor number**: an older MCU would drop
  the frame with all the rules in it.
- Only for a controller on the car's bus (bus 0).

Which bit is Radio, CD, Tel or Option was not checked in a car.

## Showing a camera (from minor number 4, flag bit 2)

**In build 08. It has run on no unit, in a simulator only.** The MCU decides by gear, wire and button which camera
shows. Linux can ask for the other one, for a short time.

**`16/C5`**: three bytes after the format.

| Bytes | |
| --- | --- |
| 1 | 1 rear, 2 front |
| 1 | for how many seconds, 1 to 5. 0 stops it, whatever the other bytes say |
| 1 | the round the wish is for, as the last `16/45` said it |

The app should send 3 s every second. If it stops, the MCU goes back by itself to what it would show
without the wish. A frame with another length, format or camera, or with more than 5 s, is dropped without an answer.

**`16/45`**: four bytes after the format.

| Bytes | |
| --- | --- |
| 1 | the camera that shows: 0 none, 1 rear, 2 front |
| 1 | the one the MCU would show without the wish. 1 means reverse, as the settings of the camera have it |
| 1 | round |
| 1 | gear: 1 reverse, 2 drive, 0 any other, or not known |

It comes as the answer to each `16/C5`, and whenever one of the four changes, but only after the first `16/C5`
since `13/59`. Seconds 0 is also the way to ask for it.

- **Reverse always starts with the rear camera.** Each time reverse is engaged the round goes up by one. Wishes for an
  earlier round are answered and not followed. So a wish that was on its way cannot hide the rear camera.
- A press of the controller that makes the vendor's code leave the camera (Menu, Back) ends the wish too, and the round goes up.
- The vendor's code does the switching, with its own order of supply, camera and picture. It tells the
  picture with `16/16` as before.
- While a wish keeps the front camera on after reverse, the vendor's `13/13` is late: it says "reverse" until
  the camera closes. Go by the second byte of `16/45`.
- Speed, Park and how long the front camera may stay are the app's matter. The MCU only ends a wish that is not repeated.

Example: the front camera for 3 s in round 1, and its answer in reverse:

```text
FA 00 16 C5 04 02 02 03 01  xor AF
FA .. 16 45 05 02 02 01 01 01  xor AF
```

## The steering wheel of the Porsche (`porsche-pcm30`)

`16/C2` and `16/C3` as [above](#buttons-from-minor-number-1-flag-bit-0), but:

- The PCM hears the wheel by itself. "Hold back" keeps a press from the vendor's code in the MCU, not from the PCM.
- Only `512`, byte 0, always with "hold back" (`80`), at rest 0, and not bit 2 (Back). Any other rule drops the frame.
- Bit 0, which makes the vendor's code switch the screen, is held back also while the screen shows the PCM.
- While `16/C3` is on, `16/42` does not show a press that began while the screen showed the PCM: that one was
  for the PCM. Without `16/C3` it shows those too.
- There is no `16/43`. The app takes the presses from `16/42`. From build 5 on none is lost there, however short it was:
  the MCU keeps up to 16 changes of byte 0 and tells them in order, one in each `16/42`. The other bytes are always the
  latest. Build 4 told only the latest state, so a tap between two `16/42` could be missed. The entry for `512` must have
  mask 0. From build 6 on a new or changed entry in `16/C1` drops the changes not told yet, so that no press from before
  `512` was asked for is told; the latest state still is.

## What differs between platforms

| | `bmw-cic` | `porsche-pcm30` |
| --- | --- | --- |
| Messages | 32, both buses, 11 and 29 bit ids | 32, the car's bus only, 11 bit ids only |
| Buttons | `16/C2`, `16/C3`, `16/43`; hidden from the head unit | `16/C2`, `16/C3`; hidden from the vendor's code only, the PCM hears them |
| Fault codes | `16/C4`, `16/44` | none, it never sends on the car's bus |
| Camera | `16/C5`, `16/45` | none |

[PLATFORMS.md](PLATFORMS.md) says why. The app goes by `16/41`, not by the name of the car.

## Versions

- **The format** changes only when an older reader would misunderstand it. The app
  speaks one format. With an MCU of another one it shows one row, Settings > Car >
  Telemetry, that says "Update the MCU" or "Update OpenP2000", has no gauges and
  asks for nothing. All else works as before. There is no promise to support old
  formats.
- **The minor number** goes up when something is added that an older reader can
  leave alone, such as a flag or bytes behind the platform's name.
- **The build** is the MCU application's own number and decides nothing.
- An MCU without `16/41` is the maker's own: no row, and it is sent none of this.

Format 1 was that of the test builds up to 03. There the MCU decoded eight BMW
values itself (`16/40`, no longer used). It is not supported.

## The Linux side

In [OpenP2000](https://github.com/ygoz88/OpenP2000), `kernel-boot/k612/tools/p2000-mcu-ready.c` writes the two requests. The listener,
`kernel-boot/k419/tools/mculisten.c`, turns the answers into lines and does not
know their meaning either:

```text
{"signal":"mcu","format":2,"minor":4,"build":8,"slots":32,"flags":7,"platform":"bmw-cic"}
{"signal":"can","bus":0,"id":797,"age":0,"d":[0,254]}
{"signal":"faults","unit":18,"job":1,"result":0,"parts":[[4,2,88,0,0,0,0,0]]}
{"signal":"camera","shown":2,"own":1,"round":1,"gear":1}
```

In the UI (patch `openp2000-0549`), `cardata.rs` has the interface of a decoder
and the values it gives, in fixed units and each with its own lifetime;
`bmw.rs` is the one for BMW. For another car, write a file like it and add its
maker to `decoder`.

## Asking the car something (from minor number 2, flag bit 1)

**From build 06 on**, on one car since 2026-12-29. Fault codes are not broadcast; each
unit of the car has to be asked for its own. The MCU can do that and one thing more,
have a unit clear them. Linux names the unit and the job; the bytes on the bus are
fixed in the MCU, so Linux still cannot send messages of its choice.

**`16/C4`**: the unit's address (`12` is the engine of an E series BMW) and the job.

| Job | On the car's bus, id `6F1` (KWP2000 in ISO 15765-2) |
| --- | --- |
| 1 read | `unit 04 18 02 FF FF`, and for a long answer `unit 30 00 00` once |
| 2 clear | `unit 03 14 FF FF` |

**`16/44`** comes once at once, without parts, and says what became of the request:

| Result | |
| --- | --- |
| 0 | handed to the bus controller, which tries once: on a busy bus it can still be lost |
| 1 | refused: no such job, a unit that is not asked, or clearing the airbags' (`01`) |
| 2 | clearing, and the engine runs or its speed is not known |
| 3 | another tester is at work |
| 4 | not sent: no room on the bus for a second, or what allows it ended while it waited |

Then, with result 0, again with each message the unit sends (`600` + unit). A part is
the length of the message and the seven bytes after its first one, which is the
tester's address. The MCU does not put a long answer together and does not read it:
that is the app's matter, and so is a unit that never answers or an answer with a gap:
ask again. Only the unit's own `54` says that something was cleared. The MCU listens
until 5 s after the last message.

- **Nothing is sent without a `16/C4`,** one request each time, never repeated.
- **Clearing only at a standstill of the engine,** as the car's `0AA` says it within
  the last second. No `0AA`, no clearing.
- **Another tester has the car for itself:** after any `6F1` that is not ours, from
  either side, both jobs are refused for 2 minutes, and one that is under way ends:
  nothing more is sent for it.
- The airbags' codes can be read and not cleared.

**On the car** (E90 M3, 2026-12-29) these answered: `01` airbags, `40` car access, `00` junction
box, `60` cluster, `72` footwell module, `78` climate. Engine (`12`), gearbox (`18`) and stability
control (`29`) did not. They are on another bus. Whether the gateway holds back the request or
the answer is not known. `64` (parking sensors) and `20` (tyre pressure) did not answer either.

**Stored values** (mileage and conditions when a fault came) are not part of this. Public
descriptions name a request for the details of one fault (`17`) for the M3's engine; what
its answer means differs from unit to unit.

## Open

- Units with more than two buses: the key has room for four. A third needs a
  name first.
- CAN FD and messages longer than 8 bytes are not provided for.
