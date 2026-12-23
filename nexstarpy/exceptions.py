"""Exceptions raised by nexstarpy."""

__all__ = [
    "CommunicationError",
    "InvalidDeviceError",
    "InvalidLocationError",
    "InvalidParameterError",
    "InvalidPositionError",
    "InvalidSlewParameter",
    "InvalidSlewRate",
    "InvalidTimeError",
    "InvalidTrackingMode",
    "NexStarError",
    "ProtocolError",
    "ValidationError",
]


class NexStarError(Exception):
    """Base class for all nexstarpy errors."""


class CommunicationError(NexStarError):
    """Raised when serial communication fails or times out."""


class ProtocolError(NexStarError):
    """Raised when a response violates or cannot be parsed by the protocol."""


class ValidationError(NexStarError):
    """Base class for invalid input values."""


class InvalidPositionError(ValidationError):
    """Raised when a coordinate is outside the valid [0, 360) range."""


class InvalidTrackingMode(ValidationError):
    """Raised when an invalid tracking mode is supplied."""


class InvalidSlewRate(ValidationError):
    """Raised when a slew rate is out of range or has an invalid type."""


class InvalidSlewParameter(ValidationError):
    """Raised when an axis or direction is invalid for a slew command."""


class InvalidLocationError(ValidationError):
    """Raised when location data is malformed or out of range."""


class InvalidTimeError(ValidationError):
    """Raised when date, time or timezone data is invalid."""


class InvalidDeviceError(ValidationError):
    """Raised when an unknown device identifier is supplied."""


class InvalidParameterError(ValidationError):
    """Raised when a generic command parameter is invalid."""
