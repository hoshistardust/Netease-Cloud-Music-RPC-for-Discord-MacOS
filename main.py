import datetime as dt
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import Any, Iterator, Optional, TextIO
from urllib.parse import urlparse

from pypresence import Presence

DEFAULT_LOG_PATH = os.path.join(
    os.path.expanduser('~'),
    'Library/Containers/com.netease.163music/Data/Documents/storage/Logs/music.163.log',
)

POLL_INTERVAL = 0.1
TIME_PATTERN = '%Y-%m-%d %H:%M:%S'

# Discord rejects details/state longer than 128 characters
MAX_FIELD_LENGTH = 128
MAX_IMAGE_URL_LENGTH = 256
MAX_DURATION_SECONDS = 24 * 60 * 60

RE_NEW_SONG = re.compile(r'songName')
RE_LOG_TIME = re.compile(r'(?<=\[).+?(?=\])')
RE_SONG_PAYLOAD = re.compile(r'({"playId".+)')
RE_CONTROL_CHARS = re.compile(r'[\x00-\x1f\x7f]')


def clean_text(value: Any, fallback: Optional[str] = None) -> Optional[str]:
    """Strip control characters and truncate a presence field, or return fallback."""
    if not isinstance(value, str):
        return fallback
    cleaned = RE_CONTROL_CHARS.sub(' ', value).strip()
    return cleaned[:MAX_FIELD_LENGTH] if cleaned else fallback


def clean_image_url(value: Any) -> Optional[str]:
    """Return value if it is an http(s) URL, otherwise None."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return None
    return url[:MAX_IMAGE_URL_LENGTH]


def clean_duration(value: Any) -> str:
    try:
        seconds = round(float(value))
    except (TypeError, ValueError):
        seconds = 0
    return str(dt.timedelta(seconds=min(max(seconds, 0), MAX_DURATION_SECONDS)))


@dataclass
class Song:
    name: str
    artist: str
    album: str
    image: Optional[str]
    duration: str

    @classmethod
    def from_log_payload(cls, payload: Any) -> Optional['Song']:
        """Build a Song from log metadata, or None if the payload is unusable.

        Log contents are remote-controlled, so every field is validated here.
        """
        if not isinstance(payload, dict):
            return None
        name = clean_text(payload.get('songName'))
        if name is None:
            return None
        return cls(
            name=name,
            artist=clean_text(payload.get('artistName'), 'Unknown artist'),
            album=clean_text(payload.get('albumName'), 'Unknown album'),
            image=clean_image_url(payload.get('url')),
            duration=clean_duration(payload.get('duration')),
        )


def follow(thefile: TextIO) -> Iterator[str]:
    """Yield lines appended to an already opened file, tail -f style."""
    thefile.seek(0, os.SEEK_END)
    while True:
        line = thefile.readline()
        if not line:
            time.sleep(POLL_INTERVAL)
            continue
        yield line


def epoch_convert(human_time: str) -> int:
    return int(time.mktime(time.strptime(human_time, TIME_PATTERN)))


def parse_song(line: str) -> Optional[Song]:
    """Return the song described by a log line, or None if it has none."""
    if not RE_NEW_SONG.search(line):
        return None
    match = RE_SONG_PAYLOAD.search(line)
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except ValueError:
        return None
    return Song.from_log_payload(payload)


def line_timestamp(line: str) -> Optional[int]:
    match = RE_LOG_TIME.search(line)
    if not match:
        return None
    try:
        return epoch_convert(match.group(0))
    except (ValueError, OverflowError):
        return None


def publish(rpc: Presence, song: Song, start: Optional[int]) -> None:
    rpc.update(
        details=f'{song.name} ({song.duration})',
        state=f'{song.artist} | {song.album}',
        large_image=song.image,
        start=start,
    )


def get_client_id() -> str:
    client_id = os.environ.get('DISCORD_CLIENT_ID', '').strip()
    if not client_id.isdigit():
        sys.exit(
            'Set DISCORD_CLIENT_ID to the numeric application ID of your Discord '
            'application (https://discord.com/developers/applications).'
        )
    return client_id


def get_log_path() -> str:
    path = os.path.realpath(os.environ.get('NETEASE_LOG_PATH', DEFAULT_LOG_PATH))
    home = os.path.realpath(os.path.expanduser('~'))
    if os.path.commonpath([home, path]) != home:
        sys.exit('NETEASE_LOG_PATH must point to a file inside the home directory.')
    return path


def main() -> None:
    rpc = Presence(get_client_id())
    rpc.connect()

    with open(get_log_path(), 'r', errors='replace') as logfile:
        for line in follow(logfile):
            song = parse_song(line)
            if song is None:
                continue
            publish(rpc, song, line_timestamp(line))


if __name__ == '__main__':
    main()
