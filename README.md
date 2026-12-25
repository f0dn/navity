# Navity

Include proper song metadata in YouTube Music.

## Usage

Resolve a playlist, download tagged audio and write it into a
[Navidrome](https://navidrome.org) music library:

```bash
python -m navity.pipeline <youtube_url> <library_path>
# or, after installing the project:
navity <youtube_url> <library_path>
```

Tags use Navidrome's plural artist tags (`artists` / `albumartists`); singular
`artist` / `albumartist` tags are not written.

Any YouTube url works: a playlist, an album or a single song. A song resolves to the
album it belongs to and the whole album is then saved.

For example:

```bash
navity "https://music.youtube.com/playlist?list=PLGuOJ7hPNiJA" /path/to/navidrome/library
```

The CLI runs the full flow:

1. **resolve** — collect the albums of the playlist (or the song's album) and resolve every
   song of every album in full
2. **download** — download each track as m4a via `yt-dlp` (your own yt-dlp config is loaded)
   along with the album art
3. **library** — write the tracks into a Navidrome-compatible library at the given path
   (artist / album / track folder and file names are sanitized human-readable names with a
   short hash of the YouTube id so names can never collide; album folders include a hash of
   the YouTube album id so same-named album versions stay separate)

Audio metadata is cached under the platform cache directory for `navity`
(`$XDG_CACHE_HOME/navity` on Linux, `~/Library/Caches/navity` on macOS, etc., via
`platformdirs`). Cache keys are hashes of the YouTube ids and writes are atomic.

By default library usage is quiet; the CLI logs progress via Rich (`-v` for debug
logging).

## Migrating older caches / libraries

Normal syncs do not migrate older layouts; run the migration script explicitly when
upgrading:

```bash
python migrate.py /path/to/navidrome/library
# or, after installing the project:
navity-migrate /path/to/navidrome/library
```

The script migrates the cache by default and every library path passed to it. Use
`--skip-cache` to migrate only libraries or `--cache-root PATH` to choose a cache.
Library migration only touches files carrying Navity tags (`yt_id` / `yt_album_id`);
other music in the library is left untouched.
