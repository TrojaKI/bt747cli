"""Tests for geoid.py, using the reference values of BT747's own GeoidTest.java."""

import pytest

from bt747cli.geoid import geoid_separation


@pytest.mark.parametrize(("lat", "lon", "expected"), [
    (50.0, 50.0, -10.0),
    (-90.0, -180.0, -30.0),
    (90.0, -180.0, 13.0),
    (-90.0, 180.0, -30.0),
    (90.0, 180.0, 13.0),
    (-56.0, -10.0, 21.0),
])
def test_geoid_separation_matches_bt747(lat, lon, expected):
    assert geoid_separation(lat, lon) == pytest.approx(expected)
