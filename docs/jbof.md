# How a JBOF works

This page explains how the library reads a JBOF, turns on its lights and connects its drives, and how to add a new one.
[platforms.md](platforms.md) explains the systems and the JBODs.

## What is different about a JBOF

A JBOD and a JBOF are both boxes with only drives. The letters stand for "just a bunch of disks" and "just a bunch of
flash".

| | JBOD | JBOF |
|---|---|---|
| Example | ES102 | ES24N |
| How the drives are connected | SAS cable | Network cable, and the drives use NVMe over RDMA |
| How the box says what it has | SES pages through the same cable | Its own web server on the management network |
| What the library needs | Nothing | The addresses, a user name and a password |
| How a drive is found in its bay | By the slot number that the kernel gives | By the serial number of the drive |

A JBOF is not part of `resolve(take_snapshot())`, because it needs a login and can be slow to answer. It has its own
functions, and the result is the same `Enclosure` with the same bays and sensors.

## The four steps

```python
from truenas_pyenclosure.jbof import open_jbof, resolve_jbof
from truenas_pyenclosure.snapshot import rdma_drives

shelf = open_jbof(("192.0.2.1", "192.0.2.2"), "Admin", "password")
capture = shelf.read()
enclosure = resolve_jbof(capture, rdma_drives(), identifier=capture.identifier)
for bay in enclosure.bays:
    print(bay.number, bay.drive, bay.light_is_on)

shelf.set_identify(7, on=True)
```

| Step | What it does |
|------|--------------|
| `open_jbof` | Finds out which product is at the addresses |
| `shelf.read()` | Copies what the JBOF says about itself. It does not know what it means. |
| `rdma_drives()` | Reads the serial number of each NVMe drive that this system reaches through RDMA |
| `resolve_jbof` | Puts both together. It does no I/O, so a test can use a saved copy. |

`capture.identifier` is the UUID that the JBOF reports now. It changes when somebody resets the configuration of the
JBOF. The caller gives the identifier of the enclosure to `resolve_jbof`, so it can keep the old one and the user still
sees the same enclosure.

Open the JBOF again for each operation. The library keeps no connection and no password, so a changed password or a
replaced controller works at once and there is nothing to close.

## Connecting the drives

A system can only use the drives of a JBOF after both ends of the network cable have an address. The library sets up the
end at the JBOF. The caller chooses the addresses, sets up its own end and connects the drives.

```python
for number, port in enumerate(shelf.ports()):
    shelf.set_port(port.name, address=f"169.254.20.{number * 4 + 1}", netmask="255.255.255.252", mtu=5000)
```

| Function | What it does | How long it can take |
|----------|--------------|----------------------|
| `ports()` | Reads the name, the MAC address, the IPv4 addresses and the link of each port. The order is always the same, so the caller can number the ports. | About a second |
| `set_port()` | Turns a port on and gives it a fixed address | |
| `reset_port()` | Takes the fixed address and the MTU away again | |
| `management_addresses()` | Reads the addresses of all controllers. With one address the caller can find the other one. | About a second |
| `drive_names()` | Reads the NVMe name (NQN) of each drive that is on | |
| `set_drive_power()` | Turns the power of one drive on or off | Up to a minute |
| `restart_data_path()` | Restarts everything between the ports and the drives | Up to 90 seconds |

**Do not call `set_port`, `reset_port`, `restart_data_path` or `set_drive_power` while a system uses the drives.** They
change or stop the connection between the drives and each system.

A change is sent once. When there is an error, read the JBOF again to see if it did the change.

### Workarounds

Sometimes the drives cannot be connected although every setting is right. `shelf.workarounds` says what the caller must
then do, with the reason. A JBOF that does not need a workaround does not list it.

| Workaround | When | What the caller does |
|------------|------|----------------------|
| `RESTART_DATA_PATH` | The system reaches no port after all ports got their addresses | Call `restart_data_path`, wait 30 seconds and try once more |
| `POWER_CYCLE_MISSING_DRIVES` | A drive is in `drive_names`, but `nvme discover` does not show it on one of the systems | Turn the power of the drive off and on, and wait 30 seconds |

The ES24N needs both. The wait is necessary because the shelf answers before its ports work again.

## When something is wrong

Each error of a JBOF is a `JbofError`. `rdma_drives` raises `OSError` when it cannot read a file of the kernel.

| Error | What happened |
|-------|---------------|
| `NoAnswerError` | Nothing answers at any of the addresses |
| `LoginError` | The user name or the password is wrong. An ES24N needs no login to say what it is, so this can come from the first request after `open_jbof`. |
| `RequestRefusedError` | The JBOF answered that it did not do what it was asked |
| `NotFoundError` | The JBOF does not have the part that the request is about, such as a bay 99. It is also a `RequestRefusedError`. |
| `BadAnswerError` | The JBOF sent something that the library does not understand |
| `UnknownJbofError` | Something answers, but it is not a JBOF that the library knows |

When the addresses give different errors, the error is the one that helps most, and its text has all of them. A wrong
password on one address is more important than no answer on the other one.

## The ES24N

The ES24N has 24 bays on its front and two controllers with the names IOM1 and IOM2. Each IOM has its own address, and
both know everything about the shelf.

The vendor calls the shelf `VDS2249R`. The complete name is not the same on each shelf. `VDS2249R-WA-01` and
`VDS2249R2-CH-01` are both an ES24N.

