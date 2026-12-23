# NexStarPy 🌌

Python 3.13+ interface for Celestron NexStar telescopes using the official serial communication protocol (V1.2).

[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Features ✨

- **Complete Protocol Implementation**: Implements every command documented in the Celestron
  NexStar Communication Protocol V1.2, including the GPS, RTC and device-version pass-through commands.
- **Precision Control**: Both standard (16-bit) and precise (24-bit) positioning modes.
- **Robust Communication**: Response length validation, pass-through error detection, protocol
  timeouts, serial error translation and thread-safe command exchange.
- **Safe API**: Input validation, typed enums, custom exceptions and context-manager support.
- **Cross-Model Support**: Compatible with the hand controls and mount models listed in protocol V1.2.

## Installation 📦

```bash
pip install nexstarpy
```

### Requirements 🔧

| Requirement | Details |
|------------|---------|
| Python Version | 3.13+ |
| Dependencies | `pyserial >= 3.5, < 4.0` |

## Quick Start 🔭

```python
from nexstarpy import NexStar, constants

with NexStar(port="/dev/ttyUSB0") as telescope:
    print(f"Firmware: {telescope.get_version()}")
    print(f"Model: {telescope.get_model().name}")

    # Current position in degrees (protocol unsigned [0, 360) convention)
    ra, dec = telescope.get_radec(precise=True)
    print(f"Current RA/DEC: {ra:.6f}°, {dec:.6f}°")

    # Slew to M31 (Andromeda Galaxy)
    telescope.goto_radec(10.6847, 41.2689, precise=True)

    # Configure tracking
    telescope.set_tracking_mode(constants.TrackingMode.EQ_NORTH)
```

The context manager closes the serial port automatically, including when an exception is raised.
You can also call `telescope.close()` explicitly; `close()` is idempotent.

## Core Functionality 🛠️

### Position, GOTO and Sync

```python
# Read Alt/Azm coordinates
azm, alt = telescope.get_azm_alt(precise=True)

# Standard or precise GOTO
telescope.goto_azm_alt(145.22, 60.78)
telescope.goto_azm_alt(145.22, 60.78, precise=True)

# Sync to a known object (hand control version 4.10+)
telescope.sync_radec(10.6847, 41.2689, precise=True)
```

All coordinate arguments must be finite numbers in `[0, 360)` degrees. The protocol transmits
positions as an unsigned fraction of a revolution, so there is no separate sign bit.

### Tracking & Slewing

```python
# Variable rate slew (arcseconds/second, 0-150)
telescope.slew_variable(
    axis=constants.Axis.AZM_RA,
    direction=constants.SlewDirection.POSITIVE,
    rate=45.5,
)

# Fixed rate slew (integer 0-9; 0 stops motion)
telescope.slew_fixed(
    axis=constants.Axis.ALT_DEC,
    direction=constants.SlewDirection.NEGATIVE_FIXED,
    rate=5,
)
```

The protocol documentation notes that slewing can override tracking on most mounts. Disable
tracking first if needed, issue the slew command and re-enable tracking afterwards.

### Location and Time

```python
telescope.set_location(
    lat=(20, 40, 23, constants.LatitudeHemisphere.NORTH),  # 20°40'23" N
    lon=(103, 20, 58, constants.LongitudeHemisphere.WEST),  # 103°20'58" W
)

# (hour, minute, second, month, day, 2-digit year, timezone byte, dst)
# UTC-8 is encoded as 256 - 8 = 248; dst=1 enables Daylight Savings Time.
telescope.set_time((15, 30, 0, 4, 6, 5, 248, 1))

lat_data, lon_data = telescope.get_location()
time_data = telescope.get_time()
```

Location fields are validated (latitude 0-90°, longitude 0-180°, minutes/seconds 0-59) and the
time tuple is validated as a real calendar date/time.

### GPS and RTC (mount-dependent)

```python
if telescope.is_gps_linked():
    print(telescope.get_gps_latitude(), telescope.get_gps_longitude())
    print(telescope.get_gps_date(), telescope.get_gps_year(), telescope.get_gps_time())

# Real-Time Clock commands are available on CGE mounts.
print(telescope.get_rtc_date(), telescope.get_rtc_year(), telescope.get_rtc_time())
telescope.set_rtc_date(4, 6)
telescope.set_rtc_year(2025)
telescope.set_rtc_time(15, 30, 0)
```

### Miscellaneous Commands

```python
print(telescope.get_device_version(constants.DeviceID.GPS_UNIT))
print(telescope.get_model())
print(telescope.echo(0x41))
print(telescope.is_alignment_complete())
print(telescope.is_goto_in_progress())
telescope.cancel_goto()
```

## Error Handling ⚠️

```python
from nexstarpy.exceptions import (
    CommunicationError,
    InvalidPositionError,
    InvalidTrackingMode,
    ProtocolError,
)

try:
    telescope.goto_radec(400, 100)
except InvalidPositionError as exc:
    print(f"Invalid coordinates: {exc}")

try:
    telescope.set_tracking_mode(5)
except InvalidTrackingMode as exc:
    print(f"Invalid tracking mode: {exc}")

try:
    telescope.get_version()
except (CommunicationError, ProtocolError) as exc:
    print(f"Communication failed: {exc}")
```

### Exception Hierarchy

| Exception | Description |
|-----------|-------------|
| `NexStarError` | Base class for all nexstarpy errors |
| `CommunicationError` | Serial port open/write/read/close failure or command timeout |
| `ProtocolError` | Malformed, truncated, unexpected or mismatched response |
| `ValidationError` | Base class for invalid input values |
| `InvalidPositionError` | Coordinate outside `[0, 360)` or not a finite number |
| `InvalidTrackingMode` | Tracking mode is not a value 0-3 or `TrackingMode` member |
| `InvalidSlewRate` | Slew rate is out of range or has an invalid type |
| `InvalidSlewParameter` | Invalid axis or direction for the slew command type |
| `InvalidLocationError` | Malformed latitude/longitude tuple or out-of-range value |
| `InvalidTimeError` | Malformed or invalid date, time, timezone or RTC value |
| `InvalidDeviceError` | Unknown device identifier for `get_device_version()` |
| `InvalidParameterError` | Invalid timeout, echo value or internal command parameter |

## Protocol Coverage 📚

| Protocol section | Methods |
|------------------|---------|
| Get Position | `get_radec()` (`E`/`e`), `get_azm_alt()` (`Z`/`z`) |
| GOTO | `goto_radec()` (`R`/`r`), `goto_azm_alt()` (`B`/`b`) |
| Sync | `sync_radec()` (`S`/`s`) |
| Tracking | `get_tracking_mode()` (`t`), `set_tracking_mode()` (`T`) |
| Slewing | `slew_variable()` (`P` + header 3), `slew_fixed()` (`P` + header 2) |
| Time/Location | `get_location()` (`w`), `set_location()` (`W`), `get_time()` (`h`), `set_time()` (`H`) |
| GPS | `is_gps_linked()`, `get_gps_latitude()`, `get_gps_longitude()`, `get_gps_date()`, `get_gps_year()`, `get_gps_time()` |
| RTC | `get_rtc_date()`, `get_rtc_year()`, `get_rtc_time()`, `set_rtc_date()`, `set_rtc_year()`, `set_rtc_time()` |
| Miscellaneous | `get_version()` (`V`), `get_device_version()`, `get_model()` (`m`), `echo()` (`K`), `is_alignment_complete()` (`J`), `is_goto_in_progress()` (`L`), `cancel_goto()` (`M`) |

Command availability depends on the hand control firmware version. For example, precise position
commands require 1.6+, precise AZM/ALT commands require 2.2+, Get Tracking Mode requires 2.3+ and
Sync commands require 4.10+. Check `telescope.get_version()` if you need to guard these features.

## Troubleshooting 🔧

```bash
# Serial port permissions (Linux)
sudo usermod -a -G dialout "$USER"
# Then log out and back in (prefer this over chmod 666).
```

- **Timeout errors**: use a longer timeout if the mount is slow to respond:
  `NexStar(port="/dev/ttyUSB0", timeout=5.0)`.
- **Old firmware**: check `telescope.get_version()` before using precision or Sync commands.
- **Port in use**: make sure another astronomy application is not holding the serial device.

## Development 🧪

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy nexstarpy
uv run pytest
```

`pytest` enforces a minimum of 90 % statement coverage, including branch coverage. The project is
linted with Ruff and type-checked with mypy in strict mode in CI.

## Contributing 🤝

1. Fork the repository.
2. Create a feature branch (`git checkout -b feature/improvement`).
3. Add tests for the new behavior and make sure the checks above pass.
4. Commit your changes (`git commit -am 'Add new feature'`).
5. Push to the branch (`git push origin feature/improvement`).
6. Open a Pull Request.

## License 📄

MIT License - see [LICENSE](LICENSE) for details.

## Acknowledgments

Protocol documentation courtesy of Celestron LLC. The proprietary protocol reference PDF is not
redistributed in this repository.

---

Developed with 🔭 by Iván Salazar
