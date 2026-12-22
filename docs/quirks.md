# Quirks

This page explains what the library does when the hardware or the firmware reports something that is wrong.
[platforms.md](platforms.md) explains the rest of an entry.

## What is a quirk and what is not

A layout that is strange is not a quirk. The bays of an R10 count from left to right and its slots count from top to
bottom, but everything that the R10 says is correct. This is data, and it belongs in `slots`.

A quirk is for something that is wrong, or that is not the same on two systems of one model. A quirk has a name and a
reason, and it does nothing on a platform that does not list it. Somebody who reads the entry sees at once that the
platform has a problem, and the reason says which one.

| Quirk | Platform | What is wrong |
|-------|----------|---------------|
| `OLD_R60_SLOT_NUMBERS` | R60 | An older BIOS gives different numbers to the PCI slots of the bays |
| `NO_CURRENT_IS_CRITICAL` | ES60G2 | A current sensor is critical when nothing is wrong |

## The two kinds

**`change_snapshot` corrects what was read.** It is a function that gets the snapshot and returns the snapshot of a
system that does not have the problem. The code after it does not know that there was a problem. Only the platform that
lists the quirk gets the changed snapshot.

```
Snapshot  ──►  change_snapshot()  ──►  Snapshot without the mistake  ──►  the bays of this platform
```

**`is_false_alarm` marks a sensor.** It is a function that gets one element and says if its bad status means nothing.
The sensor keeps its status, because `enclosure2.query` shows it and its answer must not change.
`Sensor.is_false_alarm` is true, and an alert must leave the sensor out.

## The PCI slots of an R60

The bays of an R60 are PCI slots, and the BIOS gives each slot its number. An older BIOS uses other numbers than the
current one.

| Bay | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|-----|---|---|---|---|---|---|---|---|---|----|----|----|
| BIOS R20_F36 and R21_F37 | 51 | 53 | 55 | 57 | 59 | 61 | 52 | 54 | 56 | 58 | 60 | 62 |
| BIOS R19_F35 | 1 | 3 | 5 | 7 | 9 | 11 | 2 | 4 | 6 | 8 | 10 | 12 |

The bays are at the same PCI addresses with each BIOS, so only the number is different. The entry has the numbers of the
current BIOS. When the system has no slot 51, the quirk adds 50 to the slots 1 to 12.

`tests/captures/r60_old_bios.json` is from a system with the older BIOS, and `tests/captures/r60.json` is from one with
the current BIOS.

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

## How to add a quirk

1. Make sure that the hardware or the firmware is wrong. When only the layout is different, change `slots`.
2. Write the function and the `Quirk` in `truenas_pyenclosure/platforms/quirks.py`. Keep the function as narrow as
   possible, because it must not hide a real problem.
3. Write the reason. Say what is wrong, and on which platform and firmware it was seen.
4. Add the quirk to `quirks` in the entry.
5. Add a capture of a system that has the problem, and a test in `tests/test_quirks.py` that fails without the quirk.
