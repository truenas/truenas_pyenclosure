# How the identify light works

Somebody who replaces a drive must pull the right one, so the web interface can turn on the light of its bay. This page
explains how the library does that. [platforms.md](platforms.md) explains the rest of an entry.

```python
from truenas_pyenclosure.identify import set_identify
from truenas_pyenclosure.resolve import resolve
from truenas_pyenclosure.snapshot import take_snapshot

enclosure = resolve(take_snapshot()).enclosures[0]
bay = next(bay for bay in enclosure.bays if bay.number == 7)
set_identify(bay, on=True)
```

A `Bay` knows where its light is, so nothing else is necessary. Take a new snapshot before each call, because an
enclosure that somebody connects again can have a new address.

## The three ways to change a light

| Kind of bay | Used by | What the library does |
|-------------|---------|-----------------------|
| A slot of an SES device | Each JBOD and most systems | It writes the `locate` file of the slot |
| `CommandLights` | F60, F100, F130 | It sends a command to the BMC, and the command has the number of the bay |
| `RegisterLights` | R30, R60 | It changes bits in a light controller that is connected to the BMC |

A bay of a JBOF is different, because the shelf is on the network. [jbof.md](jbof.md) explains how its light works.

The BMC is a small computer on the main board that also works when the system is off. The library talks to it through
[truenas_pyipmi](https://github.com/truenas/truenas_pyipmi).

Some bays have no light, such as the rear bays of an R20 and an M60. `Bay.can_identify` is then false, and
`set_identify` raises `NoLightError`.

## Bays on an SES device

The kernel makes a directory for each slot, and each directory has a `locate` file.

```
/sys/class/enclosure/0:0:0:0/12/slot      4
/sys/class/enclosure/0:0:0:0/12/locate    0
```

When `1` is written to `locate`, the kernel sends the command to the enclosure and the light goes on.

### The light is on the device of the drive

An enclosure can have more than one SES device. The light must go to the device that has the drive, and this is not
always the device that gives the enclosure its identifier. An R40 has two expanders, and both have a slot 0. Slot 0 of
one expander is bay 1, and slot 0 of the other one is bay 25. A command to the wrong expander turns on the light of bay
1 when the user wants bay 25.

`Bay.ses_slot.device` is the device of the drive, so the light and the drive are always in the same bay. This is also
true when nothing says which expander of an R40 has bays 1 to 24.

### Two directories with the same number

Some devices have two directories with the same number in `slot`.

| Product | Slot | Directories | The one with the light |
|---------|------|-------------|------------------------|
| H10, H20, H30 | 4, 5, 6, 7 | `4` and `12`, `5` and `13`, `6` and `14`, `7` and `15` | `12`, `13`, `14`, `15` |
| V260 | 12 | `12` and `slot12` | `slot12` |

One of the two is a slot that the device marks as invalid. The kernel gives it the number of its position, and a
different slot reports the same number. The invalid slot has no text on these products, so the kernel also uses the
position as the name of its directory. The directory whose name is not the number is therefore the right one.

## An F-series

All bays have NVMe drives and there is no SES device. The BMC has a command for the blue light and a command for the
yellow light of a bay. The data of both commands is 1, the number of the bay, and 1 for on or 0 for off.

| What | Command | Data for bay 7 |
|------|---------|----------------|
| On | `0x22` of netfn `0x3C` | `01 07 01` |
| Off | `0x22` of netfn `0x3C`, and then `0x39` of netfn `0x3C` | `01 07 00` |

`0x22` is the blue light, which shows where a drive is. `0x39` is the yellow light, which is for a drive that has failed.
The library never turns on the yellow light, but it turns it off together with the blue one.

On an HA system the BMC can refuse the command on one of the two controllers with the code `0xD4`. `set_identify` then
raises `LightRefusedError`, and the caller must ask the other controller. The library does not know about the other
controller.

## An R30 and an R60

The BMC of these systems has no command for a light. The lights are bits in the registers of a light controller, and the
BMC can write to such a register through an I2C bus. The entry of the platform has the address of the controller, the
register and the bits for each bay.

Several bays are in one register. The library reads the register, changes the bits of one bay and writes it again, so
the other lights stay as they are. Two changes at the same time could undo each other, so the caller must do one after
the other.

These are the steps to turn on the light of bay 7 of an R30, whose bit is `0x02` at the controller `0xC0`:

1. Write `0x04` to register `0x04` of `0xE6`. This is a switch, and the light controllers are behind its channel 4.
2. Read register `0x42` of `0xC0`. It has the lights that are on now.
3. Write the value with bit `0x02` to register `0x3C`. The BMC now controls the light, and the drive does not.
4. Write the same value to register `0x42`. The light blinks.

To turn it off, the library writes register `0x42` first and `0x3C` after it.

An R60 has no register like `0x3C`, and each of its bays has two bits. Its first step is to write `0x01` to register
`0xD1` of `0x20`, because the BMC does not change the lights before that.

The vendor of the R30 also stops the sensor scan of the BMC before it changes a light. Never do this. No command is
known that starts the scan again, and all sensors keep their last value until the BMC restarts. NAS-131568 is the ticket
for it.

## How to check a light

The bays of an SES device show their light in `Bay.light_is_on`, so a second snapshot shows if the command worked.

```python
set_identify(bay, on=True)
after = resolve(take_snapshot())
print([bay.number for bay in after.enclosures[0].bays if bay.light_is_on])
```

`light_is_on` is always `None` on an F-series, an R30 and an R60, because `enclosure2.query` does not show it there.
Look at the front of the system.
