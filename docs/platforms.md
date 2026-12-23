# How a platform is described

This page explains the entries in `truenas_pyenclosure/platforms` and how `resolve` uses them.
[adding-a-platform.md](adding-a-platform.md) has the steps to add one, [quirks.md](quirks.md) explains what happens when
the hardware is wrong, [snapshot.md](snapshot.md) explains what is read from a machine, and [ses.md](ses.md) explains
what an SES device says.

## The problem

A snapshot says that the SES device `1:0:5:0` has the drive `sdb` in slot 8. A user wants to know that `sdb` is in bay 9
on the front of the M60. The number on the front of a bay is not in any file and not in any page. Somebody has to write
it down for each product, and an entry is the place where it is written down.

```
take_snapshot()  ──►  Snapshot  ──►  resolve()  ──►  System
                                        ▲
                                        │
                                    platforms/
```

`resolve` has all of the code and no knowledge about the products. The entries have all of the knowledge and no code. A
change in one entry can therefore not change a different product.

## The words

| Word | Meaning |
|------|---------|
| Controller | The TrueNAS system itself, such as an M60 |
| JBOD | A box with only drives that is connected to a controller, such as an ES102. The letters stand for "just a bunch of disks". |
| JBOF | A box with only NVMe drives that is connected through the network, such as an ES24N. It has no entry here, and [jbof.md](jbof.md) explains it. |
| Bay | A place for one drive, with the number that the user sees |
| Slot | The same place, with the number that the SES device or the PCI bus uses |
| Group | All bays of an enclosure that are found in the same way, and that are on the same side |

## The smallest entry

```python
ES102 = Jbod(
    model="ES102",
    bays=SesBays(names=("HGST H4102-J",), side=Side.TOP, slots=in_order(range(1, 103), first_slot=0)),
)
```

This says that an SES device with the vendor `HGST` and the product `H4102-J` is an ES102. It has the bays 1 to 102 on
its top. Bay 1 is slot 0, bay 2 is slot 1, and so on.

`in_order` is for bays and slots that count in the same direction. When they do not, the entry has each pair, with the
bay first. These are front bays of a V160:

```python
slots = MappingProxyType({1: 0, 2: 3, 3: 4, 4: 7, 5: 1, 6: 2, 7: 5, 8: 6, 9: 8, 10: 11, 13: 9, 14: 10})
```

The drive, the status and the light of a bay all come from its slot number. There is no second number that somebody
could forget to change. Only a quirk can give a bay the status of a different slot, and [quirks.md](quirks.md) has the
three bays that need this.

## How a product is recognized

| What | How |
|------|-----|
| Controller | The product name in DMI. `TRUENAS-M60-HA` is an M60, because the text before and after the model is removed. |
| JBOD | The vendor and the product of its SES device. Each device with such a name is one JBOD. |

The name of a device can end with a `*`, which stands for any text. The ES24 has `iX 4024J*`, because middleware accepts
each name that starts with `iX 4024J`.

Most models have one entry. The MINI-3.0-X has two, because the drives are on different ports when the product version in
DMI is `1.0`. The entry for these systems has `version="1.0"`. The other entry has no version, so it is for all other
systems.

A controller has one more group for each different way to find its bays.

```python
M50_M60 = Controller(
    models=("M50", "M60"),
    bays=(
        SesBays(
            names=("ECStream 4024Sp", "ECStream 4024Ss", "iX 4024Sp", "iX 4024Ss"),
            side=Side.FRONT,
            slots=in_order(range(1, 25), first_slot=0),
        ),
        PciSlotBays(
            below=r"\_SB_.PC03.BR3A",
            side=Side.REAR,
            slots=MappingProxyType({25: "0-1", 26: "0-2", 27: "0-3", 28: "0-4"}),
        ),
    ),
)
```

The first group must have bay 1, because it decides what identifies the enclosure.

## What identifies an enclosure

An enclosure can have more than one SES device, and `enclosure2.query` shows only one of them. This is the device that
has bay 1. When bay 1 is a PCI slot, there is no such device, and the values are made from the model.

| Field of `Enclosure` | Bay 1 is on an SES device | Bay 1 is a PCI slot |
|----------------------|---------------------------|---------------------|
| `identifier` | The identifier in SES page 0x01, such as `5000cca000000001` | The model in small letters, and then `_nvme_enclosure` |
| `name` | The vendor, the product and the revision, such as `HGST H4102-J 4011` | The model, and then `NVMe Enclosure` |
| `conditions` | The conditions in SES page 0x02, such as `INFO` and `CRIT` | `OK` |
| `sensors` | Each element that is not a slot, such as a fan | None |
| `device` | The SES device | `None` |