### Redfish

The IOM speaks Redfish, which is a standard for managing servers with a web server that sends JSON. There are only two
kinds of requests. GET reads a document and POST changes one.

| Document | What it says |
|----------|--------------|
| `/redfish/v1` | The UUID of the shelf and the name of the product. It needs no login. |
| `/redfish/v1/Chassis/2U24` | The model. It is only read when the name of the product is not `ves-vds2249r-RFlex`. |
| `/redfish/v1/Chassis/2U24/Drives` | Each bay, with its light and the serial number of its drive |
| `/redfish/v1/Chassis/2U24/PowerSubsystem` | The power supplies |
| `/redfish/v1/Chassis/2U24/Sensors` | The temperatures and the voltages |
| `/redfish/v1/Chassis/2U24/ThermalSubsystem` | The fans |
| `/redfish/v1/Managers` | The IOMs |
| `/redfish/v1/Managers/IOM1/EthernetInterfaces` | The management ports of an IOM |
| `/redfish/v1/Chassis/IOM1/NetworkAdapters/1/NetworkDeviceFunctions` | The ports of an IOM for the drives |

A port has its own document, which is `EthernetInterfaces/1` below its name in the last list. The library calls it
`IOM1/Ethernet1`.

You can read each of them by hand. `$expand` puts all members of a list into one answer. The library does not use it for
the management ports, because it adds a second port with the address 169.254.1.1 that is not in the list.

```sh
curl -k -u Admin 'https://192.0.2.1/redfish/v1/Chassis/2U24/Drives?$expand=*'
```

`-k` means that the certificate is not checked, and the library does not check it either. The shelf made its certificate
itself, so nothing can say if it is the right one.

### Two IOMs

`open_jbof` asks both IOMs at the same time and uses the one that answers first. An IOM that is dead costs no time this
way. All documents then come from one IOM, one after the other, because the shelf is not faster when it gets several
requests at the same time. When this IOM fails or refuses the login, the library reads everything from the other
one, also the UUID.

A light or any other setting is changed through the IOM that answered first, also when it is about the other IOM. The
request is sent once, because the shelf can have done it even when there is an error. Only when this IOM refuses the
login, the request goes to the other one.

We did not see two IOMs with a different password or a different UUID. We expect that it can happen when an IOM was
replaced.

### Why few requests are important

The shelf closes the connection after each answer. Making a new connection is most of the time of a request, because the
shelf is slow at the encryption. Do not add a request to `open_jbof` or `read` when a document that is already read has
the same information.

### Example, which drive is in bay 7

1. The shelf says that bay 7 has a drive with the serial number `X0000001`.

   ```
   /redfish/v1/Chassis/2U24/Drives/7
       "Id": "7", "SerialNumber": "X0000001", "Status": {"State": "Enabled"}
   ```

2. The kernel has an NVMe controller with the same serial number, and it is connected through RDMA.

   ```
   /sys/class/nvme/nvme4/serial       X0000001
   /sys/class/nvme/nvme4/transport    rdma
   ```

3. The drive is the first namespace of this controller, so `nvme4n1` is in bay 7.

A bay is shown as empty when this system does not use its drive, also when the shelf says that there is one. The state
of the drive in the shelf must also not be `Absent`.

### The words of the status

`enclosure2.query` shows the words of SES for each enclosure, so the words of Redfish are replaced.

| Redfish | `enclosure2.query` |
|---------|--------------------|
| `State` is `Absent` | `Not installed` |
| `Health` is `OK` | `OK` |
| `Health` is `Warning` | `Noncritical` |
| `Health` is `Critical` | `Critical` |
| Anything else | `Unknown` |

A bay does not use this table. Its status is `OK` when it has a drive and `Not installed` when it is empty.

## Where the code is

```
truenas_pyenclosure/
    redfish.py              sends a GET or a POST, and knows no product
    jbof/
        types.py            what each JBOF can do
        products.py         the list of the products, open_jbof and resolve_jbof
        es24n/
            shelf.py        chooses the IOM and sends the changes
            documents.py    reads the documents of one IOM
            resolve.py      gives the documents of an ES24N a meaning, no I/O
            product.py      the entry in the list of the products
```

Only `jbof/es24n` knows that there is Redfish, an IOM or a document. The other code sees a `Shelf` that can be read and
that has lights, ports and drives.

## How to add a JBOF

1. Make a directory next to `es24n`. Write a class with everything that `Shelf` in `types.py` has, a function that opens
   it and a function that makes an `Enclosure` from what was read. When the JBOF speaks Redfish, use `RedfishClient`.
   When it does not, write a client for it in the same directory.
2. The function that opens it must raise one of the errors above when the JBOF at the address is a different product.
   `open_jbof` then asks the next product.
3. Put the two functions into a `Product`, and add it to `PRODUCTS` in `products.py`.
4. Add the documents to `tools/capture.py` and make a capture. Then use `tools/scrub_jbof.py` to remove the private
   values and put the file in `tests/captures/jbof`. The tool keeps only the keys in `KEPT_KEYS`, so add the keys that
   the new product needs.
5. Compare the bays of the capture with the hardware. Turn on some lights and look at the box.

`tests/test_jbof.py` has a small product that has no Redfish. It shows the least that a product needs, and it fails when
the shared code expects something that only the ES24N has.
