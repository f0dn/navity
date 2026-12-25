import re
from urllib.parse import parse_qs, urlparse


def extract_playlist_id(url: str) -> str:
    parsed = urlparse(url.strip())
    qs = parse_qs(parsed.query)
    if "list" in qs:
        return qs["list"][0]
    for p in parsed.path.split("/"):
        if p.startswith(("PL", "OLAK", "RDAM")):
            return p
    raise ValueError(f"Could not extract playlist ID from: {url}")


def _is_youtube_host(netloc: str) -> bool:
    host = netloc.lower().split(":", 1)[0]
    return host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")


def extract_video_id(url: str) -> str | None:
    """Extract a YouTube video id from watch / youtu.be / shorts / live / embed urls."""
    parsed = urlparse(url.strip())
    if not _is_youtube_host(parsed.netloc):
        return None
    qs = parse_qs(parsed.query)
    if qs.get("v", [None])[0]:
        return qs["v"][0]
    parts = [p for p in parsed.path.split("/") if p]
    host = parsed.netloc.lower().split(":", 1)[0]
    if host == "youtu.be" and parts:
        return parts[0]
    if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
        return parts[1]
    if len(parts) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{11}", parts[0]):
        return parts[0]
    return None