middleware stores the label that the user gives to an enclosure by its identifier, so an identifier must never change.

A `Sensor` has its status and its reading as text. It also has the four status bytes as a number, which is `None` for a
sensor that does not come from an SES device.

## Bays on an SES device

`SesBays` names the device and the slot of each bay. Most products have one device with the right name, and then no
other field is necessary.

### Two devices with the same name

Some products have two devices that look the same. `devices=2` says that there must be two, and there are two ways to
find the right one.

**The devices have the same slot numbers.** Both expanders of an R40 have the slots 0 to 23. `position` says which
device is meant, and the first device is 0.

```python
SesBays(names=EXPANDERS, devices=2, position=0, hbas=R40_HBAS, ...)  # bays 1 to 24
SesBays(names=EXPANDERS, devices=2, position=1, hbas=R40_HBAS, ...)  # bays 25 to 48
```

The device with the lowest identifier is first. A product whose devices can be on two HBAs also has `hbas`, and then the
device on the first HBA in `hbas` is first.

The expanders of an R40 have the same name and the same firmware, so there is no sure way to know which one has bays 1 to
24. The platform team knows about this. The SCSI address, such as `0:0:9:0`, does not help, because the lower one does
not always have the first bays. The library makes the same choice as middleware.

| HBAs of the two expanders | The expander with bays 1 to 24 | Is it certain? |
|---------------------------|--------------------------------|----------------|
| `0000:19:00.0` and `0000:68:00.0` | The one on `0000:19:00.0` | Yes, the platform team confirmed it |
| One HBA for both | The one with the lower identifier, which is its SAS address | No |
| Any other two HBAs | The one that the kernel lists last | No |

**Each device reports only its own slots.** The rear bays of a V160 are on one chip that shows itself as two devices.
One of them reports the slots 1 to 4, and the other one reports no slots. No position is necessary, because a bay is on
the device that reports its slot.

### Devices of the kernel

The kernel makes an SES device for each AHCI controller, and all of them have the name `AHCI SGPIOEnclosure`. Their
identifiers are always `3000000000000001`, `3000000000000002` and so on, so `identifier` says which one has the bays.
`platforms/ahci.py` has the first two of these devices, and an entry copies one and gives it the slots.

```python
replace(SECOND_AHCI, slots=in_order(range(5, 7), first_slot=0))  # bays 5 and 6
```

A product that has no bays there does not name the device, and nothing else is necessary to ignore it.

## NVMe bays without an SES device

An NVMe drive is a PCI device, and many bays for these drives have no SES device. Something else must then say where the
bay is. There are three ways, and each one has its own class.

| Class | What says where the bay is | Used by |
|-------|----------------------------|---------|
| `PciSlotBays` | The name of the PCI slot, such as `51` | F-series, M-series, R30, R60 |
| `AcpiBays` | The ACPI path that the BIOS gives to the bay, such as `\_SB_.PC01.BR1A.OCL0` | R50, R50B |
| `SwitchPortBays` | The port of the PCIe switch | R50BM |

Use the PCI slot when the BIOS gives each bay its own slot, because this is the easiest one to read. To see what a
system has, run these commands with a drive in one bay:

```sh
grep . /sys/bus/pci/slots/*/address
ls -l /sys/block/nvme0n1
cat /sys/bus/pci/devices/0000:17:00.0/firmware_node/path
```

The first one shows the PCI address of each slot. The second one shows the PCI address of the drive and of each device
above it. The third one shows the ACPI path of one PCI device.

These bays have no status, so a bay is `OK` when it has a drive and `Not installed` when it has none. `light_is_on` is
always `None`, because `enclosure2.query` does not show if the light of such a bay is on. `lights` says how to change
the light, and [identify.md](identify.md) explains it.

### A PCI slot that is not a bay

The name of a slot is not always enough. The boot drive of an M40 can be in a PCI slot with the name `0-2`, and bay 26
is also `0-2`. `below` is the ACPI path of the PCI device to which the bays are connected, and only a drive below that
device counts.

