import datetime as dt
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Iterator, Optional, TextIO

from pypresence import Presence

# Input your discord application client ID here, or set the DISCORD_CLIENT_ID
# environment variable.
DEFAULT_CLIENT_ID = 'Your Client ID here'

DEFAULT_LOG_PATH = os.path.join(
    os.path.expanduser('~'),
    'Library/Containers/com.netease.163music/Data/Documents/storage/Logs/music.163.log',
)

POLL_INTERVAL = 0.1
TIME_PATTERN = '%Y-%m-%d %H:%M:%S'

RE_NEW_SONG = re.compile(r'songName')
RE_LOG_TIME = re.compile(r'(?<=\[).+?(?=\])')
RE_SONG_PAYLOAD = re.compile(r'({"playId".+)')


@dataclass
class Song:
    name: str
    artist: str
    album: str
    image: str
    duration: str

    @classmethod
    def from_log_payload(cls, payload: dict) -> 'Song':
        duration = dt.timedelta(seconds=round(float(payload['duration'])))
        return cls(
            name=payload['songName'],
            artist=payload['artistName'],
            album=payload['albumName'],
            image=payload['url'],
            duration=str(duration),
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
    return Song.from_log_payload(json.loads(match.group(1)))


def line_timestamp(line: str) -> Optional[int]:
    match = RE_LOG_TIME.search(line)
    return epoch_convert(match.group(0)) if match else None


def publish(rpc: Presence, song: Song, start: Optional[int]) -> None:
    rpc.update(
        details=f'{song.name} ({song.duration})',
        state=f'{song.artist} | {song.album}',
        large_image=song.image,
        start=start,
    )


def main() -> None:
    client_id = os.environ.get('DISCORD_CLIENT_ID', DEFAULT_CLIENT_ID)
    log_path = os.environ.get('NETEASE_LOG_PATH', DEFAULT_LOG_PATH)

    rpc = Presence(client_id)
    rpc.connect()

    with open(log_path, 'r') as logfile:
        for line in follow(logfile):
            song = parse_song(line)
            if song is None:
                continue
            publish(rpc, song, line_timestamp(line))


if __name__ == '__main__':
    main()
