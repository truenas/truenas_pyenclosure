from __future__ import annotations

import errno
import os
from pathlib import Path

from truenas_pyipmi.constants import CC_INSUFFICIENT_PRIVILEGE
from truenas_pyipmi.errors import CompletionError
from truenas_pyipmi.i2c import read_register, store_register, write_register
from truenas_pyipmi.transport import open_bmc, send_command

from truenas_pyenclosure.bays import Bay, SesSlot
from truenas_pyenclosure.errors import LightRefusedError, NoLightError
from truenas_pyenclosure.platforms.types import CommandLights, RegisterLights

__all__ = ("set_command_light", "set_identify", "set_register_light", "set_ses_light")


def set_ses_light(slot: SesSlot, *, on: bool, root: Path = Path("/")) -> None:
    """Write the `locate` file of a slot. The kernel then sends the command to the enclosure.

    The slot is on the device that has the drive. This is not always the device that identifies the enclosure.
    """
    device, number = slot.device, slot.element.slot
    if number is None or number not in device.directories:
        raise FileNotFoundError(errno.ENOENT, f"{device.address} has no directory for slot {number}")
    fd = os.open(root / "sys/class/enclosure" / device.address / device.directories[number] / "locate", os.O_WRONLY)
    try:
        os.write(fd, b"1" if on else b"0")
    finally:
        os.close(fd)


def set_command_light(fd: int, lights: CommandLights, bay: int, *, on: bool) -> None:
    """Turn on the blue light of a bay, or turn off its blue and its yellow light."""
    for command in (lights.identify,) if on else (lights.identify, lights.fault):
        try:
            send_command(fd, lights.netfn, command, bytes((1, bay, on)))
        except CompletionError as error:
            if error.code == CC_INSUFFICIENT_PRIVILEGE:
                raise LightRefusedError(f"the BMC does not let this system change the light of bay {bay}") from error
            raise


def set_register_light(fd: int, lights: RegisterLights, bay: int, *, on: bool) -> None:
    """Change the bits of one bay, and keep the bits of the other bays that are in the same register."""
    controller, register, bits = lights.registers[bay]
    write_register(fd, lights.bus, *lights.prepare)
    value = read_register(fd, lights.bus, controller, register)
    value = value | bits if on else value & ~bits
    registers = [register]
    if lights.takeover_register is not None:
        # The BMC takes the light before it turns it on, and gives it back to the drive after it turned it off.
        registers.insert(0 if on else 1, lights.takeover_register)
    for each in registers:
        store_register(fd, lights.bus, controller, each, value)


def set_identify(bay: Bay, *, on: bool, root: Path = Path("/")) -> None:
    """Turn the identify light of a bay on or off. This needs root.

    Take a new snapshot for each call, because an enclosure that somebody connects again can have a new address. Do not
    change two lights of one system at the same time, because several lights can be in one register.

    Raise `NoLightError` when the bay has no light, and `LightRefusedError` when the BMC does not let this system change
    it. Raise `OSError` or `truenas_pyipmi.errors.IpmiError` when the enclosure or the BMC does not answer.
    """
    if bay.ses_slot is not None and bay.can_identify:
        set_ses_light(bay.ses_slot, on=on, root=root)
        return
    if bay.bmc_lights is None:
        raise NoLightError(f"bay {bay.number} has no identify light")
    with open_bmc(str(root / "dev/ipmi0")) as fd:
        if isinstance(bay.bmc_lights, CommandLights):
            set_command_light(fd, bay.bmc_lights, bay.number, on=on)
        else:
            set_register_light(fd, bay.bmc_lights, bay.number, on=on)
