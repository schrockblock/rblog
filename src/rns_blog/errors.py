"""Typed errors. Each carries a human-readable message."""


class BlogError(Exception):
    """Base class for every error rns-blog raises on purpose."""


class NotAuthorised(BlogError):
    """The caller is not allowed to do this."""


class NotFound(BlogError):
    """The post or page does not exist."""


class StaleRevision(BlogError):
    """The post changed since the caller last saw it."""


class Invalid(BlogError):
    """The input is not acceptable."""


class FileConflict(BlogError):
    """A file the daemon did not write is in the way."""


class PublishFailed(BlogError):
    """The page files could not be written."""


class ConfigError(BlogError):
    """The configuration is wrong."""


class DatabaseError(BlogError):
    """The database cannot be used by this version of rns-blog."""
