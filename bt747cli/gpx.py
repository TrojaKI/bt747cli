"""GPX 1.0 export in the layout written by the original BT747 application.

GPX 1.0 is used on purpose: unlike 1.1 it has <course> and <speed> elements.
Field order and number formats follow GPSGPXFile.java.
"""

from __future__ import annotations

import struct
from xml.sax.saxutils import escape

from .geoid import geoid_separation
from .parser import GPSRecord

_NAMESPACE = "http://www.topografix.com/GPX/1/0"
_EOL = "\r\n"

# VALID field → GPX fix type; other values (e.g. estimated) have no GPX equivalent.
_FIX_TYPES = {0x0002: "3d", 0x0004: "dgps", 0x0008: "pps"}

# RCR (reason for recording) bits: time, speed, distance, button.
_RCR_LETTERS = {0x01: "T", 0x02: "S", 0x04: "D", 0x08: "B"}
_RCR_APPLICATION_MASK = 0xFFF0
_RCR_VOICE = 0x0300


def records_to_gpx(records: list[GPSRecord], track_name: str | None = None) -> str:
    """Convert GPS records to a GPX 1.0 string with a single track.

    Args:
        records:    Records to export; those without a position are skipped.
        track_name: Track name. Defaults to BT747's "#<number># <start time>".
    """
    points = [rec for rec in records if rec.lat is not None and rec.lon is not None]
    parts = [_header(points)]
    if points:
        name = _default_track_name(points[0]) if track_name is None else track_name
        parts.append(f"<trk><name>{escape(name)}</name><trkseg>{_EOL}")
        parts.extend(_track_point(rec) for rec in points)
        parts.append(f"</trkseg></trk>{_EOL}")
    parts.append(f"</gpx>{_EOL}")
    return "".join(parts)


def _header(points: list[GPSRecord]) -> str:
    name = "GPS"
    if points and points[0].utc is not None:
        name = f"GPS-{points[0].utc:%Y%m%d}"
    return _EOL.join([
        '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>',
        f'<gpx xmlns="{_NAMESPACE}"',
        '    creator="bt747cli" version="1.0"',
        '    xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"  '
        f'xsi:schemaLocation="{_NAMESPACE} {_NAMESPACE}/gpx.xsd">',
        f"<name>{name}</name>",
    ])


def _default_track_name(first: GPSRecord) -> str:
    parts = []
    if first.number is not None:
        parts.append(f"#{first.number:05d}#")
    if first.utc is not None:
        parts.append(_format_time(first))
    return " ".join(parts)


def _track_point(rec: GPSRecord) -> str:
    separation = geoid_separation(rec.lat, rec.lon)
    time = None if rec.utc is None else _format_time(rec)
    speed = None if rec.speed is None else _float32(rec.speed / _float32(3.6))  # km/h → m/s
    height = None if rec.height is None else _float32(rec.height - separation)  # → MSL

    # BT747 truncates the separation to 0.1 m and puts <name> on the same line.
    geoid_line = f"<geoidheight>{int(separation * 10) / 10:.1f}</geoidheight>"
    if time is not None:
        geoid_line += f"<name>trkpt-{time}</name>"

    lines = [
        _element("ele", _decimal(height, 1)),
        _element("time", time),
        _element("course", _decimal(rec.heading, 5)),
        _element("speed", _decimal(speed, 4)),
        geoid_line,
        _element("type", None if rec.rcr is None else _format_rcr(rec.rcr)),
        _element("fix", _FIX_TYPES.get(rec.valid)),
        _element("sat", None if rec.nsat_used is None else str(rec.nsat_used)),
        _element("hdop", _decimal(rec.hdop, 2)),
        _element("vdop", _decimal(rec.vdop, 2)),
        _element("pdop", _decimal(rec.pdop, 2)),
    ]
    body = "".join(f"\t    {line}{_EOL}" for line in lines if line)
    position = f'lat="{_decimal(rec.lat, 6)}" lon="{_decimal(rec.lon, 6)}"'
    return f"\t<trkpt {position} >{_EOL}{body}\t</trkpt>{_EOL}"


def _element(tag: str, value: str | None) -> str:
    return "" if value is None else f"<{tag}>{value}</{tag}>"


def _decimal(value: float | None, digits: int) -> str | None:
    return None if value is None else f"{value:.{digits}f}"


def _float32(value: float) -> float:
    """Round to single precision, which BT747 uses for heights and speeds."""
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _format_time(rec: GPSRecord) -> str:
    precision = "seconds" if rec.millisecond is None else "milliseconds"
    return rec.utc.replace(tzinfo=None).isoformat(timespec=precision) + "Z"


def _format_rcr(rcr: int) -> str:
    if rcr == _RCR_VOICE:
        return "Voice"
    if rcr & _RCR_APPLICATION_MASK:
        return f"X{rcr:04X}"
    return "".join(letter for bit, letter in _RCR_LETTERS.items() if rcr & bit)
