"""MTK PMTK protocol: commands and PMTK182,8 data parsing.

The download flow uses the PMTK182 command set (confirmed against BT747 source,
MTKLogDownloadHandler.java + BT747Constants.java):

  1. $PMTK000          → wakeup ping; wait for $PMTK001,0,3
  2. $PMTK182,2,7      → query next-write-address (= bytes used in flash)
     Reply: $PMTK182,3,7,<hex_addr>
  3. $PMTK182,2,6      → query recording method when the log is full
     Reply: $PMTK182,3,6,<1=overlap|2=stop>; overlap → download full flash
  4. $PMTK182,7,<start_hex8>,<len_hex8>  → request log chunk
     Reply: $PMTK182,8,<start_hex8>,<hexdata>
             then: $PMTK001,182,7,3  (success ACK)
  5. Repeat step 4 in 0x800-byte chunks (BT747 default) until fully downloaded.
     Never cross a 0x10000 boundary within one request (firmware limitation).

BT747Constants:
  PMTK_CMD_LOG     = 182
  PMTK_LOG_Q       = 2   (query parameter)
  PMTK_LOG_DT      = 3   (reply to query)
  PMTK_LOG_Q_LOG   = 7   (request log data chunk)
  PMTK_LOG_DT_LOG  = 8   (reply with log data)

PMTK001 ACK result codes: 0=invalid, 1=unsupported, 2=failed, 3=success
"""

from __future__ import annotations

import binascii
import logging
import time
from collections.abc import Callable

from .connection import SerialConnection
from .errors import DownloadError

log = logging.getLogger(__name__)

# Download chunk size – matches BT747 default logRequestStep.
CHUNK_SIZE = 0x800

# Attempts per chunk before the download is given up.
CHUNK_ATTEMPTS = 3
# Timeout for single query/response round-trips.
QUERY_TIMEOUT = 5.0
# Timeout for one chunk reply (about 4 KiB of hex text).
CHUNK_TIMEOUT = 5.0

# Recording method when the log is full (reply to $PMTK182,2,6).
# Verified against BT747 MtkModel.java:492.
REC_METHOD_OVERLAP = 1  # ring buffer: oldest data is overwritten
REC_METHOD_STOP = 2     # logging stops when flash is full


def _verify_sentence(sentence: str) -> bool:
    """Return True when the NMEA/PMTK checksum in *sentence* is valid."""
    if not sentence.startswith("$"):
        return False
    if "*" not in sentence:
        return False
    payload, cs_str = sentence[1:].rsplit("*", 1)
    cs_str = cs_str[:2]
    checksum = 0
    for ch in payload:
        checksum ^= ord(ch)
    return cs_str.upper() == f"{checksum:02X}"


def _wakeup(conn: SerialConnection) -> bool:
    """Send $PMTK000 (test command) and wait for the ACK.

    Returns True when the device responds, False on timeout.
    """
    log.debug("Sending wakeup ping ($PMTK000) …")
    conn.send_command("PMTK000")
    deadline = time.monotonic() + QUERY_TIMEOUT
    while time.monotonic() < deadline:
        line = conn.read_line()
        if not line:
            continue
        log.debug("  wakeup rx: %s", line)
        if "PMTK001,0" in line:
            log.debug("Device is awake.")
            return True
    log.warning("No wakeup ACK received – continuing anyway.")
    return False


def _query(conn: SerialConnection, param: int) -> str | None:
    """Send $PMTK182,2,<param> and return the value field of the reply.

    The reply has the form $PMTK182,3,<param>,<value>*CS.
    Returns the raw value string, or None on timeout/malformed reply.
    """
    log.debug("Querying $PMTK182,2,%d …", param)
    conn.send_command(f"PMTK182,2,{param}")
    prefix = f"$PMTK182,3,{param},"
    deadline = time.monotonic() + QUERY_TIMEOUT
    while time.monotonic() < deadline:
        line = conn.read_line()
        if not line:
            continue
        log.debug("rx: %s", line)
        if not line.startswith(prefix):
            continue
        body = line[1:].rsplit("*", 1)[0]
        parts = body.split(",")
        if len(parts) < 4:
            log.error("Malformed $PMTK182,3,%d reply: %s", param, line)
            return None
        return parts[3]
    log.error("No response to $PMTK182,2,%d query.", param)
    return None


