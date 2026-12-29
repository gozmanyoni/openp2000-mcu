# Notices

Written in plain words. This is not legal advice, and laws differ from place to place.

- **Experimental, at your own risk.** Whoever installs this takes the full risk, whether a version
  only reads from the car, changes what the original radio gets, or sends something to the car.
  The more it does, the higher the risk. [CHANGELOG.md](CHANGELOG.md) has the risks of each version.
- **No warranty.** This comes as is, free of charge, with no promise that it works or suits your
  unit, and as far as the law allows without liability for any damage. Sections 15 to 17 of the
  [licence](LICENSE) are the terms that apply. An MCU that does not start may leave the unit
  unusable, and nobody here can repair it.
- **Your decision.** Changing the MCU's firmware is your own choice, on your own unit. In the car
  you answer for safe driving, and for what the change means for insurance, warranty or inspection.
- **Independent.** Not affiliated with, sponsored by or endorsed by BMW, Porsche, Apple, Google,
  Mr12Volt (the unit's maker) or any seller. Their names only say what this works with, and belong
  to their owners.
- **No vendor software here.** Only our own patch, tools and notes. You need your own copy of the vendor's update package. Do not send
  packages, original or patched, extracted firmware or decompiler output, and do not share a
  patched package: it contains the vendor's code.
- **Contributions** are under GPL-3.0-or-later and need a sign-off (`git commit -s`) by the
  [Developer Certificate of Origin](DCO). Leave out serial numbers, chassis numbers and positions.

## Sources

How the car's bus messages are laid out was learnt from
<https://github.com/superwofy/E9X-M-CAN-Integration-Module> (MIT) and
<https://github.com/mr-perfekt/bmw-cic-tpms> (GPL-3.0), and tried with a recording from
<https://github.com/veikkos/e90-can-cluster>. None of their code is used.
