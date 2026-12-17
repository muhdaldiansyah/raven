"""Operational errors presented directly to users."""


class RavenError(RuntimeError):
    """Operational error shown directly to the user."""


class StreamCleanupError(RavenError):
    """Unconfirmed transport termination: the current runtime must not be reused."""
