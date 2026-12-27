"""Domain errors surfaced cleanly at the CLI boundary."""


class NavityError(Exception):
    """Base class for expected, user-facing Navity errors."""


class InvalidInputError(NavityError):
    """The supplied URL or arguments could not be understood."""


class ResolveError(NavityError):
    """Metadata resolution failed."""


class DownloadError(NavityError):
    """Download setup or execution failed."""


class MigrationError(NavityError):
    """A cache or library migration failed."""


class QueueError(NavityError):
    """A queue operation could not be completed."""


class ServiceError(NavityError):
    """The background worker or systemd service could not be managed."""


class ConfigError(NavityError):
    """The service configuration is missing or invalid."""


class DiscoveryError(NavityError):
    """Related-album discovery state could not be read or written."""
