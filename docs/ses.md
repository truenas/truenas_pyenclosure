# How an enclosure talks

This page explains what an enclosure says about itself and how the `ses` package reads it. You do not need to know SCSI.

## The words

| Word | Meaning |
|------|---------|
| Enclosure | A box with drive bays, fans, power supplies and sensors. It can be the TrueNAS system itself or a JBOD. |
| SES | SCSI Enclosure Services, the standard that says how an enclosure reports its parts. |
| SES device | The chip or the driver that answers for an enclosure. Linux shows it as a SCSI device with a `/dev/sg` file. One enclosure can have more than one. |
| Element | One part that has a status, such as a slot, a fan or a temperature sensor. |
| Overall element | An extra element before the elements of each type. It stands for all of them. |
| Page | One answer from the device. Each kind of page has a number. |
| Slot number | The number that the enclosure gives to a drive bay. It is not always the number that is printed on the front. |

## The pages

The library asks for five pages. Each one is a list of bytes.

| Page | What it says |
|------|--------------|
| `0x00` | Which pages the device supports |
| `0x01` | Which types of elements there are, how many of each and in which order |
| `0x02` | The status of each element |
| `0x07` | A text for each element, such as `Fan 1` |
| `0x0A` | More about some elements. The library takes only the slot number from it. |

Page `0x01` is the key to the others. Pages `0x02` and `0x07` have no names or types in them. They have one entry for each
element, in the order that page `0x01` gives.

The first four bytes of each page are its number, one byte that depends on the page, and the length of the rest in two
bytes. Some enclosures send more bytes after the end of the page. The library ignores these bytes, but a page that is
shorter than its length is an error.

## A real example

These pages are from the drive slots of a MINI-3.0-X+. They are in `tests/captures/mini_3_0_x_plus.json`.

### Page 0x01, what the enclosure has

```
01 00 00 3b 00 00 00 00
11 00 01 24 30 00 00 00 00 00 00 01 41 48 43 49 20 20 20 20
53 47 50 49 4f 20 45 6e 63 6c 6f 73 75 72 65 20 32 2e 30 30
17 08 00 0b 44 72 69 76 65 20 53 6c 6f 74 73
```

| Bytes | Meaning |
|-------|---------|
| `01` | This is page `0x01` |
| `00` | There are no more enclosures inside this one |
| `00 3b` | 59 bytes come after this |
| `00 00 00 00` | A counter that changes when the list of elements changes |
| `11 00 01 24` | The description of the enclosure. It has `01` type of element, and `0x24` bytes come after this. |
| `30 00 00 00 00 00 00 01` | The identifier of the enclosure |
| `41 48 ... 30 30` | The vendor `AHCI`, the product `SGPIO Enclosure` and the version `2.00` as text |
| `17 08 00 0b` | The type is `0x17`, which is a drive slot. There are `08` of them, and the name of the type has `0x0b` bytes. |
| `44 72 ... 74 73` | The name of the type, `Drive Slots` |

Now we know that the other pages have nine entries. The first one is the overall element, and then there are eight
slots.

### Page 0x02, how each element is

```
02 00 00 28 00 00 00 00
00 00 00 00
01 00 00 00   01 00 00 00   01 00 00 00   01 00 00 00
01 00 00 00   01 00 00 00   01 00 00 00   05 00 00 00
```

Each element has four bytes. The first byte is the status, and the other three depend on the type.

| Number | Bytes | Meaning |
|--------|-------|---------|
| 0 | `00 00 00 00` | The overall element, `Unsupported` |
| 1 to 7 | `01 00 00 00` | A slot that is `OK` |
| 8 | `05 00 00 00` | A slot that is `Not installed`, so it has no drive |

`Element.number` in the library is the number in this table. `enclosure2.query` shows the same number for each element
that is not a drive slot.

The three other bytes have the details. For a slot, bit `0x02` of the third byte says that the identify light is on.
For a temperature sensor, the third byte is the temperature plus 20 degrees. `element_reading` knows these rules.

### Page 0x0A, which slot number an element has

```
0a 00 00 64 00 00 00 00
18 0a 01 01 00 00 00 00 00 00 00 00
18 0a 01 02 00 00 00 01 00 00 00 00
...
```

| Bytes | Meaning |
|-------|---------|
| `18` | The `1` says that this entry names its element, and the `8` says that the drive uses SATA |
| `0a` | 10 bytes come after this |
| `01` | The next number also counts the overall elements. Many other enclosures have `00` here, and then it does not. |
| `01` | This is about element 1 |
| `00 00 00 00` | Element 1 is slot 0 |

The second entry says that element 2 is slot 1.

## Which slot number a bay has

The slot number is the most important value in this library. The status, the drive and the light of a bay all come from
it, so a wrong number shows the wrong drive to the user. Three bays have a [quirk](quirks.md) that takes the status from
a different slot.

1. When page `0x0A` has a valid number for a slot, that number is used.
2. When it has none, the position of the slot is used. The first slot is 0.
3. When the position of a slot is already the number of a different slot, the slot gets no number.

The first two rules are the rules of the Linux kernel, in `drivers/scsi/ses.c` and `drivers/misc/enclosure.c`. The kernel
uses the same number to link a slot to its drive and to its light. The tests check that the library and the kernel have
the same numbers in each capture.

An enclosure can mark an entry as not valid with bit `0x80` of the first byte.

- An X20 does this for each empty bay. The bay is real, so it needs rule 2.
- A V260 has two SES devices for its front bays, and each one marks the slots of the other one.
- The HBA of an H-series does it for some slots, and their positions repeat valid numbers. This is why rule 3 is
  necessary.

`Element.slot_reported` says if the number came from rule 1.

## What can go wrong

| What happens | What the library does |
|--------------|-----------------------|
| The device does not answer or refuses a page that it lists | `read_pages` raises `OSError` |
| The device does not list page `0x07` or `0x0A` | It leaves the page out. The elements have no text, or the slots get their positions. |
| The device sends a different page, for example because it is busy | `parse_device` raises `PageError` |
| A page is too short, or two pages do not agree | `parse_device` raises `PageError` |
| Two slots report the same number | `parse_device` raises `PageError` |

An error for one device is better than a wrong drive in a bay.
