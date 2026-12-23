# truenas_pyenclosure

Python library that finds the drive bays and the sensors of the enclosures of a TrueNAS system. For each bay it gives
the drive, the status and the identify light, and it can turn the light on or off.

## Design

A bay is one slot on one device. The entry of a platform is a list of these bays, and the shared code only follows it.

1. **Read first.** One function reads the machine and gives a snapshot. No other code reads the machine to find the
   bays.
2. **Resolve second.** One function gets a snapshot and gives the enclosures. It does no I/O, so a saved snapshot
   tests the same code that runs on the hardware.
3. **A platform is data.** An entry says how to recognize the platform, where each bay is and how its light works. The
   shared code does not know the names of the platforms.
4. **A bay has one slot number.** It is the number that the enclosure reports in SES page 0x0A. The status, the drive
   and the light of the bay all come from this number. Three bays have their status on a different slot, and a
   quirk says so.

A layout that is different is data. Hardware or firmware that reports something wrong gets a quirk, which has a name
and a reason and belongs only to the platforms that list it.

## Scope

The library knows the hardware. It does not know the middleware API, the labels of the user, the alerts, the licenses
or the two nodes of an HA system. It does not store the addresses and the passwords of a JBOF.

## Requirements

- Python 3.13 or later
- Linux with the `ses` and `sg` drivers
- Root, to open the devices of the enclosures and the BMC
- The addresses and a login, only for a JBOF

