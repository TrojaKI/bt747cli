"""Geoid separation lookup (WGS84 ellipsoid height minus mean sea level).

Same 10-degree table and bilinear interpolation as BT747 (gps/convert/Geoid.java),
so exported heights match the original application. The data originates from the
GPSD project (geoid separation code by Oleg Gusev, from data by Peter Dana).
"""

# The interpolation and table are derived from GPSD code under this license:
#
# BSD LICENSE
#
# The GPSD code is Copyright (c) 1997, 1998, 1999, 2000, 2001, 2002 by
# Remco Treffkorn. Portions of it are also Copyright (c) 2005 by Eric S.
# Raymond. All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions
# are met:
#
# Redistributions of source code must retain the above copyright
# notice, this list of conditions and the following disclaimer.
#
# Redistributions in binary form must reproduce the above copyright
# notice, this list of conditions and the following disclaimer in the
# documentation and/or other materials provided with the distribution.
#
# Neither name of the GPSD project nor the names of its contributors
# may be used to endorse or promote products derived from this software
# without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
# ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
# LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
# A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE REGENTS OR
# CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
# EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
# PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
# PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
# LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
# NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

from __future__ import annotations

import math

_STEP = 10.0
_ROWS = 19      # latitude -90..90
_COLUMNS = 37   # longitude -180..180

# One signed byte (metres) per grid point, one line per latitude row.
_SEPARATION = memoryview(bytes.fromhex(
    "e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2"
    "cbcac9ccd0d6dadae3e6e6e8e9ebedf0f4f8fcff01040406050402faf1e8dfd8d0cecbcccb"
    "c3c4c3c9cfd4dae1e7f0fa0104050402060c10101115141a1a16100afff0e3dcd2c9cac5c3"
    "d3d5dbe0e2e6e9eaf0f6fe0a1414151816111013191e2323211e1b0afef2e9e2dfe3ddd5d3"
    "f1eeeef0eff1f6f6f8fe060e0d03030a141b191a22272d2d26271c0dfff1eaeaeef1f2f6f1"
    "150601f9f4f4f4f6f9ff08170ffefa061518121a1f2127291e180dfeece0dfe5f2fe051415"
    "2e1605fef8f3f6f9fc0109201004f8040c0f161b221d0e0f0f07f7e7dbd9e9f20f21222d2e"
    "331b0a00f7f5fbfefdff092314fbfafb000d11171508f7f6f5ecd8d1d3e705172d3a393f33"
    "24160b06fff8f6f8f5f7012004eef3f7040e0c0dfef2e7e0dac4b5c1e6002334444c403424"
    "1610110d01f4e9ecf2fd0e0af1e5ee030c14120cf3f7e4cfc2a79ac1f7213a494a3f322016"
    "0d0c0b02f5e4dae3f60301f5d7d6f0031121161702fdf9dcc5a6a1c1e80c353c3a2e241a0d"
    "050a07f9e9d9d1def7f6ecd3d0e0f711191f1f1a0f0601e3d4c3bdc5dcf515273127160a05"
    "f9fbf8f1e4d8d6e3eae6e0cdd8ef111f222c241c1d110cecf1d8dfdedee4071d2b1404faf9"
    "f4f6f3ece1deebf0e6dedfdde602213b34333430232821f7e4d9d0c5cee403172512fff5f4"
    "f8080801f5edf0eeeaddd8e6f4182d3f3e3b2f302a1c0cf6eddfd5d6d5e3fe1117160602f8"
    "0209110a0d01f2e2d9d2d6eb061d31413c392f2915120e07fdeae3e0e0e6f1fe0d11130602"
    "020201fffdf9f2e8e5e7ed0318252f3c3d3a332b1d140c05fef6f2f4f6f2f4fafe03060402"
    "0301fefdfdfdff030105090b131b1f22212221221c17110d09040401fefe00020302010103"
    "0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d"
)).cast("b")


def geoid_separation(lat: float, lon: float) -> float:
    """Return the bilinearly interpolated geoid separation in metres."""
    row_position = (lat + 90.0) / _STEP
    column_position = (lon + 180.0) / _STEP
    # The last cell also covers its upper edge (north pole, longitude 180).
    row = min(math.floor(row_position), _ROWS - 2)
    column = min(math.floor(column_position), _COLUMNS - 2)
    y = row_position - row
    x = column_position - column

    south_west = row * _COLUMNS + column
    north_west = south_west + _COLUMNS
    south = _SEPARATION[south_west] * (1 - x) + _SEPARATION[south_west + 1] * x
    north = _SEPARATION[north_west] * (1 - x) + _SEPARATION[north_west + 1] * x
    return south * (1 - y) + north * y
