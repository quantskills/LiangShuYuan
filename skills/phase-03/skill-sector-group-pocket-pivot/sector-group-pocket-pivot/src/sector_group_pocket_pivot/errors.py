class PocketPivotError(Exception):
    """Base project exception."""


class ConfigurationError(PocketPivotError):
    """Invalid or internally inconsistent rule configuration."""


class DataContractError(PocketPivotError):
    """Input violates a canonical data contract."""


class GatewayError(PocketPivotError):
    """PandaData access failed without exposing credentials."""


class PublicationError(PocketPivotError):
    """Validated artifacts could not be published atomically."""
