# YouTube Metadata Enhancer

Include proper song metadata in YouTube Music.

## Usage

Resolve a playlist, fetch lyrics and download tagged audio into a
[Navidrome](https://navidrome.org) music library:

```bash
python -m youtubemetadata.pipeline <youtube_url> <library_path>
```

Any YouTube url works: a playlist, an album or a single song. A song resolves to the
album it belongs to and the whole album is then saved.

For example:

```bash
python -m youtubemetadata.pipeline "https://music.youtube.com/playlist?list=PLGuOJ7hPNiJA" /path/to/navidrome/library
```

The CLI runs the full flow:

1. **resolve** — collect the albums of the playlist (or the song's album) and resolve every
   song of every album in full
2. **lyrics** — fetch lyrics for the resolved tracks
3. **download** — download each track as m4a via `yt-dlp` (your own yt-dlp config is loaded)
   along with the album art
4. **library** — write the tracks into a Navidrome-compatible library at the given path
   (artist / album / track folder and file names use underscores instead of spaces or
   special characters; album folders carry the YouTube album id so same-named album
   versions stay separate)

Raw YouTube Music metadata responses are cached under `$XDG_CACHE_HOME/youtubemetadata`
(or `~/.cache/youtubemetadata`).
