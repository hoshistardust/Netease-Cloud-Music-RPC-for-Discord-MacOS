import datetime as dt
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import Iterator, Optional, TextIO

from pypresence import Presence
from pypresence.exceptions import (
    DiscordError,
    DiscordNotFound,
    InvalidID,
    InvalidPipe,
    PipeClosed,
    PyPresenceException,
)

# Input your discord application client ID here, or set the DISCORD_CLIENT_ID
# environment variable.
DEFAULT_CLIENT_ID = 'Your Client ID here'

DEFAULT_LOG_PATH = os.path.join(
    os.path.expanduser('~'),
    'Library/Containers/com.netease.163music/Data/Documents/storage/Logs/music.163.log',
)

POLL_INTERVAL = 0.1
RECONNECT_DELAY = 15
TIME_PATTERN = '%Y-%m-%d %H:%M:%S'

RE_NEW_SONG = re.compile(r'songName')
RE_LOG_TIME = re.compile(r'(?<=\[).+?(?=\])')
RE_SONG_PAYLOAD = re.compile(r'({"playId".+)')

logger = logging.getLogger('netease-rpc')


class LogFormatError(ValueError):
    """A log line looked like song data but could not be used."""


@dataclass
class Song:
    name: str
    artist: str
    album: str
    image: str
    duration: str

    @classmethod
    def from_log_payload(cls, payload: dict) -> 'Song':
        try:
            duration = dt.timedelta(seconds=round(float(payload['duration'])))
            return cls(
                name=payload['songName'],
                artist=payload['artistName'],
                album=payload['albumName'],
                image=payload['url'],
                duration=str(duration),
            )
        except KeyError as exc:
            raise LogFormatError(f'song payload is missing field {exc}') from exc
        except (TypeError, ValueError) as exc:
            raise LogFormatError(f'song payload has an unusable duration: {exc}') from exc


def follow(thefile: TextIO, path: Optional[str] = None) -> Iterator[str]:
    """Yield lines appended to an already opened file, tail -f style.

    When path is given, the file is reopened if it is truncated or rotated,
    which otherwise leaves the tail silently stuck on a dead handle.
    """
    thefile.seek(0, os.SEEK_END)
    position = thefile.tell() if path else 0
    while True:
        try:
            line = thefile.readline()
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning('Could not read from the log file: %s', exc)
            line = ''

        if line:
            if path:
                position = thefile.tell()
            yield line
            continue

        if path and _is_rotated(path, position):
            logger.info('Log file %s was rotated, reopening', path)
            thefile.close()
            try:
                thefile = open(path, 'r')
            except OSError as exc:
                raise SystemExit(f'Could not reopen the rotated log at {path}: {exc}') from exc
            position = 0
            continue

        time.sleep(POLL_INTERVAL)


def _is_rotated(path: str, position: int) -> bool:
    try:
        return os.stat(path).st_size < position
    except OSError as exc:
        logger.warning('Could not stat %s: %s', path, exc)
        return False


def epoch_convert(human_time: str) -> int:
    return int(time.mktime(time.strptime(human_time, TIME_PATTERN)))


def parse_song(line: str) -> Optional[Song]:
    """Return the song described by a log line, or None if it has none.

    Raises LogFormatError if the line carries a song payload that cannot be
    decoded, so callers can log the bad line instead of dying on it.
    """
    if not RE_NEW_SONG.search(line):
        return None
    match = RE_SONG_PAYLOAD.search(line)
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise LogFormatError(f'song payload is not valid JSON: {exc}') from exc
    if not isinstance(payload, dict):
        raise LogFormatError(f'song payload is a {type(payload).__name__}, expected an object')
    return Song.from_log_payload(payload)


def line_timestamp(line: str) -> Optional[int]:
    match = RE_LOG_TIME.search(line)
    if not match:
        return None
    try:
        return epoch_convert(match.group(0))
    except (ValueError, OverflowError) as exc:
        logger.warning('Ignoring unparsable log timestamp %r: %s', match.group(0), exc)
        return None


def connect(client_id: str) -> Presence:
    """Connect to Discord once.

    Propagates DiscordNotFound so callers can decide whether to wait for
    Discord or give up; a rejected client ID is never recoverable and exits.
    """
    rpc = Presence(client_id)
    try:
        rpc.connect()
    except InvalidID as exc:
        raise SystemExit(
            f'Discord rejected client ID {client_id!r}. Check the application ID '
            f'from the developer portal: {exc}'
        ) from exc
    return rpc


def reconnect(client_id: str) -> Presence:
    """Wait for Discord to come back, retrying until it accepts a connection."""
    while True:
        time.sleep(RECONNECT_DELAY)
        try:
            return connect(client_id)
        except DiscordNotFound as exc:
            logger.warning(
                'Discord is not available (%s), retrying in %ss', exc, RECONNECT_DELAY
            )


def publish(rpc: Presence, song: Song, start: Optional[int]) -> None:
    rpc.update(
        details=f'{song.name} ({song.duration})',
        state=f'{song.artist} | {song.album}',
        large_image=song.image,
        start=start,
    )


def publish_or_reconnect(rpc: Presence, song: Song, start: Optional[int], client_id: str) -> Presence:
    """Publish a presence update, reconnecting for as long as Discord is away.

    Returns the client to keep using, which may be a fresh connection.
    """
    while True:
        try:
            publish(rpc, song, start)
            return rpc
        except DiscordError as exc:
            # Discord refused this payload (e.g. a rejected cover URL); keep watching.
            logger.error('Discord rejected the presence update for %r: %s', song.name, exc)
            return rpc
        except (InvalidPipe, PipeClosed, ConnectionError) as exc:
            logger.warning('Lost connection to Discord (%s), reconnecting', exc)

        try:
            rpc.close()
        except (PyPresenceException, OSError) as exc:
            logger.debug('Ignoring error while closing the dead connection: %s', exc)

        rpc = reconnect(client_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    client_id = os.environ.get('DISCORD_CLIENT_ID', DEFAULT_CLIENT_ID)
    log_path = os.environ.get('NETEASE_LOG_PATH', DEFAULT_LOG_PATH)

    if not client_id or client_id == DEFAULT_CLIENT_ID:
        raise SystemExit(
            'No Discord client ID configured. Set DISCORD_CLIENT_ID or edit '
            'DEFAULT_CLIENT_ID with the application ID from '
            'https://discord.com/developers/applications.'
        )

    try:
        rpc = connect(client_id)
    except DiscordNotFound as exc:
        raise SystemExit(f'Discord is not running: {exc}') from exc
    logger.info('Connected to Discord, watching %s', log_path)

    try:
        logfile = open(log_path, 'r')
    except OSError as exc:
        raise SystemExit(
            f'Could not open the Netease Cloud Music log at {log_path}: {exc}. Make '
            'sure the app is installed, or set NETEASE_LOG_PATH.'
        ) from exc

    with logfile:
        for line in follow(logfile, log_path):
            try:
                song = parse_song(line)
            except LogFormatError as exc:
                logger.warning('Skipping unusable log line: %s', exc)
                continue
            if song is None:
                continue
            rpc = publish_or_reconnect(rpc, song, line_timestamp(line), client_id)
            logger.info('Now playing: %s - %s', song.artist, song.name)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
