"""Tests for cli.py helpers: date parsing for --from / --to."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import click
import pytest
from click.testing import CliRunner

from bt747cli import cli
from bt747cli.cli import _parse_date, _parse_date_end
from bt747cli.errors import DownloadError


class TestParseDateStart:
    def test_date_only_is_midnight_utc(self):
        dt = _parse_date(None, None, "2026-07-09")
        assert dt == datetime(2026, 7, 9, 0, 0, 0, tzinfo=timezone.utc)

    def test_full_datetime(self):
        dt = _parse_date(None, None, "2026-07-09T12:34:56")
        assert dt == datetime(2026, 7, 9, 12, 34, 56, tzinfo=timezone.utc)

    def test_none_passthrough(self):
        assert _parse_date(None, None, None) is None

    def test_invalid_raises(self):
        with pytest.raises(click.BadParameter):
            _parse_date(None, None, "09.07.2026")


class TestParseDateEnd:
    def test_date_only_is_end_of_day(self):
        # A bare end date must include the whole day (inclusive filter).
        dt = _parse_date_end(None, None, "2026-07-09")
        assert dt == datetime(2026, 7, 9, 23, 59, 59, 999999, tzinfo=timezone.utc)

    def test_full_datetime_unchanged(self):
        dt = _parse_date_end(None, None, "2026-07-09T12:00:00")
        assert dt == datetime(2026, 7, 9, 12, 0, 0, tzinfo=timezone.utc)

    def test_none_passthrough(self):
        assert _parse_date_end(None, None, None) is None

    def test_invalid_raises(self):
        with pytest.raises(click.BadParameter):
            _parse_date_end(None, None, "notadate")


class TestDownloadSafety:
    @pytest.fixture
    def failing_device(self, monkeypatch):
        def fail(*args, **kwargs):
            raise DownloadError("Download incomplete")

        monkeypatch.setattr(cli, "SerialConnection", MagicMock())
        monkeypatch.setattr(cli, "download_log", fail)

    def test_failed_download_keeps_existing_file(self, failing_device, tmp_path):
        target = tmp_path / "raw.bin"
        target.write_bytes(b"good log")
        result = CliRunner().invoke(cli.main, ["download", "-o", str(target)])
        assert result.exit_code != 0
        assert "Download incomplete" in result.output
        assert target.read_bytes() == b"good log"

    def test_run_rejects_directory_before_connecting(self, monkeypatch, tmp_path):
        connection = MagicMock()
        monkeypatch.setattr(cli, "SerialConnection", connection)
        result = CliRunner().invoke(cli.main, ["run", "-o", str(tmp_path)])
        assert result.exit_code != 0
        connection.assert_not_called()

    def test_missing_output_directory_is_created(self, tmp_path):
        cli._prepare_output(str(tmp_path / "a" / "track.gpx"))
        cli._prepare_output(str(tmp_path / "days"), split_days=True)
        assert (tmp_path / "a").is_dir()
        assert (tmp_path / "days").is_dir()
