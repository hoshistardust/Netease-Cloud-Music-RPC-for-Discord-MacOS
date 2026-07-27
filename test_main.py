import itertools
import json
import os
import time

import pytest

import main

PAYLOAD = {
    'playId': '1',
    'songName': 'Song',
    'albumName': 'Album',
    'artistName': 'Artist',
    'url': 'https://example.com/cover.jpg',
    'duration': 215.4,
}

LINE = '[2023-01-15 12:00:00] player songName ' + json.dumps(PAYLOAD)


def test_parse_song_extracts_metadata():
    song = main.parse_song(LINE)
    assert song == main.Song(
        name='Song',
        artist='Artist',
        album='Album',
        image='https://example.com/cover.jpg',
        duration='0:03:35',
    )


def test_parse_song_ignores_unrelated_lines():
    assert main.parse_song('[2023-01-15 12:00:00] player heartbeat') is None


def test_parse_song_ignores_song_line_without_payload():
    assert main.parse_song('[2023-01-15 12:00:00] songName missing payload') is None


def test_line_timestamp_matches_epoch_convert():
    assert main.line_timestamp(LINE) == main.epoch_convert('2023-01-15 12:00:00')


def test_line_timestamp_without_bracketed_time():
    assert main.line_timestamp('songName no timestamp') is None


def test_epoch_convert_roundtrip():
    epoch = main.epoch_convert('2023-01-15 12:00:00')
    assert time.strftime(main.TIME_PATTERN, time.localtime(epoch)) == '2023-01-15 12:00:00'


def test_epoch_convert_returns_int():
    assert isinstance(main.epoch_convert('2023-01-15 12:30:45'), int)


def test_epoch_convert_one_second_delta():
    base = main.epoch_convert('2023-01-15 12:30:45')
    later = main.epoch_convert('2023-01-15 12:30:46')
    assert later - base == 1


@pytest.mark.parametrize('bad', ['not a timestamp', '2023/01/15 12:30:45', ''])
def test_epoch_convert_rejects_malformed_input(bad):
    with pytest.raises(ValueError):
        main.epoch_convert(bad)


class FakeFile:
    """File-like object whose readline returns '' when no data is pending."""

    def __init__(self, reads):
        self.reads = list(reads)
        self.seeks = []

    def seek(self, offset, whence=0):
        self.seeks.append((offset, whence))

    def readline(self):
        return self.reads.pop(0) if self.reads else ''


def test_follow_seeks_to_end_and_waits_for_new_lines(monkeypatch):
    sleeps = []
    monkeypatch.setattr(main.time, 'sleep', sleeps.append)
    handle = FakeFile(['', 'first\n', 'second\n'])

    assert list(itertools.islice(main.follow(handle), 2)) == ['first\n', 'second\n']
    assert handle.seeks == [(0, os.SEEK_END)]
    assert sleeps == [main.POLL_INTERVAL]


class FakeRPC:
    def __init__(self):
        self.updates = []

    def update(self, **kwargs):
        self.updates.append(kwargs)


@pytest.mark.parametrize('start', [1673784000, None])
def test_publish_formats_presence_fields(start):
    rpc = FakeRPC()
    main.publish(rpc, main.parse_song(LINE), start)
    assert rpc.updates == [
        {
            'details': 'Song (0:03:35)',
            'state': 'Artist | Album',
            'large_image': 'https://example.com/cover.jpg',
            'start': start,
        }
    ]
