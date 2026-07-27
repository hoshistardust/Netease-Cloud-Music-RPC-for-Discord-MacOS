import itertools
import os
import time

import pytest

import main


class FakeFile:
    """Minimal stand-in for a file object used to drive follow().

    readline() returns each queued line in turn, then empty strings (the
    signal follow() uses to mean "no new data yet").
    """

    def __init__(self, lines):
        self._lines = list(lines)
        self.seek_calls = []

    def seek(self, offset, whence=0):
        self.seek_calls.append((offset, whence))

    def readline(self):
        if self._lines:
            return self._lines.pop(0)
        return ""


class TestEpochConvert:
    def test_roundtrip_matches_local_time(self):
        # A human-readable timestamp formatted from a known epoch (in local
        # time) should convert back to that same epoch.
        epoch = 1_600_000_000
        human_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch))
        assert main.epoch_convert(human_time) == epoch

    def test_returns_int(self):
        result = main.epoch_convert("2023-01-15 12:30:45")
        assert isinstance(result, int)

    def test_one_second_difference(self):
        base = main.epoch_convert("2023-01-15 12:30:45")
        later = main.epoch_convert("2023-01-15 12:30:46")
        assert later - base == 1

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError):
            main.epoch_convert("not a timestamp")

    def test_wrong_delimiter_raises(self):
        with pytest.raises(ValueError):
            main.epoch_convert("2023/01/15 12:30:45")


class TestFollow:
    def test_returns_generator(self):
        gen = main.follow(FakeFile([]))
        assert hasattr(gen, "__next__")
        gen.close()

    def test_seeks_to_end_before_reading(self):
        fake = FakeFile(["a\n"])
        gen = main.follow(fake)
        next(gen)
        assert fake.seek_calls[0] == (0, os.SEEK_END)

    def test_yields_lines_in_order(self):
        gen = main.follow(FakeFile(["line 1\n", "line 2\n", "line 3\n"]))
        lines = list(itertools.islice(gen, 3))
        assert lines == ["line 1\n", "line 2\n", "line 3\n"]

    def test_waits_on_empty_reads_then_yields(self, monkeypatch):
        # An empty readline() means "no new data yet": follow() should sleep
        # and retry rather than yielding the empty string.
        sleeps = []
        monkeypatch.setattr(main.time, "sleep", lambda seconds: sleeps.append(seconds))
        gen = main.follow(FakeFile(["", "", "real line\n"]))
        assert next(gen) == "real line\n"
        assert sleeps == [0.1, 0.1]