def _query_log_size(conn: SerialConnection) -> int | None:
    """Query the next-write-address via $PMTK182,2,7.

    Returns the byte offset of the current write pointer, or None on failure.
    """
    value = _query(conn, 7)
    if value is None:
        return None
    try:
        size = int(value, 16)
    except ValueError:
        log.error("Could not parse log write pointer from '%s'.", value)
        return None
    log.info("Log write pointer: 0x%X (%d bytes).", size, size)
    return size


def _flash_size_from_id(flash_id: int) -> int:
    """Decode a flash chip ID (from $PMTK182,2,9) to flash size in bytes.

    Uses the same manufacturer table as BT747Constants.java.
    Supported manufacturers: Macronix (0xC2), EON (0x1C), STMicroelectronics (0x20).
    Default when unknown: 8 MiB.
    """
    KNOWN_MANUFACTURERS = (0xC2, 0x1C, 0x20)  # MX, EON, STM
    manufacturer = (flash_id >> 24) & 0xFF
    dev_type = (flash_id >> 16) & 0xFF
    if manufacturer in KNOWN_MANUFACTURERS and dev_type in (0x20, 0x24, 0x31, 0x30):
        size = 1 << ((flash_id >> 8) & 0xFF)
    else:
        size = 8 * 1024 * 1024  # default: 8 MiB
    log.info("Flash chip ID 0x%08X → %d MiB.", flash_id, size // (1024 * 1024))
    return size


def _query_flash_size(conn: SerialConnection) -> int:
    """Query the flash chip ID via $PMTK182,2,9 and return flash size in bytes.

    Returns the decoded flash size, or a default of 8 MiB on failure.
    """
    value = _query(conn, 9)
    if value is None:
        log.warning("No response to $PMTK182,2,9 – using 8 MiB default.")
        return 8 * 1024 * 1024
    try:
        flash_id = int(value, 16)
    except ValueError:
        log.error("Could not parse flash ID from '%s' – using 8 MiB default.", value)
        return 8 * 1024 * 1024
    return _flash_size_from_id(flash_id)


def _query_rec_method(conn: SerialConnection) -> int | None:
    """Query the log-full recording method via $PMTK182,2,6.

    Returns REC_METHOD_OVERLAP, REC_METHOD_STOP, or None when unknown.
    """
    value = _query(conn, 6)
    if value is None:
        return None
    try:
        method = int(value)
    except ValueError:
        log.error("Could not parse recording method from '%s'.", value)
        return None
    names = {REC_METHOD_OVERLAP: "OVERLAP", REC_METHOD_STOP: "STOP"}
    log.info("Recording method: %d (%s).", method, names.get(method, "unknown"))
    return method


def _compute_end_addr(write_ptr: int, flash_size: int, rec_method: int | None) -> int:
    """Determine how many bytes of flash to download.

    Mirrors BT747 Controller.startDefaultDownload(): in STOP mode the log
    never wraps, so downloading up to the write pointer (rounded up to a full
    0x10000 sector) is sufficient.  In OVERLAP mode — or when the recording
    method is unknown — the ring buffer may have wrapped and the full flash
    must be downloaded so the oldest data is not lost.
    """
    if rec_method == REC_METHOD_STOP and write_ptr < flash_size:
        return min((write_ptr + 0xFFFF) & ~0xFFFF, flash_size)
    return flash_size


def _request_chunk(conn: SerialConnection, addr: int, size: int, timeout: float) -> bytes | None:
    """Send one $PMTK182,7 request and return the data from the $PMTK182,8 reply.

    Args:
        conn:    Open serial connection.
        addr:    Start address (byte offset in flash).
        size:    Number of bytes to request.
        timeout: Max seconds to wait for the reply.

    Returns:
        Raw bytes from the device, or None on timeout/error.
    """
    log.debug("Requesting chunk addr=0x%08X size=0x%X …", addr, size)
    conn.send_command(f"PMTK182,7,{addr:08X},{size:08X}")

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = conn.read_line()
        if not line:
            continue
        log.debug("rx: %s", line[:100])

        # Check for ACK of the download sub-command (sub_cmd=7).
        # Format: $PMTK001,182,<sub_cmd>,<result>
        # Ignore ACKs for other sub-commands (e.g. $PMTK001,182,2,3 is the
        # delayed ACK for the previous $PMTK182,2,7 size query – not an error).
        if line.startswith("$PMTK001,182"):
            parts = line[1:].rsplit("*", 1)[0].split(",")
            if len(parts) >= 4 and parts[2] == "7":
                result_code = parts[3]
                if result_code in ("0", "1", "2"):
                    log.error("Device rejected $PMTK182,7 (result=%s): %s", result_code, line)
                    return None
                log.debug("PMTK182,7 ACK (success)")
            else:
                log.debug("Ignoring unrelated ACK: %s", line)
            continue

        if not line.startswith("$PMTK182,8"):
            continue  # ignore NMEA / other lines

        if not _verify_sentence(line):
            log.warning("Checksum mismatch on $PMTK182,8, skipping: %s", line[:80])
            continue

        # Format: $PMTK182,8,<addr_hex>,<hexdata>*XX
        body = line[1:].rsplit("*", 1)[0]
        parts = body.split(",", 3)  # max 4 parts; hex data may contain no commas
        if len(parts) < 4:
            log.warning("Unexpected $PMTK182,8 format: %s", line[:80])
            continue

        try:
            reply_addr = int(parts[2], 16)
        except ValueError:
            log.warning("Cannot parse address in $PMTK182,8: %s", parts[2])
            continue

        if reply_addr != addr:
            log.warning("Got data for addr 0x%X, expected 0x%X – ignoring.", reply_addr, addr)
            continue

        try:
            data = binascii.unhexlify(parts[3])
        except (binascii.Error, ValueError) as exc:
            log.error("Hex decode error in $PMTK182,8: %s", exc)
            return None

        log.debug("Received %d bytes at addr 0x%08X.", len(data), addr)
        return data

    log.warning("Timeout waiting for $PMTK182,8 at addr 0x%08X.", addr)
    return None


def _download_chunk(conn: SerialConnection, addr: int, size: int) -> bytes:
    """Request one chunk, retrying after timeouts, rejects and corrupted replies.

    Raises:
        DownloadError: No usable reply within CHUNK_ATTEMPTS attempts.
    """
    for attempt in range(1, CHUNK_ATTEMPTS + 1):
        data = _request_chunk(conn, addr, size, timeout=CHUNK_TIMEOUT)
        if data and len(data) <= size:
            return data
        log.warning(
            "No usable data at addr 0x%08X (attempt %d/%d).", addr, attempt, CHUNK_ATTEMPTS
        )
    raise DownloadError(
        f"Download incomplete: no usable data at address 0x{addr:08X} "
        f"after {CHUNK_ATTEMPTS} attempts."
    )


def download_log(
    conn: SerialConnection,
    progress_callback: Callable[[int], None] | None = None,
    timeout: float | None = None,
) -> bytes:
    """Download the full flash log from the device using PMTK182.

    Downloads in CHUNK_SIZE blocks; never crosses 0x10000-byte sector boundaries
    (firmware limitation documented in BT747 MTKLogDownloadHandler.java).

    Args:
        conn: Open SerialConnection.
        progress_callback: Optional callable(bytes_received: int).
        timeout: Optional overall limit in seconds. Unlimited by default: a stalled
            device is already detected by the bounded retries per chunk.

    Returns:
        Complete raw binary log data.

    Raises:
        DownloadError: The log could not be downloaded completely.
    """
    _wakeup(conn)

    # Query the flash chip size first (full flash must be downloaded when the
    # circular buffer has wrapped around).
    flash_size = _query_flash_size(conn)

    write_ptr = _query_log_size(conn)
    if write_ptr is None:
        raise DownloadError("Could not determine the log write pointer.")

    rec_method = _query_rec_method(conn)
    end_addr = _compute_end_addr(write_ptr, flash_size, rec_method)
    log.info(
        "Write pointer: 0x%X, flash: 0x%X, rec method: %s → downloading 0x%X bytes.",
        write_ptr, flash_size, rec_method, end_addr,
    )

    buf = bytearray()
    deadline = None if timeout is None else time.monotonic() + timeout

    while len(buf) < end_addr:
        addr = len(buf)
        if deadline is not None and time.monotonic() >= deadline:
            raise DownloadError(
                f"Download incomplete: timeout ({timeout:.0f} s) exceeded at "
                f"{addr:,} of {end_addr:,} bytes."
            )
        # Never cross a 0x10000-byte boundary within one request
        until_boundary = 0x10000 - addr % 0x10000
        size = min(CHUNK_SIZE, end_addr - addr, until_boundary)

        # A short reply is fine: the next request continues right after it.
        buf.extend(_download_chunk(conn, addr, size))
        if progress_callback:
            progress_callback(len(buf))

    log.info("Downloaded %d bytes total.", len(buf))
    return bytes(buf)
