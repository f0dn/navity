"""Text normalization helpers shared by resolution and music-video matching."""

import re

VERSION_KEYWORDS = (
    "deluxe",
    "remastered",
    "anniversary",
    "expanded",
    "bonus",
    "acoustic",
    "live",
    "mono",
    "stereo",
    "single",
    "mix",
    "edit",
    "instrumental",
    "demo",
    "orchestral",
    "piano",
    "strings",
    "a cappella",
    "cappella",
)


def normalize(s: str | None) -> str:
    """Lowercase + strip non-alphanumerics for fuzzy title matching."""
    if not s:
        return ""
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def split_album_version(album_nm: str | None) -> tuple[str | None, str]:
    """Split an album-version tag from the album name.

    The version is only considered when it appears in parentheses, e.g.
    "Song (Deluxe Version)" -> ("Deluxe", "Song"). Returns (version, clean_name).
    Every parenthetical is checked; when a version is found, all parentheticals are
    stripped from the clean name.
    """
    if not album_nm:
        return None, ""
    original = album_nm.strip()
    version = None
    for m in re.finditer(r"\(([^)]*)\)", original):
        inner = m.group(1).lower()
        for kw in VERSION_KEYWORDS:
            if kw in inner:
                version = kw.capitalize()
                break
        if version is not None:
            break
    if version is None:
        # keep parentheticals that do not carry a version tag (e.g. "(Night)")
        return None, original or album_nm.strip()
    clean = re.sub(r"\s*\([^)]*\)", "", original)
    clean = re.sub(r"\s+", " ", clean).strip()
    return version, clean or original


def normalize_title(title: str | None) -> str:
    """Normalize a title for fuzzy album-track matching (lowercase, alphanumeric only).

    Parentheticals are ignored — but only when they carry an album version tag (e.g.
    "(Deluxe Version)"); otherwise the title is used as-is.
    """
    if not title:
        return ""
    version, clean = split_album_version(title)
    cleaned = clean if version else title.strip()
    return normalize(cleaned)
