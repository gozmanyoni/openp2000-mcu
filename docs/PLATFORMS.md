# Platforms

A platform is one head unit with one version of the vendor's MCU application, in
`platforms/HEAD-UNIT/VERSION`. Each has its own `hook.c`. The tools, the packaging and the
message format are shared; the C code is not.

## Why the C code is not shared

- **Little room.** The Porsche's code has to end in the vendor's last flash page, and
  nearly fills it. A common file with switches for both would be larger.
- **Little in common.** The list of messages, `16/41` and `16/42` are alike. The filter of the CAN
  controller, the buttons, the second bus, the fault codes and all addresses are not.
- **Risk.** A change for one car would change the tested code of the other, and each has to be
  flashed and tried again. An MCU that does not start may not be recoverable.

So a fix in one `hook.c` has to be looked at for the others by hand.

## What every platform keeps to

1. **A relay.** The MCU passes messages on as they are. What they mean is the app's matter.
2. **The format** of [PROTOCOL.md](PROTOCOL.md), and `16/41` once after each `13/59`.
3. **Silent until asked,** and silent again when the time asked for is over. All is then as in the
   vendor's application, except what the platform's page names.
4. **The vendor's code goes first.** Every call that is redirected still calls the vendor's function,
   once. Our code never waits for the serial line.
5. **Damaged or unknown requests are dropped,** and what was asked for before stays.
6. **Its own memory,** one struct above the vendor's stack, cleared by `hook_init`, because RAM is not
   empty after a restart.
7. **The same names:** `hook_init`, `hook_rx`, `hook_main`, `hook_cmd`, `stock_...` for the vendor's
   functions, `S` for the state, `slot_t` for a message asked for.
8. **A version text of its own,** so that a unit shows what it runs, and another one for untested code.
9. **Nothing is sent on the car's bus** unless the platform's page and [CHANGELOG.md](../CHANGELOG.md)
   say what and when.

## How they differ

| | `bmw-cic/v3.8` | `porsche-pcm30/v3.3` |
| --- | --- | --- |
| Place in the car | between the car and the CIC, on two buses | beside the PCM, listens on one bus |
| Buttons of the steering wheel | can be hidden from the CIC | the PCM hears them itself; they can only be hidden from the vendor's code in the MCU |
| Who decides what a button does | the app (`16/C2`) | the app (`16/C2`); Back and the right knob work like the PCM's own |
| Messages that reach our code | those of both buses | only what the CAN controller's filter lets in; ours are added to it while asked for |
| Messages at a time | 32 | 9, one for each free place in the filter |
| Main loop | every turn, counts 0.1 s itself | the vendor's 0.1 s call |
| Sends on the car's bus | fault codes, when the driver asks | never |
| Size of our code | one flash page more than the vendor's | within the vendor's last flash page |

## A new platform

- The vendor's package, by size and SHA-256, and the places in it where messages of the car arrive,
  commands of Linux are handled, and the main loop and the start are.
- Room: free RAM above the stack and flash behind the application.
- A listen-only recording of the car's bus, for the app's decoder.
- `profile.json`, `hook.c`, `hook.hex` (`tools/build.sh`), and a page in `docs/platforms/`.
- Tests of its code. `tools/test_image.py` runs those of a platform with a `test` part in its
  profile; without one it only compares the files and does not pass. A platform's own tests are a file in
  `tools/`, named by `tests` in that part (`test_porsche_pcm30.py`).
- Somebody with such a unit who accepts the risk. Until it has run there, `patched_sha256` is `null`
  and `tools/patch.py` makes the package only with `--untested`.
