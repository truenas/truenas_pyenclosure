# truenas_pyenclosure

Python library that finds the drive bays and the sensors of the enclosures of a TrueNAS system. For each bay it gives
the drive, the status and the identify light.

The library is not ready to use. This repository has only the packaging, the checks and the rules at this time.

## Design

A bay is one slot on one device. The entry of a platform is a list of these bays, and the shared code only follows it.

1. **Read first.** One function reads the machine and gives a snapshot. No other code reads the machine to find the
   bays.
2. **Resolve second.** One function gets a snapshot and gives the enclosures. It does no I/O, so a saved snapshot
   tests the same code that runs on the hardware.
3. **A platform is data.** An entry says how to recognize the platform, where each bay is and how its light works. The
   shared code does not know the names of the platforms.
4. **A bay has one slot number.** It is the number that the enclosure reports in SES page 0x0A. The status, the drive
   and the light of the bay all come from this number.

A layout that is different is data. Hardware or firmware that reports something wrong gets a quirk, which has a name
and a reason and belongs only to the platforms that list it.

## Scope

The library knows the hardware. It does not know the middleware API, the labels of the user, the alerts, the licenses
or the two nodes of an HA system. It does not support the ES24N, because that shelf needs the network and credentials.

## Requirements

- Python 3.13 or later
- Linux with the `ses` and `sg` drivers
- Root, to open the devices of the enclosures and the BMC

The library uses the Python standard library, truenas_pydisk and truenas_pyipmi. Each of the two is added as a
dependency with the first module that imports it.

## Layout

This is the planned layout. A package is added when its first module is added.

| Module or package | Contents |
|-------------------|----------|
| `truenas_pyenclosure.constants` | Numbers from the SES-4 standard and the kernel headers |
| `truenas_pyenclosure.errors` | The errors that the library raises |
| `truenas_pyenclosure.ses` | Read SES pages and decode them into dataclasses |
| `truenas_pyenclosure.snapshot` | Read the machine, and save and load what was read |
| `truenas_pyenclosure.platforms` | One entry of data for each platform, and the quirks |
| `truenas_pyenclosure.resolve` | Make the enclosures from a snapshot and the platform entries |
| `truenas_pyenclosure.identify` | Turn the identify light of a bay on or off |

## Checks

```sh
ruff check
ruff format --check
mypy
mypy --platform linux
pytest
```
