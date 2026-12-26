"""Tests for gpx.py: GPX 1.0 export in BT747 layout."""

import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import pytest

from bt747cli.gpx import records_to_gpx
from bt747cli.parser import GPSRecord

NS = {"g": "http://www.topografix.com/GPX/1/0"}


def _record(**values) -> GPSRecord:
    defaults = {
        "utc": datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        "lat": 50.0,
        "lon": 10.0,
    }
    return GPSRecord(**(defaults | values))


def _point(record: GPSRecord) -> ET.Element:
    point = ET.fromstring(records_to_gpx([record])).find(".//g:trkpt", NS)
    assert point is not None
    return point


def test_output_matches_bt747_layout():
    # Geoid separation at 50N 10E is a grid point of the table: 48 m.
    record = _record(
        height=150.0, speed=3.6, heading=44.828125, valid=0x0004, rcr=1,
        millisecond=0, number=42,
    )
    assert records_to_gpx([record]).split("\r\n") == [
        '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>',
        '<gpx xmlns="http://www.topografix.com/GPX/1/0"',
        '    creator="bt747cli" version="1.0"',
        '    xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"  '
        'xsi:schemaLocation="http://www.topografix.com/GPX/1/0 '
        'http://www.topografix.com/GPX/1/0/gpx.xsd">',
        "<name>GPS-20260102</name><trk>"
        "<name>#00042# 2026-01-02T03:04:05.000Z</name><trkseg>",
        '\t<trkpt lat="50.000000" lon="10.000000" >',
        "\t    <ele>102.0</ele>",
        "\t    <time>2026-01-02T03:04:05.000Z</time>",
        "\t    <course>44.82812</course>",
        "\t    <speed>1.0000</speed>",
        "\t    <geoidheight>48.0</geoidheight>"
        "<name>trkpt-2026-01-02T03:04:05.000Z</name>",
        "\t    <type>T</type>",
        "\t    <fix>dgps</fix>",
        "\t</trkpt>",
        "</trkseg></trk>",
        "</gpx>",
        "",
    ]


@pytest.mark.parametrize(("valid", "expected"), [(0x0002, "3d"), (0x0004, "dgps"), (0x0040, None)])
def test_fix_type(valid, expected):
    assert _point(_record(valid=valid)).findtext("g:fix", namespaces=NS) == expected


@pytest.mark.parametrize(("rcr", "expected"), [(0x01, "T"), (0x0A, "SB"), (0x0010, "X0010")])
def test_recording_reason(rcr, expected):
    assert _point(_record(rcr=rcr)).findtext("g:type", namespaces=NS) == expected


def test_missing_fields_are_omitted():
    tags = [child.tag.split("}")[1] for child in _point(_record())]
    assert tags == ["time", "geoidheight", "name"]


def test_satellites_and_dilution_follow_fix():
    point = _point(_record(valid=2, nsat_used=4, hdop=1.5, vdop=2.0, pdop=2.5))
    tags = [child.tag.split("}")[1] for child in point]
    assert tags[-5:] == ["fix", "sat", "hdop", "vdop", "pdop"]
    assert point.findtext("g:sat", namespaces=NS) == "4"


def test_track_name_is_escaped():
    root = ET.fromstring(records_to_gpx([_record()], track_name="A & <B>"))
    assert root.findtext("g:trk/g:name", namespaces=NS) == "A & <B>"


def test_empty_and_positionless_records_give_valid_gpx():
    for records in ([], [GPSRecord()]):
        assert ET.fromstring(records_to_gpx(records)).find(".//g:trkpt", NS) is None
