from __future__ import annotations

from enum import IntEnum

__all__ = (
    "ADDITIONAL_STATUS_PAGE",
    "CONFIGURATION_PAGE",
    "DESCRIPTOR_PAGE",
    "RECEIVE_DIAGNOSTIC",
    "SCSI_PROTOCOL_ATA",
    "SCSI_PROTOCOL_FCP",
    "SCSI_PROTOCOL_PCIE",
    "SCSI_PROTOCOL_SAS",
    "SLOT_IDENTIFY",
    "SLOT_NOT_INSTALLED",
    "SLOT_OK",
    "STATUS_PAGE",
    "SUPPORTED_PAGES_PAGE",
    "SYSFS_FILE_LENGTH",
    "ElementType",
)

# The command and the protocols are from include/scsi/scsi_proto.h. SCSI_PROTOCOL_PCIE is from drivers/scsi/ses.c.
RECEIVE_DIAGNOSTIC = 0x1C
SCSI_PROTOCOL_FCP = 0x0
SCSI_PROTOCOL_SAS = 0x6
SCSI_PROTOCOL_ATA = 0x8
SCSI_PROTOCOL_PCIE = 0xB

# The page codes that drivers/scsi/ses.c and sg_ses.c of sg3_utils use.
SUPPORTED_PAGES_PAGE = 0x00
CONFIGURATION_PAGE = 0x01
STATUS_PAGE = 0x02
DESCRIPTOR_PAGE = 0x07
ADDITIONAL_STATUS_PAGE = 0x0A

# The bit in the four status bytes of a slot that says that its light is on, as in ses_get_locate of drivers/scsi/ses.c.
SLOT_IDENTIFY = 0x000200

# The first status byte is ENCLOSURE_STATUS_OK or ENCLOSURE_STATUS_NOT_INSTALLED of include/linux/enclosure.h.
SLOT_OK = 0x01000000
SLOT_NOT_INSTALLED = 0x05000000

# The text of a file in sysfs is never longer than one page of memory, as in sysfs_kf_seq_show of fs/sysfs/file.c.
SYSFS_FILE_LENGTH = 4096


class ElementType(IntEnum):
    """The element type codes in sg_ses.c of sg3_utils. include/linux/enclosure.h has some of them."""

    UNSPECIFIED = 0x00
    DEVICE_SLOT = 0x01
    POWER_SUPPLY = 0x02
    COOLING = 0x03
    TEMPERATURE_SENSOR = 0x04
    DOOR_LOCK = 0x05
    AUDIBLE_ALARM = 0x06
    ENCLOSURE_SERVICES_CONTROLLER_ELECTRONICS = 0x07
    SCC_CONTROLLER_ELECTRONICS = 0x08
    NONVOLATILE_CACHE = 0x09
    INVALID_OPERATION_REASON = 0x0A
    UNINTERRUPTIBLE_POWER_SUPPLY = 0x0B
    DISPLAY = 0x0C
    KEY_PAD_ENTRY = 0x0D
    ENCLOSURE = 0x0E
    SCSI_PORT_TRANSCEIVER = 0x0F
    LANGUAGE = 0x10
    COMMUNICATION_PORT = 0x11
    VOLTAGE_SENSOR = 0x12
    CURRENT_SENSOR = 0x13
    SCSI_TARGET_PORT = 0x14
    SCSI_INITIATOR_PORT = 0x15
    SIMPLE_SUBENCLOSURE = 0x16
    ARRAY_DEVICE_SLOT = 0x17
    SAS_EXPANDER = 0x18
    SAS_CONNECTOR = 0x19
