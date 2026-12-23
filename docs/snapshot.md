# How a machine is read

This page explains what the `snapshot` package reads and why. [ses.md](ses.md) explains the SES pages.

## Read first, give a meaning later

| Function | What it does |
|----------|--------------|
| `read_capture()` | Copies files, links and SES pages from the machine. It does not know what they mean. |
| `parse_capture(capture)` | Gives a meaning to the copy and returns a `Snapshot`. It does not touch the machine. |
| `take_snapshot()` | Does both. |

The two steps are apart so that a test can use a file in place of the hardware. A capture file goes through the same
`parse_capture` as a real machine. A bug that somebody sees on a system can be found on a laptop with a capture of that
system.

## What is read

All paths are below `/sys`.

| Path | What it says |
|------|--------------|
| `class/dmi/id/product_name` | The model, such as `TRUENAS-M60-HA` |
| `class/dmi/id/product_version` | The version of the model |
| `class/dmi/id/bios_version` | The version of the BIOS |
| `class/enclosure/<address>/<slot>/slot` | The number of a slot |
| `class/enclosure/<address>/<slot>/device` | The drive in the slot. The link does not exist when the slot is empty. |
| `bus/scsi/devices/<address>/vendor`, `model` and `rev` | The names of an SES device |
| `class/scsi_generic/<sg>` | Which file in `/dev` belongs to an SES device |
| `class/block/<disk>` | Where a disk is connected |
| `bus/pci/slots/<name>/address` | The PCI address of a PCI slot |
| `bus/pci/devices/<address>` | Where a PCI device is connected, with its vendor, its type and the name that the BIOS gives to it |

The library also reads the SES pages of each device in `class/enclosure` through its file in `/dev`.

The library does not read the `locate` file of a slot. The kernel sends a command to the enclosure each time that
somebody reads this file. SES page `0x02` has the state of all lights in one command.

A JBOF is not in a snapshot, because it is on the network and needs a login. [jbof.md](jbof.md) explains how it is read.

## Systems with many drives

A system can have more than 1,000 drives in many JBODs, so the time to read the machine is important.

- The SES devices are read at the same time in threads. Almost all of this time goes into waiting for an answer, so the
  library does not have to wait for one JBOD after the other.
- The devices stay in the order in which the kernel lists them, because this order decides which device is first on some
  platforms.
- The files in `/sys` are opened with `os.open`, because `pathlib` is much slower and there is a file for each slot.

## Example, which drive is in a slot

This is slot 0 of the JBOD in `tests/captures/m60.json`. The JBOD has the SCSI address `0:0:24:0`.

1. The kernel makes a directory for each slot. Its name comes from the enclosure, so each product has different names. The
   library finds the slot by the number in the `slot` file. It keeps the name only to turn on the light of the slot
   later, and [identify.md](identify.md) explains that.

   ```
   class/enclosure/0:0:24:0/SLOT 00,X0000004            /slot    0
   ```

2. The `device` link next to it points to the SCSI device of the drive. The path is long because it has each part between
   the processor and the drive.

   ```
   class/enclosure/0:0:24:0/SLOT 00,X0000004            /device
       -> devices/pci0000:17/.../end_device-0:1:0/target0:0:0/0:0:0:0
   ```

3. One disk is below that directory, so `sde` is in slot 0.

   ```
   class/block/sde
       -> devices/pci0000:17/.../end_device-0:1:0/target0:0:0/0:0:0:0/block/sde
   ```

The status of the same slot comes from the SES pages. The element with slot number 0 gives it. This is the reason why one
number is enough for a bay.

## Example, an NVMe drive in a PCI slot

The F60 in `tests/captures/f60.json` has no SES device. Each of its bays is a PCI slot, and this is slot 1.

1. The slot has a PCI address.

   ```
   bus/pci/slots/1/address    0000:43:00
   ```

2. The path of `nvme3n1` has the same address, so `nvme3n1` is in slot 1.

   ```
   class/block/nvme3n1
       -> devices/pci0000:40/0000:40:03.2/0000:43:00.0/nvme/nvme3/nvme3n1
   ```

The `.0` at the end of the address in the path is the function number. The address of a slot does not have it.

## When something is wrong

A device that cannot be read does not stop the others. `Snapshot.problems` has one text for each problem, and the device
is not in `Snapshot.devices`.

| Example | What happened |
|---------|---------------|
| `0:0:24:0: [Errno 5] Input/output error` | The device did not answer |
| `0:0:24:0: SES page 0x02 is missing` | The capture does not have a page that the library needs |
| `0:0:24:0: slot 3 has more than one drive: sda, sdb` | The kernel gave one number to two slots with drives. The slot then has no drive in the snapshot, because no drive is safer than the wrong drive. |

A file that does not exist is not a problem. A drive can go away during the read, and not each machine has each file.
