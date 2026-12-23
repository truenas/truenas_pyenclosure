# Quirks

This page explains what the library does when the hardware or the firmware reports something that is wrong, and when
`enclosure2.query` has an answer that an entry cannot describe.
[platforms.md](platforms.md) explains the rest of an entry.

## What is a quirk and what is not

A layout that is strange is not a quirk. The bays of an R10 count from left to right and its slots count from top to
bottom, but everything that the R10 says is correct. This is data, and it belongs in `slots`.

A quirk is for something that is wrong, or that is not the same on two systems of one model. It is also for an answer of
`enclosure2.query` that does not agree with the rest of the entry, because that answer must not change. A quirk has a
name and a reason, and it does nothing on a platform that does not list it. Somebody who reads the entry sees at once
that the platform is special, and the reason says why.

| Quirk | Platform | What is wrong |
|-------|----------|---------------|
| `OLD_R60_SLOT_NUMBERS` | R60 | The PCI slots of the bays have different numbers on some systems |
| `NO_CURRENT_IS_CRITICAL` | ES60G2 | A current sensor is critical when nothing is wrong |
| `BAY_7_HAS_STATUS_OF_SLOT_3` | MINI-3.0-X | Nothing is known to be wrong. `enclosure2.query` takes the drive and the status of bay 7 from different slots. |
| `BAYS_4_AND_8_SWAP_STATUS` | V140, V160 | Nothing is known to be wrong. `enclosure2.query` takes the drive and the status of bays 4 and 8 from different slots. |

## The three kinds

**`change_snapshot` changes what was read.** It is a function that gets the snapshot and returns the snapshot that the
platform needs. The code after it does not know that there was a change. Only the platform that lists the quirk gets the
changed snapshot.

```
Snapshot  ──►  change_snapshot()  ──►  changed Snapshot  ──►  the bays of this platform
```

**`is_false_alarm` marks a sensor.** It is a function that gets one element and says if its bad status means nothing.
The sensor keeps its status, because `enclosure2.query` shows it and its answer must not change.
`Sensor.is_false_alarm` is true, and an alert must leave the sensor out.

**`status_slots` gives a bay the status of a different slot.** It has the number of that slot by the number of the bay.
The drive and the light still come from the slot of the bay in the entry. The bay is not shown when the slot of its
status is `Unsupported` or has no text and the platform leaves out such a slot.

## The PCI slots of an R60

The bays of an R60 are PCI slots, and the numbers of these slots are not the same on each R60. The table has the BIOS
versions on which the numbers were seen.

| Bay | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|-----|---|---|---|---|---|---|---|---|---|----|----|----|
| BIOS R20_F36 and R21_F37 | 51 | 53 | 55 | 57 | 59 | 61 | 52 | 54 | 56 | 58 | 60 | 62 |
| BIOS R19_F35 | 1 | 3 | 5 | 7 | 9 | 11 | 2 | 4 | 6 | 8 | 10 | 12 |

The bays are at the same PCI addresses on both kinds of systems, so only the number is different. The entry has the
numbers 51 to 62. When the system has no slot 51, the quirk adds 50 to the slots 1 to 12. The quirk does not look at the
BIOS version, and middleware does not look at it either.

`tests/captures/r60_old_bios.json` is from the system with BIOS R19_F35, and `tests/captures/r60.json` is from one with
R21_F37.

## The current sensors of an ES60G2

Each I/O module of an ES60G2 has a sensor for the current that the drives take from its 12 V supply and one for its 5 V
supply. Some drives, such as the Kioxia PM7, take all of their power from 12 V. The 5 V sensor then says 0 A, and the
ES60G2 calls this critical and sets the fail bit. The drives have power and nothing is wrong.

The quirk marks a sensor only when all of these are true:

- It is a current sensor, and its name starts with `CURR IOM`.
- Its four status bytes are `02 40 00 00`. This is a critical status with the fail bit and 0 A.

Any other bad status of the same sensor is a real alarm. The ES102 has sensors with the same names, and it does not list
the quirk.

NAS-140225 has the system on which this was seen. Its ES60G2 has firmware 4011.

## Bay 7 of a MINI-3.0-X

`enclosure2.query` shows the drive of slot 5 of the second AHCI controller in bay 7. It shows the status and the text of
slot 3 of the same controller there. This is so on each MINI-3.0-X whose version in DMI is not `1.0`.

The entry has slot 5 for bay 7, and the quirk has slot 3 for its status and its text. Do not remove it without a test on
the hardware.

## Bays 4 and 8 of a V140 and a V160

These two bays are on the same HBA. `enclosure2.query` shows this for them.

| Bay | Drive and light | Status and text |
|-----|-----------------|-----------------|
| 4 | Slot 7 | Slot 6 |
| 8 | Slot 6 | Slot 7 |

The difference is visible only when the two slots do not have the same status. When bay 4 is empty and bay 8 has a drive,
bay 4 is `OK` and bay 8 is `Not installed`. The bays with the slots 6 and 7 of the other HBA are 22 and 18, and they show
the status of their own slots.

The entry has the slot of the drive and the light, and the quirk has the slot of the status and the text. Do not remove
it without a test on the hardware.

## How to add a quirk

1. Make sure that a quirk is necessary. When only the layout is different, change `slots`.
2. Write the function and the `Quirk` in `truenas_pyenclosure/platforms/quirks.py`. Keep the function as narrow as
   possible, because it must not hide a real problem.
3. Write the reason. Say what is wrong, and on which platform and firmware it was seen.
4. Add the quirk to `quirks` in the entry.
5. Add a capture of a system that has the problem, and a test in `tests/test_quirks.py` that fails without the quirk.
