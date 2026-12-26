"""Exception hierarchy for bt747cli."""


class Bt747Error(Exception):
    """Base class for all errors reported to the user."""


class DownloadError(Bt747Error):
    """The flash log could not be downloaded completely."""


class UnsupportedLogError(Bt747Error):
    """The binary log uses a record layout the parser does not support."""
