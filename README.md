# Navity

Include proper song metadata in YouTube Music.

Navity runs downloads through a persistent background queue. Add YouTube URLs from the
CLI; a systemd service processes the queue, downloads tagged audio and writes it into a
[Navidrome](https://navidrome.org) library. The library path is part of the service
configuration, not an argument on queue commands.

Tags use Navidrome's plural artist tags (`artists` / `albumartists`); singular
`artist` / `albumartist` tags are not written.

Any YouTube url works: a playlist, an album or a single song. A song resolves to the
album it belongs to and the whole album is then saved (even when the song URL carries a
`list=RD...` / mix query parameter from the YouTube Music player).

## Systemd service

Install and start the user service with the library path it should write to (run this
from the virtual environment / Python installation you want the service to use):

```bash
navity service install /path/to/navidrome/library
# logs:
journalctl --user -u navity.service -f
```

`navity service install <library_path>` stores the library path in the service config
(`config.json` in the platform state directory, also exported as
`NAVITY_LIBRARY_PATH` in the unit), writes `~/.config/systemd/user/navity.service` with
an `ExecStart` pointing at the current Python interpreter, reloads systemd and enables
and starts the unit. `--library PATH` is accepted as an alias for the positional path.
Useful variants:

```bash
navity service install /path/to/library --no-start   # enable only
navity service install /path/to/library --system     # /etc/systemd/system (needs root)
navity service unit /path/to/library                 # just print the unit
navity service unit                                  # use the saved config path
navity service status                                # start / stop / restart also work
navity service uninstall
```

A checked-in unit that runs `navity worker` from `PATH` is available at
`packaging/navity.service` for manual installation.

## Queue CLI

```bash
navity add <youtube_url>             # enqueue a job and wake the worker
navity list                          # list jobs (alias: ls; --status, --json)
navity status [JOB_ID]               # queue/worker summary or one job (--json)
navity remove <job_id>...            # remove jobs that are not running (alias: rm)
navity retry <job_id>...             # requeue failed jobs
navity discover on|off               # toggle automatic related-album discovery
```

For example:

```bash
navity add "https://music.youtube.com/playlist?list=PLGuOJ7hPNiJA"
navity status
```

To run a single URL immediately in the foreground with Rich progress bars (no queue),
using the configured library path:

```bash
navity run <youtube_url>
```

The service runs `navity worker`. It processes jobs one at a time, updates each job's
stage/status/error in the queue, survives restarts (interrupted running jobs are
recovered and requeued), and refuses to start a second worker. `navity worker --once`
drains the currently queued jobs and exits; `--progress` shows Rich bars in the
foreground.

When `navity discover on` is set, the worker continuously discovers related albums
whenever the queue drains: it scans the tags of the whole library (not only albums that
were queued), selects library seeds in round-robin order so coverage stays even across all
albums, asks YouTube Music for albums related to that seed track, skips albums already in
the library, queue or discovery history, and enqueues up to five new albums through the
normal queue. Discovered albums can therefore be listed, inspected, retried and removed
with the same queue commands as any other job. Continuous passes keep trying the next
library seed at the worker poll interval while idle, and process discovered albums as they
are enqueued. Discovery progress is stored in `discovery.json` in the state directory.
Toggle it off again with `navity discover off`; `navity discover` (or
`navity discover status`) shows the current setting.

Each job goes through the same three stages as before:

1. **resolve** — collect the albums of the playlist (or the song's album) and resolve every
   song of every album in full
2. **download** — download each track as m4a via `yt-dlp` (your own yt-dlp config is loaded)
   along with the album art
3. **library** — write the tracks into a Navidrome-compatible library at the configured
   path (artist / album / track folder and file names are sanitized human-readable names
   with a short hash of the YouTube id so names can never collide; album folders include
   a hash of the YouTube album id so same-named album versions stay separate)

## Storage

The persistent queue, service config and discovery state live in the platform state
directory for `navity` (`$XDG_STATE_HOME/navity` on Linux, via `platformdirs`; override
with `NAVITY_STATE_DIR`). The queue JSON is guarded by an advisory lock, replaced
atomically on every change, and a wake FIFO lets `navity add` / `retry` wake an idle
worker immediately. The service config (`config.json`) stores the configured Navidrome
library path and the discovery toggle; `discovery.json` tracks round-robin seed progress
and already discovered albums.

Audio metadata is cached under the platform cache directory for `navity`
(`$XDG_CACHE_HOME/navity` on Linux, `~/Library/Caches/navity` on macOS, etc., via
`platformdirs`), separately from the queue so clearing the cache never loses jobs. Cache
keys are hashes of the YouTube ids and writes are atomic.

By default library usage is quiet; the CLI logs progress via Rich (`-v` for debug
logging) and only logs songs when they fail.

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
