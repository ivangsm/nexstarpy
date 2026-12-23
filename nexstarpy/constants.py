"""Protocol constants and enumerations for the NexStar serial protocol."""

from enum import Enum, IntEnum

__all__ = [
    "Axis",
    "CommandPrefix",
    "CommandTerminator",
    "DEFAULT_TIMEOUT",
    "DeviceID",
    "GPSCommand",
    "LatitudeHemisphere",
    "LongitudeHemisphere",
    "MAX_RESPONSE_LENGTH",
    "Model",
    "PassThroughCommand",
    "RTCCommand",
    "RateMultiplier",
    "Revolution",
    "SlewDirection",
    "TrackingMode",
]


DEFAULT_TIMEOUT = 3.5
"""Worst-case hand control response timeout in seconds (protocol V1.2, page 8)."""

MAX_RESPONSE_LENGTH = 64
"""Maximum accepted response payload length, excluding the '#' terminator."""


class CommandPrefix(bytes, Enum):
    """Command prefixes from the NexStar Communication Protocol V1.2."""

    PASS_THROUGH = b"P"  # 0x50: Pass-through command prefix
    GET_POSITION_PRECISE = b"e"  # 0x65: Get precise RA/DEC (1.6+)
    GET_POSITION_STANDARD = b"E"  # 0x45: Get standard RA/DEC (1.2+)
    GET_AZM_ALT_PRECISE = b"z"  # 0x7A: Get precise AZM/ALT (2.2+)
    GET_AZM_ALT_STANDARD = b"Z"  # 0x5A: Get standard AZM/ALT (1.2+)
    GOTO_RA_DEC = b"R"  # 0x52: GOTO RA/DEC (1.2+)
    GOTO_PRECISE_RA_DEC = b"r"  # 0x72: Precise GOTO RA/DEC (1.6+)
    GOTO_AZM_ALT = b"B"  # 0x42: GOTO AZM/ALT (1.2+)
    GOTO_PRECISE_AZM_ALT = b"b"  # 0x62: Precise GOTO AZM/ALT (2.2+)
    SYNC_RA_DEC = b"S"  # 0x53: Sync RA/DEC (4.10+)
    SYNC_PRECISE_RA_DEC = b"s"  # 0x73: Precise Sync RA/DEC (4.10+)
    SET_TRACKING_MODE = b"T"  # 0x54: Set tracking mode (1.6+)
    GET_TRACKING_MODE = b"t"  # 0x74: Get tracking mode (2.3+)
    SET_LOCATION = b"W"  # 0x57: Set location (2.3+)
    GET_LOCATION = b"w"  # 0x77: Get location (2.3+)
    SET_TIME = b"H"  # 0x48: Set time (2.3+)
    GET_TIME = b"h"  # 0x68: Get time (2.3+)
    GET_VERSION = b"V"  # 0x56: Get version (1.2+)
    CANCEL_GOTO = b"M"  # 0x4D: Cancel GOTO (1.2+)
    GET_MODEL = b"m"  # 0x6D: Get model (2.2+)
    ECHO = b"K"  # 0x4B: Echo (1.2+)
    IS_ALIGNMENT_COMPLETE = b"J"  # 0x4A: Check alignment status (1.2+)
    GOTO_IN_PROGRESS = b"L"  # 0x4C: Check GOTO status (1.2+)


class DeviceID(IntEnum):
    """Device identifiers used by pass-through commands."""

    AZM_RA_MOTOR = 0x10  # 16: AZM/RA motor controller
    ALT_DEC_MOTOR = 0x11  # 17: ALT/DEC motor controller
    GPS_UNIT = 0xB0  # 176: GPS unit
    RTC = 0xB2  # 178: Real-Time Clock (CGE only)


class PassThroughCommand(IntEnum):
    """Common pass-through command identifiers."""

    GET_VERSION = 0xFE  # 254: Get device version


class GPSCommand(IntEnum):
    """GPS unit command identifiers (device 176)."""

    GET_LATITUDE = 0x01
    GET_LONGITUDE = 0x02
    GET_DATE = 0x03
    GET_YEAR = 0x04
    GET_TIME = 0x33  # 51
    IS_LINKED = 0x37  # 55


class RTCCommand(IntEnum):
    """Real-Time Clock command identifiers (device 178, CGE only)."""

    GET_DATE = 0x03
    GET_YEAR = 0x04
    GET_TIME = 0x33  # 51
    SET_DATE = 0x83  # 131
    SET_YEAR = 0x84  # 132
    SET_TIME = 0xB3  # 179


class SlewDirection(IntEnum):
    """Direction codes used by variable and fixed rate slewing."""

    POSITIVE = 0x06  # 6: Variable positive direction
    NEGATIVE = 0x07  # 7: Variable negative direction
    POSITIVE_FIXED = 0x24  # 36: Fixed positive direction
    NEGATIVE_FIXED = 0x25  # 37: Fixed negative direction


class Axis(IntEnum):
    """Axis identifiers used by slewing commands."""

    AZM_RA = 0x10  # 16: AZM/RA axis
    ALT_DEC = 0x11  # 17: ALT/DEC axis


class TrackingMode(IntEnum):
    """Tracking modes supported by the hand control."""

    OFF = 0
    ALT_AZ = 1
    EQ_NORTH = 2
    EQ_SOUTH = 3


class LatitudeHemisphere(IntEnum):
    """Latitude hemisphere indicators."""

    NORTH = 0
    SOUTH = 1


class LongitudeHemisphere(IntEnum):
    """Longitude hemisphere indicators."""

    EAST = 0
    WEST = 1


class CommandTerminator:
    """Protocol response terminator."""

    END = b"#"  # 0x23: Command termination character


class Revolution:
    """Position resolution constants for standard and precise commands."""

    STANDARD = 0x10000  # 65536: 16-bit resolution
    PRECISE = 0x1000000  # 16777216: 24-bit resolution
    PRECISE_SHIFT = 8  # Precise values occupy the upper 24 bits of 32 bits


class RateMultiplier:
    """Slew rate conversion constants."""

    VARIABLE = 4  # Variable rates are transmitted multiplied by 4
    MIN_VARIABLE_RATE = 0.0
    MAX_VARIABLE_RATE = 150.0
    MIN_FIXED_RATE = 0
    MAX_FIXED_RATE = 9


class Model(IntEnum):
    """Telescope models reported by the Get Model command."""

    GPS_SERIES = 1
    I_SERIES = 3
    I_SERIES_SE = 4
    CGE = 5
    ADVANCED_GT = 6
    SLT = 7
    CPC = 9
    GT = 10
    SE_4_5 = 11
    SE_6_8 = 12
