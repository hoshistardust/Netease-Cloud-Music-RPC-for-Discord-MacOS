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


def test_parse_song_raises_on_invalid_json():
    with pytest.raises(main.LogFormatError, match='not valid JSON'):
        main.parse_song('[2023-01-15 12:00:00] songName {"playId": "1", oops')


def test_parse_song_raises_on_missing_field():
    payload = {k: v for k, v in PAYLOAD.items() if k != 'albumName'}
    with pytest.raises(main.LogFormatError, match='albumName'):
        main.parse_song('[2023-01-15 12:00:00] songName ' + json.dumps(payload))


def test_parse_song_raises_on_unusable_duration():
    payload = dict(PAYLOAD, duration='not a number')
    with pytest.raises(main.LogFormatError, match='duration'):
        main.parse_song('[2023-01-15 12:00:00] songName ' + json.dumps(payload))


def test_line_timestamp_ignores_unparsable_time():
    assert main.line_timestamp('[not a date] songName') is None


def test_follow_recovers_from_read_errors(monkeypatch):
    monkeypatch.setattr(main.time, 'sleep', lambda _: None)

    class FailingFile(FakeFile):
        def readline(self):
            if self.reads and self.reads[0] == 'boom':
                self.reads.pop(0)
                raise OSError('device not configured')
            return super().readline()

    handle = FailingFile(['boom', 'first\n'])
    assert next(main.follow(handle)) == 'first\n'


def test_follow_reopens_rotated_file(tmp_path, monkeypatch):
    path = tmp_path / 'music.163.log'
    path.write_text('old line\n' * 10)

    def append():
        with path.open('a') as handle:
            handle.write('appended\n')

    def rotate():
        path.write_text('after rotation\n')

    # follow() only polls while idle, so drive the file changes from sleep().
    pending = iter([append, rotate])
    monkeypatch.setattr(main.time, 'sleep', lambda _: next(pending, lambda: None)())

    with open(path, 'r') as handle:
        lines = main.follow(handle, str(path))
        assert next(lines) == 'appended\n'
        assert next(lines) == 'after rotation\n'


class BrokenRPC(FakeRPC):
    def __init__(self, error):
        super().__init__()
        self.error = error
        self.closed = False

    def update(self, **kwargs):
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        super().update(**kwargs)

    def close(self):
        self.closed = True


def test_publish_or_reconnect_reconnects_after_broken_pipe(monkeypatch):
    fresh = FakeRPC()
    monkeypatch.setattr(main, 'reconnect', lambda client_id: fresh)
    broken = BrokenRPC(main.PipeClosed())

    result = main.publish_or_reconnect(broken, main.parse_song(LINE), None, 'id')

    assert result is fresh
    assert broken.closed
    assert len(fresh.updates) == 1


def test_publish_or_reconnect_keeps_client_when_discord_rejects_payload():
    rpc = BrokenRPC(main.DiscordError(1, 'bad image'))

    result = main.publish_or_reconnect(rpc, main.parse_song(LINE), None, 'id')

    assert result is rpc
    assert rpc.updates == []


def test_reconnect_waits_for_discord_to_come_back(monkeypatch):
    sleeps = []
    monkeypatch.setattr(main.time, 'sleep', sleeps.append)
    fresh = FakeRPC()
    attempts = iter([main.DiscordNotFound(), main.DiscordNotFound(), fresh])

    def fake_connect(client_id):
        result = next(attempts)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(main, 'connect', fake_connect)

    assert main.reconnect('id') is fresh
    assert sleeps == [main.RECONNECT_DELAY] * 3
