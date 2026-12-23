"""Serial interface for Celestron NexStar telescopes (protocol V1.2)."""

import datetime
import math
import threading
import time
from types import TracebackType

import serial

from . import constants
from .exceptions import (
    CommunicationError,
    InvalidDeviceError,
    InvalidLocationError,
    InvalidParameterError,
    InvalidPositionError,
    InvalidSlewParameter,
    InvalidSlewRate,
    InvalidTimeError,
    InvalidTrackingMode,
    ProtocolError,
)

_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_TIME_VALUES = 8


class NexStar:
    """Synchronous serial client for the NexStar hand control protocol."""

    def __init__(self, port: str, timeout: float = constants.DEFAULT_TIMEOUT) -> None:
        """Open the serial port using the fixed 9600 8N1 protocol settings.

        Args:
            port: Serial device path (for example ``/dev/ttyUSB0`` or ``COM3``).
            timeout: Maximum time in seconds to wait for a complete response.

        Raises:
            InvalidParameterError: If ``timeout`` is not a positive finite number.
            CommunicationError: If the serial port cannot be opened.
        """
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise InvalidParameterError("timeout must be a positive number")
        timeout_value = float(timeout)
        if not math.isfinite(timeout_value) or timeout_value <= 0:
            raise InvalidParameterError("timeout must be a positive finite number")

        try:
            self._serial = serial.Serial(
                port=port,
                baudrate=9600,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=timeout_value,
            )
        except serial.SerialException as exc:
            raise CommunicationError(f"Failed to open serial port {port!r}: {exc}") from exc

        self._timeout = timeout_value
        self._lock = threading.Lock()
        self._closed = False

    @property
    def is_open(self) -> bool:
        """Return whether the serial connection is open."""
        return not self._closed

    def __enter__(self) -> "NexStar":
        """Enter a context manager and return this client."""
        if self._closed:
            raise CommunicationError("Serial connection is closed")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the serial connection when leaving a context manager."""
        self.close()

    def close(self) -> None:
        """Close the serial connection. Calling it multiple times is safe."""
        with self._lock:
            if self._closed:
                return
            try:
                self._serial.close()
            except serial.SerialException as exc:
                raise CommunicationError(f"Failed to close serial port: {exc}") from exc
            finally:
                self._closed = True

    # region Communication helpers

    @staticmethod
    def _validate_coordinate(value: float, name: str) -> float:
        """Validate a coordinate expressed in degrees within [0, 360)."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise InvalidPositionError(f"{name} must be a number")
        result = float(value)
        if not math.isfinite(result):
            raise InvalidPositionError(f"{name} must be finite")
        if not 0.0 <= result < 360.0:
            raise InvalidPositionError(f"{name} must be in the range [0, 360)")
        return result

    @staticmethod
    def _validate_slew_rate(
        rate: float,
        *,
        maximum: float,
        integer_only: bool,
    ) -> float:
        """Validate a slew rate value and return it as a float."""
        if isinstance(rate, bool) or not isinstance(rate, (int, float)):
            raise InvalidSlewRate("Slew rate must be a number")
        if integer_only and not isinstance(rate, int):
            raise InvalidSlewRate("Fixed slew rate must be an integer")
        value = float(rate)
        minimum = (
            constants.RateMultiplier.MIN_FIXED_RATE
            if integer_only
            else constants.RateMultiplier.MIN_VARIABLE_RATE
        )
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise InvalidSlewRate(f"Slew rate must be between {minimum:g} and {maximum:g}")
        return value

    @staticmethod
    def _validate_location_angle(
        degrees: int,
        minutes: int,
        seconds: int,
        *,
        maximum_degrees: int,
        name: str,
    ) -> None:
        """Validate one latitude or longitude component."""
        for value, label in ((degrees, "degrees"), (minutes, "minutes"), (seconds, "seconds")):
            if isinstance(value, bool) or not isinstance(value, int):
                raise InvalidLocationError(f"{name} {label} must be an integer")
        if not 0 <= degrees <= maximum_degrees:
            raise InvalidLocationError(f"{name} degrees must be between 0 and {maximum_degrees}")
        if not 0 <= minutes <= 59:
            raise InvalidLocationError(f"{name} minutes must be between 0 and 59")
        if not 0 <= seconds <= 59:
            raise InvalidLocationError(f"{name} seconds must be between 0 and 59")
        if degrees == maximum_degrees and (minutes != 0 or seconds != 0):
            raise InvalidLocationError(
                f"{name} cannot exceed {maximum_degrees} degrees with minutes or seconds"
            )

    @staticmethod
    def _validate_time_data(
        time_data: tuple[int, int, int, int, int, int, int, int],
    ) -> tuple[int, int, int, int, int, int, int, int]:
        """Validate the eight fields of a Set Time payload."""
        if not isinstance(time_data, tuple) or len(time_data) != _TIME_VALUES:
            raise InvalidTimeError("time_data must be a tuple of 8 integers")
        for value in time_data:
            if isinstance(value, bool) or not isinstance(value, int):
                raise InvalidTimeError("All time_data fields must be integers")
        hour, minute, second, month, day, year, timezone, dst = time_data
        if not 0 <= hour <= 23:
            raise InvalidTimeError("hour must be between 0 and 23")
        if not 0 <= minute <= 59:
            raise InvalidTimeError("minute must be between 0 and 59")
        if not 0 <= second <= 59:
            raise InvalidTimeError("second must be between 0 and 59")
        if not 1 <= month <= 12:
            raise InvalidTimeError("month must be between 1 and 12")
        if not 0 <= year <= 99:
            raise InvalidTimeError("year must be between 0 and 99")
        try:
            datetime.date(2000 + year, month, day)
        except ValueError as exc:
            raise InvalidTimeError(f"Invalid calendar date: day={day}, month={month}") from exc
        if not 0 <= timezone <= 255:
            raise InvalidTimeError("timezone must be a byte between 0 and 255")
        if dst not in (0, 1):
            raise InvalidTimeError("dst must be 0 or 1")
        return time_data

    @staticmethod
    def _decode_ascii(response: bytes) -> str:
        """Decode an ASCII protocol response or raise ProtocolError."""
        try:
            return response.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ProtocolError(f"Response is not valid ASCII: {response!r}") from exc

    @staticmethod
    def _coerce_tracking_mode(mode: constants.TrackingMode | int) -> constants.TrackingMode:
        """Convert a mode value into TrackingMode or raise InvalidTrackingMode."""
        if isinstance(mode, bool):
            raise InvalidTrackingMode("Tracking mode must be a TrackingMode value between 0 and 3")
        try:
            return constants.TrackingMode(mode)
        except (TypeError, ValueError) as exc:
            raise InvalidTrackingMode(f"Invalid tracking mode: {mode!r}") from exc

    @staticmethod
    def _coerce_axis(axis: constants.Axis | int) -> constants.Axis:
        """Convert an axis value into Axis or raise InvalidSlewParameter."""
        if isinstance(axis, bool):
            raise InvalidSlewParameter("axis must be an Axis value")
        try:
            return constants.Axis(axis)
        except (TypeError, ValueError) as exc:
            raise InvalidSlewParameter(f"Invalid axis: {axis!r}") from exc

    @staticmethod
    def _coerce_direction(direction: constants.SlewDirection | int) -> constants.SlewDirection:
        """Convert a direction value into SlewDirection or raise InvalidSlewParameter."""
        if isinstance(direction, bool):
            raise InvalidSlewParameter("direction must be a SlewDirection value")
        try:
            return constants.SlewDirection(direction)
        except (TypeError, ValueError) as exc:
            raise InvalidSlewParameter(f"Invalid slew direction: {direction!r}") from exc

    @staticmethod
    def _coerce_device(device: constants.DeviceID | int) -> constants.DeviceID:
        """Convert a device identifier into DeviceID or raise InvalidDeviceError."""
        if isinstance(device, bool):
            raise InvalidDeviceError("device must be a DeviceID value")
        try:
            return constants.DeviceID(device)
        except (TypeError, ValueError) as exc:
            raise InvalidDeviceError(f"Invalid device identifier: {device!r}") from exc

    def _send_command(self, command: bytes, *, expected_length: int | None = None) -> bytes:
        """Send a command and read bytes until the '#' terminator.

        Args:
            command: Complete command bytes to write to the serial port.
            expected_length: If provided, the exact number of response bytes expected
                before the terminator. A mismatch raises ProtocolError.

        Returns:
            The response bytes without the '#' terminator.

        Raises:
            CommunicationError: On timeout, closed connection or serial I/O failure.
            ProtocolError: If the response is too long or has an unexpected length.
        """
        if self._closed:
            raise CommunicationError("Serial connection is closed")
        with self._lock:
            if self._closed:
                raise CommunicationError("Serial connection is closed")
            try:
                self._serial.reset_input_buffer()
            except serial.SerialException as exc:
                raise CommunicationError(f"Failed to clear input buffer: {exc}") from exc
            try:
                written = self._serial.write(command)
            except serial.SerialException as exc:
                raise CommunicationError(f"Serial write failed: {exc}") from exc
            if written != len(command):
                raise CommunicationError(
                    f"Serial write failed: wrote {written} of {len(command)} bytes"
                )

            deadline = time.monotonic() + self._timeout
            response = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CommunicationError(f"Command timeout after {self._timeout:g} seconds")
                self._serial.timeout = remaining
                try:
                    char = self._serial.read(1)
                except serial.SerialException as exc:
                    raise CommunicationError(f"Serial read failed: {exc}") from exc
                if char == constants.CommandTerminator.END:
                    result = bytes(response)
                    if expected_length is not None and len(result) != expected_length:
                        raise ProtocolError(
                            f"Expected {expected_length} response byte(s), got {len(result)}: "
                            f"{result!r}"
                        )
                    return result
                if not char:
                    raise CommunicationError(f"Command timeout after {self._timeout:g} seconds")
                response.extend(char)
                if len(response) > constants.MAX_RESPONSE_LENGTH:
                    raise ProtocolError(f"Response exceeds {constants.MAX_RESPONSE_LENGTH} bytes")

    @staticmethod
    def _pass_through_read(
        device: constants.DeviceID,
        command: int,
        response_length: int,
    ) -> bytes:
        """Build a pass-through read command used by GPS, RTC and device queries."""
        return bytes(
            [
                constants.CommandPrefix.PASS_THROUGH.value[0],
                0x01,
                device.value,
                command,
                0x00,
                0x00,
                0x00,
                response_length,
            ]
        )

    @staticmethod
    def _pass_through_write(
        header: int,
        device: constants.DeviceID,
        command: int,
        data: bytes,
    ) -> bytes:
        """Build a pass-through write command padded to the 8-byte wire format."""
        if len(data) > 4:
            raise InvalidParameterError("Pass-through write payload cannot exceed 4 bytes")
        return (
            bytes(
                [
                    constants.CommandPrefix.PASS_THROUGH.value[0],
                    header,
                    device.value,
                    command,
                ]
            )
            + data
            + bytes(4 - len(data))
        )

    @staticmethod
    def _hex_to_degrees(hex_str: str, precise: bool) -> float:
        """Convert a hexadecimal protocol position to degrees.

        Standard positions use four hex digits (16 bits). Precise positions use
        eight hex digits (32 bits), of which only the upper 24 bits are used.
        """
        expected_length = 8 if precise else 4
        if len(hex_str) != expected_length or any(char not in _HEX_DIGITS for char in hex_str):
            raise ProtocolError(
                f"Expected {expected_length} hexadecimal characters, got {hex_str!r}"
            )
        raw = int(hex_str, 16)
        if precise:
            scale = constants.Revolution.PRECISE << constants.Revolution.PRECISE_SHIFT
        else:
            scale = constants.Revolution.STANDARD
        return (raw / scale) * 360.0

    @staticmethod
    def _degrees_to_hex(degrees: float, precise: bool) -> str:
        """Convert degrees in [0, 360) to a protocol hexadecimal position."""
        value = NexStar._validate_coordinate(degrees, "degrees")
        if precise:
            raw = round(value / 360.0 * constants.Revolution.PRECISE)
            raw %= constants.Revolution.PRECISE
            return f"{raw << constants.Revolution.PRECISE_SHIFT:08X}"
        raw = round(value / 360.0 * constants.Revolution.STANDARD)
        raw %= constants.Revolution.STANDARD
        return f"{raw:04X}"

    @staticmethod
    def _three_bytes_to_degrees(response: bytes) -> float:
        """Convert a 3-byte GPS fraction of a revolution into degrees."""
        if len(response) != 3:
            raise ProtocolError(f"Expected 3 coordinate bytes, got {len(response)}")
        raw = (response[0] << 16) | (response[1] << 8) | response[2]
        return (raw / constants.Revolution.PRECISE) * 360.0

    # endregion

    # region Position commands

    def get_radec(self, precise: bool = False) -> tuple[float, float]:
        """Return the current RA/DEC coordinates in degrees."""
        prefix = (
            constants.CommandPrefix.GET_POSITION_PRECISE
            if precise
            else constants.CommandPrefix.GET_POSITION_STANDARD
        )
        response = self._send_command(prefix.value)
        parts = self._decode_ascii(response).split(",")
        if len(parts) != 2:
            raise ProtocolError(f"Expected two comma-separated values, got {response!r}")
        return (
            self._hex_to_degrees(parts[0], precise),
            self._hex_to_degrees(parts[1], precise),
        )

    def get_azm_alt(self, precise: bool = False) -> tuple[float, float]:
        """Return the current AZM/ALT coordinates in degrees."""
        prefix = (
            constants.CommandPrefix.GET_AZM_ALT_PRECISE
            if precise
            else constants.CommandPrefix.GET_AZM_ALT_STANDARD
        )
        response = self._send_command(prefix.value)
        parts = self._decode_ascii(response).split(",")
        if len(parts) != 2:
            raise ProtocolError(f"Expected two comma-separated values, got {response!r}")
        return (
            self._hex_to_degrees(parts[0], precise),
            self._hex_to_degrees(parts[1], precise),
        )

    # endregion

    # region GOTO and Sync commands

    def goto_radec(self, ra: float, dec: float, precise: bool = False) -> None:
        """Slew to RA/DEC coordinates expressed as degrees in [0, 360)."""
        ra_value = self._validate_coordinate(ra, "RA")
        dec_value = self._validate_coordinate(dec, "DEC")
        prefix = (
            constants.CommandPrefix.GOTO_PRECISE_RA_DEC
            if precise
            else constants.CommandPrefix.GOTO_RA_DEC
        )
        body = (
            f"{self._degrees_to_hex(ra_value, precise)},{self._degrees_to_hex(dec_value, precise)}"
        )
        self._send_command(prefix.value + body.encode("ascii"), expected_length=0)

    def goto_azm_alt(self, azm: float, alt: float, precise: bool = False) -> None:
        """Slew to AZM/ALT coordinates expressed as degrees in [0, 360)."""
        azm_value = self._validate_coordinate(azm, "AZM")
        alt_value = self._validate_coordinate(alt, "ALT")
        prefix = (
            constants.CommandPrefix.GOTO_PRECISE_AZM_ALT
            if precise
            else constants.CommandPrefix.GOTO_AZM_ALT
        )
        body = (
            f"{self._degrees_to_hex(azm_value, precise)},{self._degrees_to_hex(alt_value, precise)}"
        )
        self._send_command(prefix.value + body.encode("ascii"), expected_length=0)

    def sync_radec(self, ra: float, dec: float, precise: bool = False) -> None:
        """Sync the hand control to known RA/DEC coordinates in degrees."""
        ra_value = self._validate_coordinate(ra, "RA")
        dec_value = self._validate_coordinate(dec, "DEC")
        prefix = (
            constants.CommandPrefix.SYNC_PRECISE_RA_DEC
            if precise
            else constants.CommandPrefix.SYNC_RA_DEC
        )
        body = (
            f"{self._degrees_to_hex(ra_value, precise)},{self._degrees_to_hex(dec_value, precise)}"
        )
        self._send_command(prefix.value + body.encode("ascii"), expected_length=0)

    # endregion

    # region Tracking commands

    def set_tracking_mode(self, mode: constants.TrackingMode | int) -> None:
        """Set the tracking mode using a TrackingMode member or value 0-3."""
        mode_value = self._coerce_tracking_mode(mode)
        handler = bytes([mode_value.value])
        self._send_command(
            constants.CommandPrefix.SET_TRACKING_MODE.value + handler,
            expected_length=0,
        )

    def get_tracking_mode(self) -> constants.TrackingMode:
        """Return the current tracking mode."""
        response = self._send_command(
            constants.CommandPrefix.GET_TRACKING_MODE.value,
            expected_length=1,
        )
        try:
            return constants.TrackingMode(response[0])
        except ValueError as exc:
            raise ProtocolError(f"Invalid tracking mode response: {response!r}") from exc

    # endregion

    # region Slewing commands

    def slew_variable(
        self,
        axis: constants.Axis | int,
        direction: constants.SlewDirection | int,
        rate: float,
    ) -> None:
        """Start a variable-rate slew between 0 and 150 arcseconds/second.

        Disable tracking first if required by the mount, as noted in the protocol.
        """
        axis_value = self._coerce_axis(axis)
        direction_value = self._coerce_direction(direction)
        if direction_value not in (
            constants.SlewDirection.POSITIVE,
            constants.SlewDirection.NEGATIVE,
        ):
            raise InvalidSlewParameter("Variable slew requires POSITIVE or NEGATIVE direction")
        rate_value = self._validate_slew_rate(
            rate,
            maximum=constants.RateMultiplier.MAX_VARIABLE_RATE,
            integer_only=False,
        )
        rate_int = int(rate_value * constants.RateMultiplier.VARIABLE)
        command = bytes(
            [
                constants.CommandPrefix.PASS_THROUGH.value[0],
                0x03,
                axis_value.value,
                direction_value.value,
                (rate_int >> 8) & 0xFF,
                rate_int & 0xFF,
                0x00,
                0x00,
            ]
        )
        self._send_command(command, expected_length=0)

    def slew_fixed(
        self,
        axis: constants.Axis | int,
        direction: constants.SlewDirection | int,
        rate: int,
    ) -> None:
        """Start a fixed-rate slew with an integer rate between 0 and 9."""
        axis_value = self._coerce_axis(axis)
        direction_value = self._coerce_direction(direction)
        if direction_value not in (
            constants.SlewDirection.POSITIVE_FIXED,
            constants.SlewDirection.NEGATIVE_FIXED,
        ):
            raise InvalidSlewParameter(
                "Fixed slew requires POSITIVE_FIXED or NEGATIVE_FIXED direction"
            )
        rate_value = int(
            self._validate_slew_rate(
                rate,
                maximum=constants.RateMultiplier.MAX_FIXED_RATE,
                integer_only=True,
            )
        )
        command = bytes(
            [
                constants.CommandPrefix.PASS_THROUGH.value[0],
                0x02,
                axis_value.value,
                direction_value.value,
                rate_value,
                0x00,
                0x00,
                0x00,
            ]
        )
        self._send_command(command, expected_length=0)

    # endregion

    # region Time and location commands

    def set_location(
        self,
        lat: tuple[int, int, int, constants.LatitudeHemisphere],
        lon: tuple[int, int, int, constants.LongitudeHemisphere],
    ) -> None:
        """Set the observer location.

        Each component is ``(degrees, minutes, seconds, hemisphere)``. Latitude
        degrees range 0-90 and longitude degrees range 0-180.
        """
        if not isinstance(lat, tuple) or len(lat) != 4:
            raise InvalidLocationError(
                "lat must be a tuple of (degrees, minutes, seconds, hemisphere)"
            )
        if not isinstance(lon, tuple) or len(lon) != 4:
            raise InvalidLocationError(
                "lon must be a tuple of (degrees, minutes, seconds, hemisphere)"
            )
        lat_deg, lat_min, lat_sec, lat_hemi = lat
        lon_deg, lon_min, lon_sec, lon_hemi = lon
        self._validate_location_angle(
            lat_deg,
            lat_min,
            lat_sec,
            maximum_degrees=90,
            name="latitude",
        )
        self._validate_location_angle(
            lon_deg,
            lon_min,
            lon_sec,
            maximum_degrees=180,
            name="longitude",
        )
        if not isinstance(lat_hemi, constants.LatitudeHemisphere):
            raise InvalidLocationError("latitude hemisphere must be a LatitudeHemisphere value")
        if not isinstance(lon_hemi, constants.LongitudeHemisphere):
            raise InvalidLocationError("longitude hemisphere must be a LongitudeHemisphere value")
        command = bytes(
            [
                constants.CommandPrefix.SET_LOCATION.value[0],
                lat_deg,
                lat_min,
                lat_sec,
                lat_hemi.value,
                lon_deg,
                lon_min,
                lon_sec,
                lon_hemi.value,
            ]
        )
        self._send_command(command, expected_length=0)

    def get_location(
        self,
    ) -> tuple[
        tuple[int, int, int, constants.LatitudeHemisphere],
        tuple[int, int, int, constants.LongitudeHemisphere],
    ]:
        """Return the observer location stored in the hand control."""
        response = self._send_command(
            constants.CommandPrefix.GET_LOCATION.value,
            expected_length=8,
        )
        try:
            lat_hemi = constants.LatitudeHemisphere(response[3])
            lon_hemi = constants.LongitudeHemisphere(response[7])
        except ValueError as exc:
            raise ProtocolError(f"Invalid location response: {response!r}") from exc
        return (
            (response[0], response[1], response[2], lat_hemi),
            (response[4], response[5], response[6], lon_hemi),
        )

    def set_time(
        self,
        time_data: tuple[int, int, int, int, int, int, int, int],
    ) -> None:
        """Set date and time in the hand control.

        The tuple is ``(hour, minute, second, month, day, year_2_digit,
        timezone_byte, dst)``. For negative UTC offsets use ``256 - offset``.
        """
        validated = self._validate_time_data(time_data)
        command = bytes([constants.CommandPrefix.SET_TIME.value[0], *validated])
        self._send_command(command, expected_length=0)

    def get_time(self) -> tuple[int, int, int, int, int, int, int, int]:
        """Return the date and time stored in the hand control."""
        response = self._send_command(
            constants.CommandPrefix.GET_TIME.value,
            expected_length=8,
        )
        return (
            response[0],
            response[1],
            response[2],
            response[3],
            response[4],
            response[5],
            response[6],
            response[7],
        )

    # endregion

    # region GPS commands

    def is_gps_linked(self) -> bool:
        """Return whether the GPS unit is linked."""
        command = self._pass_through_read(
            constants.DeviceID.GPS_UNIT,
            constants.GPSCommand.IS_LINKED,
            1,
        )
        response = self._send_command(command, expected_length=1)
        return response[0] > 0

    def get_gps_latitude(self) -> float:
        """Return the GPS latitude as degrees."""
        command = self._pass_through_read(
            constants.DeviceID.GPS_UNIT,
            constants.GPSCommand.GET_LATITUDE,
            3,
        )
        response = self._send_command(command, expected_length=3)
        return self._three_bytes_to_degrees(response)

    def get_gps_longitude(self) -> float:
        """Return the GPS longitude as degrees."""
        command = self._pass_through_read(
            constants.DeviceID.GPS_UNIT,
            constants.GPSCommand.GET_LONGITUDE,
            3,
        )
        response = self._send_command(command, expected_length=3)
        return self._three_bytes_to_degrees(response)

    def get_gps_date(self) -> tuple[int, int]:
        """Return the GPS date as ``(month, day)`` in universal time."""
        command = self._pass_through_read(
            constants.DeviceID.GPS_UNIT,
            constants.GPSCommand.GET_DATE,
            2,
        )
        response = self._send_command(command, expected_length=2)
        month, day = response[0], response[1]
        if not 1 <= month <= 12 or not 1 <= day <= 31:
            raise ProtocolError(f"Invalid GPS date response: {response!r}")
        return month, day

    def get_gps_year(self) -> int:
        """Return the GPS year."""
        command = self._pass_through_read(
            constants.DeviceID.GPS_UNIT,
            constants.GPSCommand.GET_YEAR,
            2,
        )
        response = self._send_command(command, expected_length=2)
        return response[0] * 256 + response[1]

    def get_gps_time(self) -> tuple[int, int, int]:
        """Return the GPS time as ``(hours, minutes, seconds)`` in universal time."""
        command = self._pass_through_read(
            constants.DeviceID.GPS_UNIT,
            constants.GPSCommand.GET_TIME,
            3,
        )
        response = self._send_command(command, expected_length=3)
        hour, minute, second = response[0], response[1], response[2]
        if not 0 <= hour <= 23 or not 0 <= minute <= 59 or not 0 <= second <= 59:
            raise ProtocolError(f"Invalid GPS time response: {response!r}")
        return hour, minute, second

    # endregion

    # region RTC commands

    def get_rtc_date(self) -> tuple[int, int]:
        """Return the CGE Real-Time Clock date as ``(month, day)``."""
        command = self._pass_through_read(
            constants.DeviceID.RTC,
            constants.RTCCommand.GET_DATE,
            2,
        )
        response = self._send_command(command, expected_length=2)
        month, day = response[0], response[1]
        if not 1 <= month <= 12 or not 1 <= day <= 31:
            raise ProtocolError(f"Invalid RTC date response: {response!r}")
        return month, day

    def get_rtc_year(self) -> int:
        """Return the CGE Real-Time Clock year."""
        command = self._pass_through_read(
            constants.DeviceID.RTC,
            constants.RTCCommand.GET_YEAR,
            2,
        )
        response = self._send_command(command, expected_length=2)
        return response[0] * 256 + response[1]

    def get_rtc_time(self) -> tuple[int, int, int]:
        """Return the CGE Real-Time Clock time as ``(hours, minutes, seconds)``."""
        command = self._pass_through_read(
            constants.DeviceID.RTC,
            constants.RTCCommand.GET_TIME,
            3,
        )
        response = self._send_command(command, expected_length=3)
        hour, minute, second = response[0], response[1], response[2]
        if not 0 <= hour <= 23 or not 0 <= minute <= 59 or not 0 <= second <= 59:
            raise ProtocolError(f"Invalid RTC time response: {response!r}")
        return hour, minute, second

    def set_rtc_date(self, month: int, day: int) -> None:
        """Set the CGE Real-Time Clock date."""
        if (
            isinstance(month, bool)
            or isinstance(day, bool)
            or not isinstance(month, int)
            or not isinstance(day, int)
            or not 1 <= month <= 12
            or not 1 <= day <= 31
        ):
            raise InvalidTimeError("RTC month must be 1-12 and day must be 1-31")
        command = self._pass_through_write(
            0x03,
            constants.DeviceID.RTC,
            constants.RTCCommand.SET_DATE,
            bytes([month, day]),
        )
        self._send_command(command, expected_length=0)

    def set_rtc_year(self, year: int) -> None:
        """Set the CGE Real-Time Clock year as a 16-bit value."""
        if isinstance(year, bool) or not isinstance(year, int) or not 0 <= year <= 0xFFFF:
            raise InvalidTimeError("RTC year must be between 0 and 65535")
        command = self._pass_through_write(
            0x03,
            constants.DeviceID.RTC,
            constants.RTCCommand.SET_YEAR,
            bytes([(year >> 8) & 0xFF, year & 0xFF]),
        )
        self._send_command(command, expected_length=0)

    def set_rtc_time(self, hour: int, minute: int, second: int) -> None:
        """Set the CGE Real-Time Clock time."""
        values = (hour, minute, second)
        if any(isinstance(value, bool) or not isinstance(value, int) for value in values):
            raise InvalidTimeError("RTC time fields must be integers")
        if not 0 <= hour <= 23 or not 0 <= minute <= 59 or not 0 <= second <= 59:
            raise InvalidTimeError("RTC time out of range")
        command = self._pass_through_write(
            0x04,
            constants.DeviceID.RTC,
            constants.RTCCommand.SET_TIME,
            bytes([hour, minute, second]),
        )
        self._send_command(command, expected_length=0)

    # endregion

    # region Miscellaneous commands

    def get_version(self) -> tuple[int, int]:
        """Return the hand control firmware version as ``(major, minor)``."""
        response = self._send_command(
            constants.CommandPrefix.GET_VERSION.value,
            expected_length=2,
        )
        return response[0], response[1]

    def get_device_version(
        self,
        device: constants.DeviceID | int,
    ) -> tuple[int, int]:
        """Return the firmware version of a pass-through device."""
        device_value = self._coerce_device(device)
        command = self._pass_through_read(
            device_value,
            constants.PassThroughCommand.GET_VERSION,
            2,
        )
        response = self._send_command(command, expected_length=2)
        return response[0], response[1]

    def get_model(self) -> constants.Model:
        """Return the telescope model."""
        response = self._send_command(
            constants.CommandPrefix.GET_MODEL.value,
            expected_length=1,
        )
        try:
            return constants.Model(response[0])
        except ValueError as exc:
            raise ProtocolError(f"Unknown telescope model response: {response!r}") from exc

    def echo(self, value: int) -> int:
        """Send a byte to the hand control and verify that it is echoed back."""
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 0xFF:
            raise InvalidParameterError("Echo value must be an integer between 0 and 255")
        command = constants.CommandPrefix.ECHO.value + bytes([value])
        response = self._send_command(command, expected_length=1)
        if response[0] != value:
            raise ProtocolError(f"Echo mismatch: sent {value:#04x}, received {response[0]:#04x}")
        return response[0]

    def is_alignment_complete(self) -> bool:
        """Return whether the telescope alignment is complete."""
        response = self._send_command(
            constants.CommandPrefix.IS_ALIGNMENT_COMPLETE.value,
            expected_length=1,
        )
        if response[0] not in (0, 1):
            raise ProtocolError(f"Invalid alignment response: {response!r}")
        return response[0] == 1

    def is_goto_in_progress(self) -> bool:
        """Return whether a GOTO operation is currently in progress."""
        response = self._send_command(
            constants.CommandPrefix.GOTO_IN_PROGRESS.value,
            expected_length=1,
        )
        if response == b"1":
            return True
        if response == b"0":
            return False
        raise ProtocolError(f"Invalid GOTO status response: {response!r}")

    def cancel_goto(self) -> None:
        """Cancel the current GOTO operation."""
        self._send_command(
            constants.CommandPrefix.CANCEL_GOTO.value,
            expected_length=0,
        )

    # endregion


__all__ = ["NexStar"]
