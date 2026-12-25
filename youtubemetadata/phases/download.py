"""Phase 3 — download audio via yt-dlp for the resolved tracks."""

import sys

import yt_dlp

from youtubemetadata.models import PlaylistResolution
from youtubemetadata.paths import RAW_DIR, find_cover
from youtubemetadata.services import is_music_video


def _yt_dlp_options() -> dict:
    """Parse yt-dlp options, auto-loading the user's own yt-dlp config.

    ``parse_options(None)`` loads the user's config files but also parses ``sys.argv``;
    temporarily hide our own CLI arguments so only the user's yt-dlp config applies.
    """
    original_argv = sys.argv
    try:
        sys.argv = [original_argv[0] if original_argv else "youtubemetadata"]
        _parser, _opts, _urls, ydl_opts = yt_dlp.parse_options(None)
    finally:
        sys.argv = original_argv
    return ydl_opts


def phase_download(resolution: PlaylistResolution) -> PlaylistResolution:
    n = len(resolution.tracks)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    print(f"\n{'=' * 60}")
    print(f"PHASE 3 — Download audio  ({n} tracks)")
    print(f"{'=' * 60}")

    # start from yt-dlp's parsed options (which auto-load the user's own config) and
    # apply our download essentials on top
    base_opts = _yt_dlp_options()
    base_opts["format"] = "bestaudio[ext=m4a]/bestaudio"
    base_opts["merge_output_format"] = "m4a"
    base_opts["writethumbnail"] = True
    base_opts["noplaylist"] = True
    # the fallback audio stream may not be m4a (e.g. webm/opus) — extract/convert to m4a
    # so the cached file is always a real m4a that can be tagged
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

    for i, tr in enumerate(resolution.tracks, 1):
        vid = tr.videoId
        track_dir = RAW_DIR / vid
        audio_f = track_dir / "audio.m4a"

        if audio_f.exists() and find_cover(track_dir) is not None:
            print(f"  [{i}/{n}] ⏭  {tr.title}  (cached)")
            continue
        if not tr.isAvailable:
            print(f"  [{i}/{n}] ⏭  {tr.title}  (unavailable)")
            continue
        if is_music_video(tr):
            # we only ever save actual audio tracks (ATVs); music videos themselves are skipped
            print(
                f"  [{i}/{n}] ⏭  {tr.title}  "
                f"(music video → audio track {tr.musicVideoOf or vid} not resolved)"
            )
            continue

        track_dir.mkdir(parents=True, exist_ok=True)
        url = f"https://www.youtube.com/watch?v={vid}"
        ydl_opts = {**base_opts, "outtmpl": str(track_dir / "audio.%(ext)s")}
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
            print(f"  [{i}/{n}] ✓ {tr.title}")
        except Exception as e:
            print(f"  [{i}/{n}] ✗ {tr.title}  {e}")

    return resolution