The library uses the Python standard library, [truenas_pydisk](https://github.com/truenas/truenas_pydisk) and
[truenas_pyipmi](https://github.com/truenas/truenas_pyipmi). The last two are not on PyPI, so install them from their
repositories.

## Layout

| Module or package | Contents |
|-------------------|----------|
| `truenas_pyenclosure.constants` | Numbers from the SES-4 standard and the kernel headers |
| `truenas_pyenclosure.errors` | The errors that the library raises |
| `truenas_pyenclosure.ses` | Read SES pages and decode them into dataclasses |
| `truenas_pyenclosure.snapshot` | Read the machine, and save and load what was read |
| `truenas_pyenclosure.platforms` | One entry of data for each platform, and the quirks |
| `truenas_pyenclosure.bays` | Find the bays of each SES device and of the system from a platform entry |
| `truenas_pyenclosure.nvme_bays` | Find the drives of the bays that have no SES device |
| `truenas_pyenclosure.resolve` | Make the enclosures from a snapshot and the platform entries |
| `truenas_pyenclosure.identify` | Turn the identify light of a bay on or off |
| `truenas_pyenclosure.jbof` | Read a JBOF, turn on its lights and set up its network ports, with one directory for each product |
| `truenas_pyenclosure.redfish` | Send a request to a device that speaks Redfish |

## Find the enclosures

```python
from truenas_pyenclosure.resolve import resolve
from truenas_pyenclosure.ses import status_text
from truenas_pyenclosure.snapshot import take_snapshot

system = resolve(take_snapshot())
for enclosure in system.enclosures:
    print(enclosure.model, enclosure.identifier, enclosure.name)
    for bay in enclosure.bays:
        print(bay.number, bay.side, bay.drive, status_text(bay.status), bay.light_is_on)
    for sensor in enclosure.sensors:
        print(sensor.kind, sensor.name, sensor.status_text, sensor.reading_text, sensor.is_false_alarm)
for problem in system.problems:
    print(problem)
```

The system itself is the first enclosure, and the JBODs come after it. A system whose model has no entry has no
enclosures. When a part of the system does not answer, the result is what `enclosure2.query` shows in that case, and
`system.problems` says what is missing.

[docs/platforms.md](docs/platforms.md) explains how the library knows where the bays are, and
[docs/adding-a-platform.md](docs/adding-a-platform.md) has the steps to add a new enclosure.
[docs/quirks.md](docs/quirks.md) explains what the library does when the hardware or the firmware reports something
wrong.

| Kind | Models |
|------|--------|
| F-series | F60, F100, F130 |
| H-series | H10, H20, H30 |
| M-series | M30, M40, M50, M60 |
| MINI | MINI-3.0-E, MINI-3.0-E+, MINI-3.0-X, MINI-3.0-X+, MINI-3.0-XL+, MINI-R |
| R-series | R10, R20, R20A, R20B, R30, R40, R50, R50B, R50BM, R60 |
| V-series | V140, V160, V260, V280 |
| X-series | X10, X20 |
| JBODs | ES12, ES24, ES24F, ES60, ES60G2, ES60G3, ES102, ES102G2 |
| JBOFs | ES24N |

## Turn on a light

```python
from truenas_pyenclosure.identify import set_identify

(bay,) = (bay for bay in system.enclosures[0].bays if bay.number == 7)
set_identify(bay, on=True)
set_identify(bay, on=False)
```

`set_identify` raises `NoLightError` when the bay has no light. It raises `LightRefusedError` when the BMC of one
controller of an HA system does not let it change the light, and then the other controller must do it.
[docs/identify.md](docs/identify.md) explains how the light of each platform works.

## Read a JBOF

A JBOF is a shelf with NVMe drives that is connected through the network. It is not in the result of `resolve`, because
it needs a login.

```python
from truenas_pyenclosure.jbof import open_jbof, resolve_jbof
from truenas_pyenclosure.snapshot import rdma_drives

shelf = open_jbof(("192.0.2.1", "192.0.2.2"), "Admin", "password")
capture = shelf.read()
enclosure = resolve_jbof(capture, rdma_drives(), identifier=capture.identifier)
shelf.set_identify(7, on=True)
```

The result is an `Enclosure` with the same bays and sensors as for any other enclosure. Each problem of the shelf is a
`JbofError`, and a dead shelf, a wrong password and a refused request have different classes.

The shelf also has functions that set up its network ports and turn the power of its drives on or off.
[docs/jbof.md](docs/jbof.md) explains how a JBOF works and how to add a new one.

## Take a snapshot

A snapshot is everything that the library knows about one machine at one moment. [docs/snapshot.md](docs/snapshot.md)
says what is read and why, and shows how to find the drive of a slot by hand.

```python
from truenas_pyenclosure.ses import status_text
from truenas_pyenclosure.snapshot import take_snapshot

snapshot = take_snapshot()
print(snapshot.product_name)
for device in snapshot.devices:
    print(device.sg, device.vendor, device.product, device.revision)
    for element in device.ses.elements:
        if element.slot is not None:
            print(element.slot, status_text(element.status), device.drives.get(element.slot))
for problem in snapshot.problems:
    print(problem)
```

A device that cannot be read does not stop the others. `snapshot.problems` says which device it is and what happened.

## Read an SES device

[docs/ses.md](docs/ses.md) explains what an SES device says and how to read a page by hand.

```python
import os

from truenas_pyenclosure.ses import element_reading, parse_device, read_pages, reading_text, status_text, type_name

fd = os.open("/dev/sg4", os.O_RDONLY | os.O_NONBLOCK)
try:
    device = parse_device(read_pages(fd))
finally:
    os.close(fd)

for element in device.elements:
    reading = element_reading(element.kind, element.status)
    print(element.number, type_name(element.kind), element.slot, status_text(element.status), reading_text(reading))
```

`read_pages` raises `OSError` when the device does not answer. `parse_device` raises `PageError` when a page is too
short or when two pages do not agree.

## Captures

A capture is one JSON file with everything that the library needs to know about a system, together with what
`enclosure2.query` says on that system. The tests use it in place of the hardware.

`tools/capture.py` makes a capture. It is one file that needs only Python 3.11 or later, so it also runs on a TrueNAS
version that does not have this library. Copy it to the system and run it as root.

```sh
python3 capture.py m60.json
```

It sends only read commands and does not change the system. It saves:

- the SES pages 0x00, 0x01, 0x02, 0x07 and 0x0A of each enclosure
- the slots, disks, NVMe controllers, PCI slots, PCI devices and ACPI paths from sysfs
- the product name and the BIOS version, but no serial number of the system
- the documents of each JBOF and of its network ports, and the serial numbers of the drives that are connected through
  RDMA
- the answer of `enclosure2.query`, with the status page and the documents from before and after it

It prints each problem that it finds and saves the rest.

The library reads a capture in the same way as it reads the machine.

```python
from pathlib import Path

from truenas_pyenclosure.snapshot import capture_from_json, parse_capture

snapshot = parse_capture(capture_from_json(Path("m60.json").read_text()))
```

A system that has this library can also make a file with `capture_to_json(read_capture())`. It has the same private
values.

The file has private values, so do not add it to this repository or to a public ticket. `tools/scrub.py` makes the file
that can be public.

```sh
python3 -m tools.scrub m60.json tests/captures/m60.json
```

| Replaced or removed | Kept |
|---------------------|------|
| SAS addresses and enclosure identifiers, with the vendor and the order kept | Identifiers that start with 3, which many systems share |
| Serial numbers of drives and parts, and MAC addresses | Vendor, product and firmware version of each enclosure |
| Labels of the user | Model, board and BIOS version of the system |
| ES24N shelves, network cards and other PCI devices that hold no disks | PCI addresses, PCI slots and ACPI paths of the disks |
| Build name of TrueNAS | Release of TrueNAS and version of the kernel |

A private value has the same replacement in each place where it appears. `tests/captures` has one file for each
platform, and the tests check each bay of each file against the answer of middleware.

`tools/scrub_jbof.py` makes a second file from the same capture. It has only the JBOFs and nothing about the system to
which they are connected.

```sh
python3 -m tools.scrub_jbof f100.json tests/captures/jbof/es24n.json
```

It keeps only the parts of a document that the library needs. It replaces the serial numbers, the UUIDs, the network
addresses and the names of the drives on the network.

## Checks

```sh
pip install mypy pytest ruff "truenas-pydisk @ git+https://github.com/truenas/truenas_pydisk" \
  "truenas-pyipmi @ git+https://github.com/truenas/truenas_pyipmi"
ruff check
ruff format --check
mypy
mypy --platform linux
pytest
```