A BIOS can also give one number to two slots. The kernel then adds `-1` to the name of the second one. On an R60 with
BIOS R19_F35, slot `9` is a network card and slot `9-1` is a bay. The slot that has an NVMe drive is the bay. When both
have a drive, `enclosure2.query` shows the one that the kernel lists last, and the library does the same.

### An ACPI path without a PCI device

The BIOS has an ACPI path for each rear bay of an R50. On an R50 with three drives, the PCI device at each path is the
drive itself, so we expect no PCI device there when the bay is empty. `enclosure2.query` looks at the paths in their order, and it stops at the first one that has no PCI device. It shows all
bays after that one as empty, also when they have a drive. On an R50 the order is bay 51, bay 49 and bay 50. The library
does the same.

### The ports of a switch

The rear bays of an R50BM are on a PCIe switch. The names of its PCI slots change when the system has one more HBA, and
the ports do not. `slots` counts the ports from the end, so -1 is the port with the highest address. The bays are always
on the last four ports, and there can be other ports before them.

```python
SwitchPortBays(
    side=Side.REAR,
    below=r"\_SB_.PC03.BR3A",
    switch=(0x10B5, 0x9733),
    slots=MappingProxyType({49: -4, 50: -2, 51: -3, 52: -1}),
)
```

Bays 50 and 51 are not in the order of the ports, because the backplane connects them in this way.

## The other fields

| Field | Why it exists |
|-------|---------------|
| `can_identify` | Some bays on an SES device have no light, such as the rear bays of an R20. Only the hardware can say this. |
| `lights` | The BMC changes the lights of the NVMe bays of an F-series, an R30 and an R60, and this field says how. NVMe bays without this field have no light. [identify.md](identify.md) explains it. |
| `rackmount` | The user interface shows it. A MINI is not in a rack, except the MINI-R. |
| `counted` | Some M40 systems have rear bays and some do not, and nothing says which ones do. The bays are shown but not counted. |
| `shows_unnamed_slots` | `enclosure2.query` leaves out a slot without a text, but not on the H-series and the V-series. |
| `shows_unnamed_sensors` | The same for all other elements, but only the H-series shows them. |
| `quirks` | The hardware or the firmware reports something wrong. [quirks.md](quirks.md) explains it. |

## When something is missing

The answer of `enclosure2.query` must not change, so the library gives the same answer as middleware also when a part of
the system does not answer. `System.problems` says what is missing.

Each SES device of a system is one part, and all of its bays without an SES device are one more part. The part that has
bay 1 becomes the enclosure, and it gets the bays of each other part. This is what happens when a part is missing.

| What happens | What the result has | Text in `System.problems` |
|--------------|---------------------|---------------------------|
| The part without bay 1 is missing, such as the AHCI device of an R20 | The R20 with the bays 1 to 12 | `R20: found 0 of 1 SES devices for bay 13 and 1 more` |
| The part with bay 1 is missing, such as the expander of an M60 | Each part that is left is an enclosure without bays. For the M60 this is `m60_nvme_enclosure`. | `M60: no bay is shown, because bay 1 was not found` |
| One of the two expanders of an R40 is missing | The one that is left has the bays 1 to 24 | `R40: found 1 of 2 SES devices for bay 1 and 23 more` |
| One of the two devices of a V-series is missing | The slots of the one that is left, without their bays and drives | `V160: found 1 of 2 SES devices for bay 1 and 11 more` |
| The kernel does not have a slot, or the slot is `Unsupported`, or it has no text | The enclosure without that bay | `ES102: cannot find slot 7 on 2:0:1:0` |
| Two PCI slots with the number of one bay have a drive | The drive of the slot that the kernel lists last | `F60: the drives nvme5n1 and nvme7n1 can both be in bay 10` |
| The model has no entry | Nothing, also when a known JBOD is connected | `there is no platform for the product name 'X10DRi'` |

The R40 has `allow_missing=True` in its entry. Nothing says which expander is left, so its bays can be wrong.

When a V-series has only one of two devices, nothing says which slot is which bay. The slots are then in
`Enclosure.sensors` with the kind `Array Device Slot`, and the key is the number of the element. They have a status, but
no drive and no light. Such a slot can have the number 1, and then its part gets the bays of the other parts. A V160
that has only one of its two rear devices is therefore two enclosures.

One broken enclosure never hides a different one. `System.unused_devices` has each SES device that is not in the result.
It is the first place to look when a JBOD is missing.
