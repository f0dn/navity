"""Phase 3 — download audio via yt-dlp for the resolved tracks."""

import logging
import sys

import yt_dlp

from navity.errors import DownloadError
from navity.keys import cache_key
from navity.models import PlaylistResolution, TrackEntry
from navity.paths import RAW_DIR, find_cover
from navity.progress import ProgressTracker
from navity.services import is_music_video

logger = logging.getLogger(__name__)


class _YtDlpLogger:
    """Capture yt-dlp warnings/errors and hide its normal output."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def debug(self, message: str) -> None:
        pass

    def info(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        self._add(message)

    def error(self, message: str) -> None:
        self._add(message)

    def _add(self, message: str) -> None:
        text = str(message).strip()
        if text:
            self.messages.append(text)


def _yt_dlp_options() -> dict:
    """Parse yt-dlp options, auto-loading the user's own yt-dlp config.

    ``parse_options(None)`` loads the user's config files but also parses ``sys.argv``;
    temporarily hide our own CLI arguments so only the user's yt-dlp config applies.
    """
    original_argv = sys.argv
    try:
        sys.argv = [original_argv[0] if original_argv else "navity"]
        _parser, _opts, _urls, ydl_opts = yt_dlp.parse_options(None)
    finally:
        sys.argv = original_argv
    return ydl_opts


def _is_unresolved_music_video(entry: TrackEntry) -> bool:
    return (entry.isMusicVideo or is_music_video(entry)) and not entry.musicVideoOf


def phase_download(
    resolution: PlaylistResolution, progress: ProgressTracker | None = None
) -> PlaylistResolution:
    n = len(resolution.tracks)
    tracker = progress or ProgressTracker()
    stage = tracker.stage("Download", n)
    try:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DownloadError(f"Could not create downloads directory {RAW_DIR}: {exc}") from exc

    # Start from yt-dlp's parsed options (which auto-load the user's own config) and
    # apply our download essentials on top.
    try:
        base_opts = _yt_dlp_options()
    except Exception as exc:
        raise DownloadError(f"Could not load yt-dlp options: {exc}") from exc
    base_opts["format"] = "bestaudio[ext=m4a]/bestaudio"
    base_opts["merge_output_format"] = "m4a"
    base_opts["writethumbnail"] = True
    base_opts["noplaylist"] = True
    # The fallback audio stream may not be m4a (e.g. webm/opus) — extract/convert to m4a
    # so the cached file is always a real m4a that can be tagged.
    postprocessors = [
        pp
        for pp in (base_opts.get("postprocessors") or [])
        if pp.get("key") != "FFmpegExtractAudio"
    ]
    postprocessors.append(
        {
            "key": "FFmpegExtractAudio",
            "preferredcodec": "m4a",
            "preferredquality": "0",
        }
    )
    base_opts["postprocessors"] = postprocessors

    for tr in resolution.tracks:
        stage.set_detail(tr.title or tr.videoId or "unknown")
        try:
            vid = tr.videoId
            if not vid:
                logger.warning("%s: no video id", tr.title)
                continue
            track_dir = RAW_DIR / cache_key(vid)
            audio_f = track_dir / "audio.m4a"

            if audio_f.exists() and find_cover(track_dir) is not None:
                continue
            if not tr.isAvailable:
                logger.warning("%s: unavailable", tr.title)
                continue
            if _is_unresolved_music_video(tr):
                # We only ever save actual audio tracks (ATVs); music videos themselves
                # are skipped.
                logger.warning("%s: music video not resolved to an audio track", tr.title)
                continue

            try:
                track_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                logger.error("%s: %s", tr.title, exc)
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            ydl_logger = _YtDlpLogger()
            ydl_opts = {
                **base_opts,
                "outtmpl": str(track_dir / "audio.%(ext)s"),
                "logger": ydl_logger,
                "quiet": True,
                "no_warnings": True,
                "noprogress": True,
            }
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])
            except Exception as exc:
                details = "; ".join(ydl_logger.messages) if ydl_logger.messages else str(exc)
                logger.error("%s: download failed: %s", tr.title, details)
        finally:
            stage.advance()

    return resolution
