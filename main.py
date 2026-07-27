import os
import sys
import time
import re
from pypresence import Presence
import json
import datetime as dt
from urllib.parse import urlparse

DEFAULT_LOG_PATH = os.path.join(
    os.path.expanduser('~'),
    'Library/Containers/com.netease.163music/Data/Documents/storage/Logs/music.163.log',
)
# Discord rejects details/state longer than 128 characters
MAX_FIELD_LENGTH = 128
MAX_DURATION_SECONDS = 24 * 60 * 60


def follow(thefile):
    # seek the end of the file
    thefile.seek(0, os.SEEK_END)

    # start infinite loop
    while True:
        # read last line of file
        line = thefile.readline()
        # sleep if file hasn't been updated
        if not line:
            time.sleep(0.1)
            continue

        yield line


# for calculating elapsed time - WIP, replacable with int(time.time()) for the current application
def epoch_convert(human_time):
    pattern = '%Y-%m-%d %H:%M:%S'
    epoch_time = int(time.mktime(time.strptime(human_time, pattern)))
    return epoch_time


def get_client_id():
    client_id = os.environ.get('NETEASE_RPC_CLIENT_ID', '').strip()
    if not client_id.isdigit():
        sys.exit(
            'Set NETEASE_RPC_CLIENT_ID to the numeric application ID of your '
            'Discord application (https://discord.com/developers/applications).'
        )
    return client_id


def get_log_path():
    path = os.path.realpath(os.environ.get('NETEASE_RPC_LOG_PATH', DEFAULT_LOG_PATH))
    home = os.path.realpath(os.path.expanduser('~'))
    if os.path.commonpath([home, path]) != home:
        sys.exit('NETEASE_RPC_LOG_PATH must point to a file inside the home directory.')
    return path


def clean_text(value):
    if not isinstance(value, str):
        return None
    # log lines are attacker-influenceable (song metadata), so strip control characters
    value = re.sub(r'[\x00-\x1f\x7f]', ' ', value).strip()
    if not value:
        return None
    return value[:MAX_FIELD_LENGTH]


def clean_image_url(value):
    if not isinstance(value, str):
        return None
    parsed = urlparse(value.strip())
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return None
    return value.strip()[:256]


def parse_song(line):
    match = re.search(r'({"playId".+)', line)
    if not match:
        return None
    try:
        info = json.loads(match.group(1))
    except ValueError:
        return None
    if not isinstance(info, dict):
        return None

    song = clean_text(info.get('songName'))
    if song is None:
        return None
    try:
        duration = round(float(info.get('duration', 0)))
    except (TypeError, ValueError):
        duration = 0
    duration = min(max(duration, 0), MAX_DURATION_SECONDS)

    return {
        'song': song,
        'album': clean_text(info.get('albumName')) or 'Unknown album',
        'artist': clean_text(info.get('artistName')) or 'Unknown artist',
        'image': clean_image_url(info.get('url')),
        'duration': str(dt.timedelta(seconds=duration)),
    }


def parse_start_time(line):
    match = re.search(r'(?<=\[).+?(?=\])', line)
    if match:
        try:
            return epoch_convert(match.group(0))
        except (ValueError, OverflowError):
            pass
    return int(time.time())


if __name__ == '__main__':
    RPC = Presence(get_client_id())
    RPC.connect()
    reg_newsong = re.compile(r'songName')
    with open(get_log_path(), 'r', errors='replace') as logfile:
        # iterate over the generator
        for line in follow(logfile):
            if not reg_newsong.search(line):
                continue
            # extract song info from netease log file
            current = parse_song(line)
            if current is None:
                continue
            # update relevant song data to discord RPC
            RPC.update(
                details=current['song'] + ' (' + current['duration'] + ')',
                state=current['artist'] + ' | ' + current['album'],
                large_image=current['image'],
                start=parse_start_time(line),
            )
"""
        if reg_status.search(line):
            if reg_status.search(line).group(0) == "pause":
                paused_time = epoch_convert(reg_time.search(line).group(0))
                RPC.update(small_image='pause',end = int(time.time()))
            elif reg_status.search(line).group(0) == "resume":
                RPC.update(small_image='play')
"""

