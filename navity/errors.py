"""Domain errors surfaced cleanly at the CLI boundary."""


class NavityError(Exception):
    """Base class for expected, user-facing Navity errors."""


class InvalidInputError(NavityError):
    """The supplied URL or arguments could not be understood."""


class ResolveError(NavityError):
    """Metadata resolution failed."""


class DownloadError(NavityError):
    """Download setup or execution failed."""


class LibraryError(NavityError):
    """Writing to the music library failed."""


class MigrationError(NavityError):
    """A cache or library migration failed."""
