# How to add a platform

This page has the steps from a new box in the lab to a tested entry. [platforms.md](platforms.md) explains each field of
an entry. The example is the ES102, which is a JBOD. A shelf that is connected through the network is a JBOF, and
[jbof.md](jbof.md) has the steps for it.

## 1. Find out what the box says

Connect the box to a TrueNAS system and run this as root:

```python
from truenas_pyenclosure.snapshot import take_snapshot

snapshot = take_snapshot()
print(snapshot.product_name)
for device in snapshot.devices:
    print(device.address, f"{device.vendor} {device.product}", device.ses.identifier)
    for slot, drive in sorted(device.drives.items()):
        print("    slot", slot, drive)
```

```
TRUENAS-M60-HA
2:0:1:0 HGST H4102-J 5000cca000000001
    slot 0 None
    slot 1 None
    ...
```

A JBOD is recognized by the name of its device, which is `HGST H4102-J` here. A controller is recognized by the product
name. Ask if the box is also sold with a different name in its firmware, and put each name in the entry.

## 2. Find out which slot is which bay

The platform team has this list. Check it on the hardware, because the user pulls drives by these numbers.

1. Put one drive in bay 1 and run the commands from step 1 again. The slot that has a drive now is the slot of bay 1.
2. Do the same for the first and the last bay of each row, and for some bays between them.
3. When the numbers do not count in one direction, check each bay.

Many boxes start at slot 0 and some start at slot 1. This is the most common mistake, and it moves each drive by one
bay.

Also find out which bays have an identify light and on which side each bay is. When the bays have NVMe drives without an
SES device, ask the vendor how the BMC changes the lights. [identify.md](identify.md) explains the ways that the library
knows.

## 3. Write the entry

Put it in the file of its family in `truenas_pyenclosure/platforms`. All JBODs are in `jbods.py`.

```python
ES102 = Jbod(
    model="ES102",
    bays=SesBays(names=("HGST H4102-J",), side=Side.TOP, slots=in_order(range(1, 103), first_slot=0)),
)
```

Then add it to `JBODS` or `CONTROLLERS` in `catalog.py`. Nothing else in the library changes. When you want to change
`resolve.py` for one product, look for a field that says what is different, or add one.

A model that has the same bays as another model needs no new entry. Add its name to `models`.

[platforms.md](platforms.md) says which kind of bays to use when the drives are NVMe drives without an SES device. When
the box reports something that is wrong, [quirks.md](quirks.md) says what to do.

## 4. Add a capture

Run `tools/capture.py` on the system, and then use `tools/scrub.py` to remove the private values. The README explains
both.

The capture has the answer of `enclosure2.query`, and the tests trust this answer. Compare each bay of it with the
hardware before you add the file.

## 5. Run the tests

`pytest` checks the new entry without more work.

| Test | What it finds |
|------|---------------|
| `test_each_enclosure_is_the_same_as_in_middleware` | A bay with a different drive, status, light or side than in the capture. It also runs for each other capture, so it finds a change that breaks a different product. |
| `test_each_bay_has_one_number` | A bay that is missing or that is there two times |
| `test_no_slot_has_two_bays` | A slot that two bays use |
| `test_each_model_has_one_entry_for_each_version` | A model that is already in a different entry |
| `test_no_name_is_the_name_of_two_jbods_or_of_a_jbod_and_a_controller` | A device name that is already in a different entry |
| `test_each_model_is_in_a_capture` | A model without a capture |

## 6. Test on the hardware

A test cannot see the box. Turn on the light of some bays with `set_identify` and look at the box, and pull a drive to
see that the right bay becomes empty.
