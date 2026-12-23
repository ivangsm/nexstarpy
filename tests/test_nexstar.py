"""Unit tests for the NexStar protocol client."""

from unittest.mock import MagicMock, patch

import pytest
import serial

from nexstarpy import NexStar, constants
from nexstarpy.exceptions import (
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


@pytest.fixture
def serial_cls() -> MagicMock:
    """Patch serial.Serial and configure the mocked port defaults."""
    with patch("nexstarpy.nexstar.serial.Serial", autospec=True) as mock_cls:
        port = mock_cls.return_value
        port.write.side_effect = lambda data: len(data)
        port.close.return_value = None
        port.reset_input_buffer.return_value = None
        yield mock_cls


def make_client(
    serial_cls: MagicMock,
    *responses: bytes,
    timeout: float = 3.5,
) -> tuple[NexStar, MagicMock]:
    """Create a client whose mocked reads return the given complete responses."""
    if not responses:
        responses = (b"#",)
    port = serial_cls.return_value
    port.reset_mock()
    port.timeout = timeout
    port.read.side_effect = [bytes([byte]) for response in responses for byte in response]
    client = NexStar("/dev/ttyUSB0", timeout=timeout)
    return client, port


def sent_commands(port: MagicMock) -> list[bytes]:
    """Return all command byte strings written to the mocked port."""
    return [call.args[0] for call in port.write.call_args_list]


# ---------------------------------------------------------------------------
# Constructor, context manager and communication layer


def test_initialization(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, timeout=2.0)
    assert client.is_open
    serial_cls.assert_called_once_with(
        port="/dev/ttyUSB0",
        baudrate=9600,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=2.0,
    )
    assert sent_commands(port) == []


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), True, "3"])
def test_invalid_timeout(serial_cls: MagicMock, timeout: float) -> None:
    with pytest.raises(InvalidParameterError):
        NexStar("/dev/ttyUSB0", timeout=timeout)
    serial_cls.assert_not_called()


def test_open_serial_error(serial_cls: MagicMock) -> None:
    serial_cls.side_effect = serial.SerialException("permission denied")
    with pytest.raises(CommunicationError, match="Failed to open"):
        NexStar("/dev/ttyUSB0")


