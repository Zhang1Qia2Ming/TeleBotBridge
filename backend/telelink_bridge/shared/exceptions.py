from __future__ import annotations


class BridgeError(Exception):
    """Base error for protocol and validation failures."""

    def __init__(self, message: str, *, code: str = "bridge_error") -> None:
        super().__init__(message)
        self.code = code


class ValidationError(BridgeError):
    """Raised when incoming data fails lightweight validation."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="validation_error")


class ConfigError(BridgeError):
    """Raised when configuration is invalid."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="config_error")
