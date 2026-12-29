# Car data between the MCU and Linux: format 2

The MCU is a relay. Linux tells it which messages of the car it wants, and
it passes those on as they are. It knows nothing of their meaning: that is the
app's matter, with one decoder for each family of cars. So a new car, another
value or a wrong scale needs an app update and no MCU flash.

The format is the same for every platform. This is an experiment; the
format has run in one car (2026-12-28), and so has holding back buttons (minor
number 1, 2026-12-29), see [README.md](README.md).

## Rules of every version so far

- The MCU sends nothing of this until Linux asks, and stops by itself when the
  time it was given is over.
- It never waits for the serial line; the vendor's own messages go first.
- It sends nothing on the car's bus and changes nothing on it. No frame here can
  make it. Should a later version ever do so, that would be a new capability,
  announced as such here and in the README, not a quiet change.
- What the CIC gets is changed in one case only: a button that Linux asked to hold
  back, while our picture is on the screen, for 10 s at most after Linux last said so.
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

**`16/41`** comes once after each `13/59` (Linux is ready). Slots is how many
messages the MCU can pass on (CIC: 32). Flag bit 0: it takes rules for buttons. The platform is the maker, `-` and the
head unit, in small letters: `bmw-cic`. The app picks its decoder by the maker.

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
  `1F7`, `21A`, `24A`, `264`, `267`, `273`, `302`, `31D`, `336`, `365`, `36D`, `380`, `388`, `3AF`,
  `3F9` and everything from `480` on. These are ignition, gear and reverse, the
  controller, warnings, the car's type and number, sleep and diagnosis. A frame with one of
  them is dropped as a whole.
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
{"signal":"mcu","format":2,"minor":1,"build":5,"slots":32,"platform":"bmw-cic"}
{"signal":"can","bus":0,"id":797,"age":0,"d":[0,254]}
```

In the UI (patch `openp2000-0549`), `cardata.rs` has the interface of a decoder
and the values it gives, in fixed units and each with its own lifetime;
`bmw.rs` is the one for BMW. For another car, write a file like it and add its
maker to `decoder`.

## Asking the car something

Not part of this. The boost of a turbo engine or stored fault codes are not
broadcast; the car would have to be asked. If that ever comes, the MCU would hold
a short fixed list of read-only requests, with a flag in `16/41`. Linux could
still not send messages of its choice.

## Open

- Units with more than two buses: the key has room for four. A third needs a
  name first.
- CAN FD and messages longer than 8 bytes are not provided for.