def test_context_manager_and_idempotent_close(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    with client as entered:
        assert entered is client
        assert client.is_open
    port.close.assert_called_once()
    assert not client.is_open
    client.close()
    port.close.assert_called_once()
    with pytest.raises(CommunicationError, match="closed"):
        client.get_version()
    with pytest.raises(CommunicationError, match="closed"), client:
        pass


def test_context_manager_closes_on_exception(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x04\x01#")
    with pytest.raises(RuntimeError), client:
        raise RuntimeError("boom")
    port.close.assert_called_once()
    assert not client.is_open


def test_reset_input_buffer_before_write(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x04\x01#")
    assert client.get_version() == (4, 1)
    assert sent_commands(port) == [b"V"]
    port.reset_input_buffer.assert_called_once()


def test_write_error_is_wrapped(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    port.write.side_effect = serial.SerialException("write failure")
    with pytest.raises(CommunicationError, match="Serial write failed"):
        client.get_version()


def test_reset_buffer_error_is_wrapped(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    port.reset_input_buffer.side_effect = serial.SerialException("reset failure")
    with pytest.raises(CommunicationError, match="clear input buffer"):
        client.get_version()


def test_partial_write_is_rejected(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    port.write.side_effect = lambda data: len(data) - 1
    with pytest.raises(CommunicationError, match="wrote 0 of 1 bytes"):
        client.get_version()


def test_read_error_is_wrapped(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    port.read.side_effect = serial.SerialException("read failure")
    with pytest.raises(CommunicationError, match="Serial read failed"):
        client.get_version()


def test_response_timeout(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    port.read.side_effect = [b""]
    with pytest.raises(CommunicationError, match="Command timeout"):
        client.get_version()


def test_deadline_timeout_before_read(
    serial_cls: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, port = make_client(serial_cls)
    clock = iter([0.0, 10.0])
    monkeypatch.setattr("nexstarpy.nexstar.time.monotonic", lambda: next(clock))
    with pytest.raises(CommunicationError, match="Command timeout"):
        client.get_version()
    port.read.assert_not_called()


def test_response_too_long(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    port.read.side_effect = lambda _: b"a"
    with pytest.raises(ProtocolError, match="exceeds"):
        client.get_version()


def test_response_length_mismatch(serial_cls: MagicMock) -> None:
    client, _ = make_client(serial_cls, b"\x04#")
    with pytest.raises(ProtocolError, match="Expected 2 response byte"):
        client.get_version()


def test_close_error_is_wrapped(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls)
    port.close.side_effect = serial.SerialException("close failure")
    with pytest.raises(CommunicationError, match="Failed to close"):
        client.close()
    assert not client.is_open


# ---------------------------------------------------------------------------
# Position conversions and commands


def test_hex_to_degrees_standard_and_precise() -> None:
    assert NexStar._hex_to_degrees("12CE", precise=False) == pytest.approx(26.4441, abs=0.001)
    assert NexStar._hex_to_degrees("12CE0500", precise=True) == pytest.approx(26.4441, abs=0.001)
    assert NexStar._hex_to_degrees("12AB0500", precise=True) == pytest.approx(26.25194, abs=0.0001)
    assert NexStar._hex_to_degrees("0000", precise=False) == 0.0


@pytest.mark.parametrize(
    ("value", "precise"),
    [
        ("12C", False),
        ("12CE", True),
        ("ZZZZ", False),
        ("12CE050Z", True),
    ],
)
def test_hex_to_degrees_malformed(value: str, precise: bool) -> None:
    with pytest.raises(ProtocolError):
        NexStar._hex_to_degrees(value, precise=precise)


def test_degrees_to_hex_standard_and_precise() -> None:
    assert NexStar._degrees_to_hex(0.0, precise=False) == "0000"
    assert NexStar._degrees_to_hex(359.9787, precise=False) == "FFFC"
    assert NexStar._degrees_to_hex(0.0, precise=True) == "00000000"
    doc_degrees = (0x12AB0500 / 2**32) * 360.0
    assert NexStar._degrees_to_hex(doc_degrees, precise=True) == "12AB0500"
    assert NexStar._degrees_to_hex(26.2520, precise=True) == "12AB0800"
    assert NexStar._degrees_to_hex(26.2520, precise=True).endswith("00")


@pytest.mark.parametrize("degrees", [-1, 360, 400, float("nan"), float("inf"), True, "10"])
def test_degrees_to_hex_invalid(degrees: float) -> None:
    with pytest.raises(InvalidPositionError):
        NexStar._degrees_to_hex(degrees, precise=False)


def test_three_bytes_to_degrees() -> None:
    assert NexStar._three_bytes_to_degrees(bytes([0x40, 0x00, 0x00])) == pytest.approx(90.0)
    assert NexStar._three_bytes_to_degrees(bytes([0x00, 0x00, 0x01])) == pytest.approx(
        360.0 / constants.Revolution.PRECISE
    )
    with pytest.raises(ProtocolError):
        NexStar._three_bytes_to_degrees(b"\x40\x00")


def test_get_radec_standard(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"34AB,12CE#")
    ra, dec = client.get_radec()
    assert ra == pytest.approx(NexStar._hex_to_degrees("34AB", False))
    assert dec == pytest.approx(NexStar._hex_to_degrees("12CE", False))
    assert sent_commands(port) == [b"E"]


def test_get_radec_precise(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"34AB0500,12CE0500#")
    ra, dec = client.get_radec(precise=True)
    assert ra == pytest.approx(NexStar._hex_to_degrees("34AB0500", True))
    assert dec == pytest.approx(NexStar._hex_to_degrees("12CE0500", True))
    assert sent_commands(port) == [b"e"]


def test_get_azm_alt_standard_and_precise(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"12AB,4000#")
    azm, alt = client.get_azm_alt()
    assert azm == pytest.approx(NexStar._hex_to_degrees("12AB", False))
    assert alt == pytest.approx(90.0)
    assert sent_commands(port) == [b"Z"]

    client, port = make_client(serial_cls, b"12AB0500,40000500#")
    azm, alt = client.get_azm_alt(precise=True)
    assert azm == pytest.approx(NexStar._hex_to_degrees("12AB0500", True))
    assert alt == pytest.approx(NexStar._hex_to_degrees("40000500", True))
    assert sent_commands(port) == [b"z"]


@pytest.mark.parametrize("response", [b"34AB#", b"34AB,12CE,00#", b"34A,12CE#", b"\xff,12CE#"])
def test_get_radec_malformed(serial_cls: MagicMock, response: bytes) -> None:
    client, _ = make_client(serial_cls, response)
    with pytest.raises(ProtocolError):
        client.get_radec()


@pytest.mark.parametrize("response", [b"12AB#", b"12AB,4000,0000#", b"\xff,4000#"])
def test_get_azm_alt_malformed(serial_cls: MagicMock, response: bytes) -> None:
    client, _ = make_client(serial_cls, response)
    with pytest.raises(ProtocolError):
        client.get_azm_alt()


# ---------------------------------------------------------------------------
# GOTO and Sync commands


def test_goto_radec_standard(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.goto_radec(90.0, 180.0)
    assert sent_commands(port) == [b"R4000,8000"]


def test_goto_radec_precise_uses_upper_24_bits(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    doc_degrees = (0x12AB0500 / 2**32) * 360.0
    client.goto_radec(doc_degrees, doc_degrees, precise=True)
    assert sent_commands(port) == [b"r12AB0500,12AB0500"]


def test_goto_azm_alt_standard_and_precise(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.goto_azm_alt(26.252, 90.0)
    assert sent_commands(port) == [b"B12AB,4000"]

    client, port = make_client(serial_cls, b"#")
    doc_degrees = (0x12AB0500 / 2**32) * 360.0
    client.goto_azm_alt(doc_degrees, doc_degrees, precise=True)
    assert sent_commands(port) == [b"b12AB0500,12AB0500"]


def test_sync_radec(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#", b"#")
    client.sync_radec(0.0, 0.0)
    doc_degrees = (0x12AB0500 / 2**32) * 360.0
    client.sync_radec(doc_degrees, doc_degrees, precise=True)
    assert sent_commands(port) == [b"S0000,0000", b"s12AB0500,12AB0500"]


@pytest.mark.parametrize("bad", [-1, 360, 500, float("nan"), float("inf"), True, "12"])
def test_goto_invalid_coordinates(serial_cls: MagicMock, bad: float) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidPositionError):
        client.goto_radec(bad, 0)
    with pytest.raises(InvalidPositionError):
        client.goto_radec(0, bad)
    with pytest.raises(InvalidPositionError):
        client.goto_azm_alt(bad, 0)
    with pytest.raises(InvalidPositionError):
        client.goto_azm_alt(0, bad)
    with pytest.raises(InvalidPositionError):
        client.sync_radec(bad, 0)
    assert sent_commands(port) == []


# ---------------------------------------------------------------------------
# Tracking commands


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (constants.TrackingMode.OFF, b"T\x00"),
        (constants.TrackingMode.ALT_AZ, b"T\x01"),
        (constants.TrackingMode.EQ_NORTH, b"T\x02"),
        (constants.TrackingMode.EQ_SOUTH, b"T\x03"),
        (2, b"T\x02"),
    ],
)
def test_set_tracking_mode_binary(
    serial_cls: MagicMock,
    mode: constants.TrackingMode | int,
    expected: bytes,
) -> None:
    client, port = make_client(serial_cls, b"#")
    client.set_tracking_mode(mode)
    assert sent_commands(port) == [expected]


@pytest.mark.parametrize("mode", [-1, 4, 5, "2", None, True])
def test_set_tracking_mode_invalid(serial_cls: MagicMock, mode: object) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidTrackingMode):
        client.set_tracking_mode(mode)  # type: ignore[arg-type]
    assert sent_commands(port) == []


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (b"\x00#", constants.TrackingMode.OFF),
        (b"\x01#", constants.TrackingMode.ALT_AZ),
        (b"\x02#", constants.TrackingMode.EQ_NORTH),
        (b"\x03#", constants.TrackingMode.EQ_SOUTH),
    ],
)
def test_get_tracking_mode_binary(
    serial_cls: MagicMock,
    response: bytes,
    expected: constants.TrackingMode,
) -> None:
    client, port = make_client(serial_cls, response)
    assert client.get_tracking_mode() is expected
    assert sent_commands(port) == [b"t"]


@pytest.mark.parametrize("response", [b"\x04#", b"#", b"\x02\x03#"])
def test_get_tracking_mode_malformed(serial_cls: MagicMock, response: bytes) -> None:
    client, _ = make_client(serial_cls, response)
    with pytest.raises(ProtocolError):
        client.get_tracking_mode()


# ---------------------------------------------------------------------------
# Slewing commands


def test_slew_variable(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.slew_variable(
        constants.Axis.AZM_RA,
        constants.SlewDirection.POSITIVE,
        150.0,
    )
    assert sent_commands(port) == [bytes([0x50, 0x03, 0x10, 0x06, 0x02, 0x58, 0x00, 0x00])]


def test_slew_variable_other_axis_and_direction(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.slew_variable(
        constants.Axis.ALT_DEC,
        constants.SlewDirection.NEGATIVE,
        0.0,
    )
    assert sent_commands(port) == [bytes([0x50, 0x03, 0x11, 0x07, 0x00, 0x00, 0x00, 0x00])]


@pytest.mark.parametrize("rate", [-0.1, 150.1, float("nan"), float("inf"), True, "5"])
def test_slew_variable_invalid_rate(serial_cls: MagicMock, rate: float) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidSlewRate):
        client.slew_variable(constants.Axis.AZM_RA, constants.SlewDirection.POSITIVE, rate)
    assert sent_commands(port) == []


@pytest.mark.parametrize(
    ("axis", "direction"),
    [
        (99, constants.SlewDirection.POSITIVE),
        (True, constants.SlewDirection.POSITIVE),
        (constants.Axis.AZM_RA, 99),
        (constants.Axis.AZM_RA, True),
        (constants.Axis.AZM_RA, constants.SlewDirection.POSITIVE_FIXED),
    ],
)
def test_slew_variable_invalid_parameters(
    serial_cls: MagicMock,
    axis: object,
    direction: object,
) -> None:
    client, _ = make_client(serial_cls)
    with pytest.raises(InvalidSlewParameter):
        client.slew_variable(
            axis,  # type: ignore[arg-type]
            direction,  # type: ignore[arg-type]
            10.0,
        )


def test_slew_fixed(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.slew_fixed(
        constants.Axis.AZM_RA,
        constants.SlewDirection.POSITIVE_FIXED,
        5,
    )
    assert sent_commands(port) == [bytes([0x50, 0x02, 0x10, 0x24, 0x05, 0x00, 0x00, 0x00])]

    client, port = make_client(serial_cls, b"#")
    client.slew_fixed(
        constants.Axis.ALT_DEC,
        constants.SlewDirection.NEGATIVE_FIXED,
        9,
    )
    assert sent_commands(port) == [bytes([0x50, 0x02, 0x11, 0x25, 0x09, 0x00, 0x00, 0x00])]


@pytest.mark.parametrize("rate", [-1, 10, 5.5, True, "5"])
def test_slew_fixed_invalid_rate(serial_cls: MagicMock, rate: float) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidSlewRate):
        client.slew_fixed(constants.Axis.AZM_RA, constants.SlewDirection.POSITIVE_FIXED, rate)
    assert sent_commands(port) == []


@pytest.mark.parametrize(
    ("axis", "direction"),
    [
        (99, constants.SlewDirection.POSITIVE_FIXED),
        (True, constants.SlewDirection.POSITIVE_FIXED),
        (constants.Axis.AZM_RA, 99),
        (constants.Axis.AZM_RA, constants.SlewDirection.POSITIVE),
    ],
)
def test_slew_fixed_invalid_parameters(
    serial_cls: MagicMock,
    axis: object,
    direction: object,
) -> None:
    client, _ = make_client(serial_cls)
    with pytest.raises(InvalidSlewParameter):
        client.slew_fixed(
            axis,  # type: ignore[arg-type]
            direction,  # type: ignore[arg-type]
            5,
        )


def test_pass_through_write_payload_limit() -> None:
    with pytest.raises(InvalidParameterError):
        NexStar._pass_through_write(
            3,
            constants.DeviceID.RTC,
            constants.RTCCommand.SET_DATE,
            b"12345",
        )


# ---------------------------------------------------------------------------
# Location and time commands


def test_set_location(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.set_location(
        (19, 25, 57, constants.LatitudeHemisphere.NORTH),
        (99, 7, 59, constants.LongitudeHemisphere.WEST),
    )
    assert sent_commands(port) == [bytes([0x57, 19, 25, 57, 0, 99, 7, 59, 1])]


def test_set_location_other_hemispheres(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.set_location(
        (90, 0, 0, constants.LatitudeHemisphere.SOUTH),
        (180, 0, 0, constants.LongitudeHemisphere.EAST),
    )
    assert sent_commands(port) == [bytes([0x57, 90, 0, 0, 1, 180, 0, 0, 0])]


@pytest.mark.parametrize(
    ("lat", "lon"),
    [
        ((19, 25, 57), (99, 7, 59, constants.LongitudeHemisphere.WEST)),
        ((19, 25, 57, constants.LatitudeHemisphere.NORTH), (99, 7, 59)),
        (
            (19, 25, 57, constants.LatitudeHemisphere.NORTH),
            (99, 7, constants.LongitudeHemisphere.WEST, 0),
        ),
        (
            (91, 0, 0, constants.LatitudeHemisphere.NORTH),
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        (
            (0, 60, 0, constants.LatitudeHemisphere.NORTH),
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        (
            (0, 0, 60, constants.LatitudeHemisphere.NORTH),
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        (
            (0, 0, 0, constants.LatitudeHemisphere.NORTH),
            (181, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        (
            (90, 1, 0, constants.LatitudeHemisphere.NORTH),
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        (
            (0, 0, 0, constants.LatitudeHemisphere.NORTH),
            (180, 0, 1, constants.LongitudeHemisphere.EAST),
        ),
        (
            (True, 0, 0, constants.LatitudeHemisphere.NORTH),
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        (
            (19.5, 0, 0, constants.LatitudeHemisphere.NORTH),
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        ((0, 0, 0, 0), (0, 0, 0, constants.LongitudeHemisphere.EAST)),
        (
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
            (0, 0, 0, constants.LongitudeHemisphere.EAST),
        ),
        (
            (0, 0, 0, constants.LatitudeHemisphere.NORTH),
            (0, 0, 0, constants.LatitudeHemisphere.NORTH),
        ),
    ],
)
def test_set_location_invalid(
    serial_cls: MagicMock,
    lat: tuple[object, ...],
    lon: tuple[object, ...],
) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidLocationError):
        client.set_location(lat, lon)  # type: ignore[arg-type]
    assert sent_commands(port) == []


def test_get_location(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, bytes([33, 50, 41, 0, 118, 20, 17, 1]) + b"#")
    lat, lon = client.get_location()
    assert lat == (33, 50, 41, constants.LatitudeHemisphere.NORTH)
    assert lon == (118, 20, 17, constants.LongitudeHemisphere.WEST)
    assert sent_commands(port) == [b"w"]


@pytest.mark.parametrize(
    "response",
    [
        bytes([33, 50, 41, 0, 118, 20, 17]) + b"#",
        bytes([33, 50, 41, 2, 118, 20, 17, 1]) + b"#",
        bytes([33, 50, 41, 0, 118, 20, 17, 2]) + b"#",
    ],
)
def test_get_location_malformed(serial_cls: MagicMock, response: bytes) -> None:
    client, _ = make_client(serial_cls, response)
    with pytest.raises(ProtocolError):
        client.get_location()


def test_set_time(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.set_time((15, 30, 0, 4, 6, 5, 248, 1))
    assert sent_commands(port) == [bytes([0x48, 15, 30, 0, 4, 6, 5, 248, 1])]


def test_set_time_leap_day_boundaries(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.set_time((0, 0, 0, 2, 29, 24, 0, 0))
    assert sent_commands(port) == [bytes([0x48, 0, 0, 0, 2, 29, 24, 0, 0])]


@pytest.mark.parametrize(
    "time_data",
    [
        (15, 30, 0, 4, 6, 5, 248),
        (15, 30, 0, 4, 6, 5, 248, 1, 0),
        (24, 0, 0, 1, 1, 0, 0, 0),
        (-1, 0, 0, 1, 1, 0, 0, 0),
        (0, 60, 0, 1, 1, 0, 0, 0),
        (0, 0, 60, 1, 1, 0, 0, 0),
        (0, 0, 0, 0, 1, 0, 0, 0),
        (0, 0, 0, 13, 1, 0, 0, 0),
        (0, 0, 0, 2, 30, 5, 0, 0),
        (0, 0, 0, 1, 0, 0, 0, 0),
        (0, 0, 0, 1, 1, 100, 0, 0),
        (0, 0, 0, 1, 1, 0, -1, 0),
        (0, 0, 0, 1, 1, 0, 256, 0),
        (0, 0, 0, 1, 1, 0, 0, 2),
        (True, 0, 0, 1, 1, 0, 0, 0),
        (0.5, 0, 0, 1, 1, 0, 0, 0),
    ],
)
def test_set_time_invalid(
    serial_cls: MagicMock,
    time_data: tuple[object, ...],
) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidTimeError):
        client.set_time(time_data)  # type: ignore[arg-type]
    assert sent_commands(port) == []


def test_get_time(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, bytes([15, 30, 0, 4, 6, 5, 248, 1]) + b"#")
    assert client.get_time() == (15, 30, 0, 4, 6, 5, 248, 1)
    assert sent_commands(port) == [b"h"]


def test_get_time_malformed(serial_cls: MagicMock) -> None:
    client, _ = make_client(serial_cls, bytes([15, 30, 0, 4, 6, 5, 248]) + b"#")
    with pytest.raises(ProtocolError):
        client.get_time()


# ---------------------------------------------------------------------------
# GPS commands


def test_is_gps_linked_and_error_byte(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x01#")
    assert client.is_gps_linked() is True
    assert sent_commands(port) == [bytes([0x50, 0x01, 0xB0, 0x37, 0x00, 0x00, 0x00, 0x01])]

    client, _ = make_client(serial_cls, b"\x00#")
    assert client.is_gps_linked() is False

    client, _ = make_client(serial_cls, b"\x00\x01#")
    with pytest.raises(ProtocolError):
        client.is_gps_linked()


def test_get_gps_latitude_and_longitude(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x40\x00\x00#", b"\x20\x00\x00#")
    assert client.get_gps_latitude() == pytest.approx(90.0)
    assert client.get_gps_longitude() == pytest.approx(45.0)
    assert sent_commands(port) == [
        bytes([0x50, 0x01, 0xB0, 0x01, 0x00, 0x00, 0x00, 0x03]),
        bytes([0x50, 0x01, 0xB0, 0x02, 0x00, 0x00, 0x00, 0x03]),
    ]


@pytest.mark.parametrize(
    "response",
    [b"\x40#", b"\x40\x00\x00\x00#"],
)
def test_get_gps_coordinates_malformed(serial_cls: MagicMock, response: bytes) -> None:
    client, _ = make_client(serial_cls, response)
    with pytest.raises(ProtocolError):
        client.get_gps_latitude()


def test_get_gps_date_year_time(serial_cls: MagicMock) -> None:
    client, port = make_client(
        serial_cls,
        b"\x04\x06#",
        b"\x07\xe8#",
        b"\x0f\x1e\x2d#",
    )
    assert client.get_gps_date() == (4, 6)
    assert client.get_gps_year() == 2024
    assert client.get_gps_time() == (15, 30, 45)
    assert sent_commands(port) == [
        bytes([0x50, 0x01, 0xB0, 0x03, 0x00, 0x00, 0x00, 0x02]),
        bytes([0x50, 0x01, 0xB0, 0x04, 0x00, 0x00, 0x00, 0x02]),
        bytes([0x50, 0x01, 0xB0, 0x33, 0x00, 0x00, 0x00, 0x03]),
    ]


@pytest.mark.parametrize(
    ("method", "response"),
    [
        ("get_gps_date", b"\x00\x01#"),
        ("get_gps_date", b"\x0d\x01#"),
        ("get_gps_date", b"\x01\x20#"),
        ("get_gps_time", b"\x18\x00\x00#"),
        ("get_gps_time", b"\x00\x3c\x00#"),
        ("get_gps_time", b"\x00\x00\x3c#"),
    ],
)
def test_get_gps_invalid_values(serial_cls: MagicMock, method: str, response: bytes) -> None:
    client, _ = make_client(serial_cls, response)
    with pytest.raises(ProtocolError):
        getattr(client, method)()


# ---------------------------------------------------------------------------
# RTC commands


def test_get_rtc_date_year_time(serial_cls: MagicMock) -> None:
    client, port = make_client(
        serial_cls,
        b"\x04\x06#",
        b"\x07\xe8#",
        b"\x0f\x1e\x2d#",
    )
    assert client.get_rtc_date() == (4, 6)
    assert client.get_rtc_year() == 2024
    assert client.get_rtc_time() == (15, 30, 45)
    assert sent_commands(port) == [
        bytes([0x50, 0x01, 0xB2, 0x03, 0x00, 0x00, 0x00, 0x02]),
        bytes([0x50, 0x01, 0xB2, 0x04, 0x00, 0x00, 0x00, 0x02]),
        bytes([0x50, 0x01, 0xB2, 0x33, 0x00, 0x00, 0x00, 0x03]),
    ]


@pytest.mark.parametrize(
    ("method", "response"),
    [
        ("get_rtc_date", b"\x00\x01#"),
        ("get_rtc_date", b"\x01\x20#"),
        ("get_rtc_time", b"\x18\x00\x00#"),
        ("get_rtc_time", b"\x00\x3c\x00#"),
        ("get_rtc_time", b"\x00\x00\x3c#"),
    ],
)
def test_get_rtc_invalid_values(serial_cls: MagicMock, method: str, response: bytes) -> None:
    client, _ = make_client(serial_cls, response)
    with pytest.raises(ProtocolError):
        getattr(client, method)()


def test_set_rtc_date_year_time(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#", b"#", b"#")
    client.set_rtc_date(4, 6)
    client.set_rtc_year(2024)
    client.set_rtc_time(15, 30, 45)
    assert sent_commands(port) == [
        bytes([0x50, 0x03, 0xB2, 0x83, 0x04, 0x06, 0x00, 0x00]),
        bytes([0x50, 0x03, 0xB2, 0x84, 0x07, 0xE8, 0x00, 0x00]),
        bytes([0x50, 0x04, 0xB2, 0xB3, 0x0F, 0x1E, 0x2D, 0x00]),
    ]


@pytest.mark.parametrize(
    ("month", "day"),
    [(0, 1), (13, 1), (1, 0), (1, 32), (True, 1), (1, True), (1.0, 1)],
)
def test_set_rtc_date_invalid(serial_cls: MagicMock, month: object, day: object) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidTimeError):
        client.set_rtc_date(month, day)  # type: ignore[arg-type]
    assert sent_commands(port) == []


@pytest.mark.parametrize("year", [-1, 65536, True, 2024.5])
def test_set_rtc_year_invalid(serial_cls: MagicMock, year: object) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidTimeError):
        client.set_rtc_year(year)  # type: ignore[arg-type]
    assert sent_commands(port) == []


@pytest.mark.parametrize(
    ("hour", "minute", "second"),
    [
        (24, 0, 0),
        (0, 60, 0),
        (0, 0, 60),
        (True, 0, 0),
        (0.5, 0, 0),
    ],
)
def test_set_rtc_time_invalid(
    serial_cls: MagicMock,
    hour: object,
    minute: object,
    second: object,
) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidTimeError):
        client.set_rtc_time(hour, minute, second)  # type: ignore[arg-type]
    assert sent_commands(port) == []


# ---------------------------------------------------------------------------
# Miscellaneous commands


def test_get_version(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x04\x01#")
    assert client.get_version() == (4, 1)
    assert sent_commands(port) == [b"V"]


def test_get_version_malformed(serial_cls: MagicMock) -> None:
    client, _ = make_client(serial_cls, b"\x04#")
    with pytest.raises(ProtocolError):
        client.get_version()


def test_get_device_version(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x01\x02#", b"\x03\x04#")
    assert client.get_device_version(constants.DeviceID.GPS_UNIT) == (1, 2)
    assert client.get_device_version(constants.DeviceID.AZM_RA_MOTOR) == (3, 4)
    assert sent_commands(port) == [
        bytes([0x50, 0x01, 0xB0, 0xFE, 0x00, 0x00, 0x00, 0x02]),
        bytes([0x50, 0x01, 0x10, 0xFE, 0x00, 0x00, 0x00, 0x02]),
    ]


@pytest.mark.parametrize("device", [99, True, "16", None])
def test_get_device_version_invalid(serial_cls: MagicMock, device: object) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidDeviceError):
        client.get_device_version(device)  # type: ignore[arg-type]
    assert sent_commands(port) == []


def test_get_model(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x05#")
    assert client.get_model() is constants.Model.CGE
    assert sent_commands(port) == [b"m"]


def test_get_model_unknown(serial_cls: MagicMock) -> None:
    client, _ = make_client(serial_cls, b"\x02#")
    with pytest.raises(ProtocolError):
        client.get_model()


def test_echo(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"A#")
    assert client.echo(0x41) == 0x41
    assert sent_commands(port) == [b"KA"]


def test_echo_mismatch(serial_cls: MagicMock) -> None:
    client, _ = make_client(serial_cls, b"B#")
    with pytest.raises(ProtocolError, match="Echo mismatch"):
        client.echo(0x41)


@pytest.mark.parametrize("value", [-1, 256, True, 1.5, "A", None])
def test_echo_invalid(serial_cls: MagicMock, value: object) -> None:
    client, port = make_client(serial_cls)
    with pytest.raises(InvalidParameterError):
        client.echo(value)  # type: ignore[arg-type]
    assert sent_commands(port) == []


def test_is_alignment_complete(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"\x01#", b"\x00#")
    assert client.is_alignment_complete() is True
    assert client.is_alignment_complete() is False
    assert sent_commands(port) == [b"J", b"J"]

    client, _ = make_client(serial_cls, b"\x02#")
    with pytest.raises(ProtocolError):
        client.is_alignment_complete()


def test_is_goto_in_progress(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"1#", b"0#")
    assert client.is_goto_in_progress() is True
    assert client.is_goto_in_progress() is False
    assert sent_commands(port) == [b"L", b"L"]

    client, _ = make_client(serial_cls, b"2#")
    with pytest.raises(ProtocolError):
        client.is_goto_in_progress()


def test_cancel_goto(serial_cls: MagicMock) -> None:
    client, port = make_client(serial_cls, b"#")
    client.cancel_goto()
    assert sent_commands(port) == [b"M"]
