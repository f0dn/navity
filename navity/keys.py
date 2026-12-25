"""Stable hash keys derived from YouTube Music ids.

YouTube challenges / ids can contain path separators or other characters that are
unsafe in file names. All on-disk cache keys and library disambiguators are therefore
hashes of the original ids.
"""

import hashlib


def cache_key(value: str) -> str:
    """Return the full sha256 hex digest used for cache file / directory names."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def short_hash(value: str, length: int = 12) -> str:
    """Return a short, human-readable disambiguator for library folder / file names."""
    return cache_key(value)[:length]
