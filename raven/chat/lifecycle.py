"""Single-operation admission primitive for Context Management V2.

The runtime owner must acquire before starting work and retain the lease
through worker termination and server-idle confirmation (or process reap).
This module deliberately does not implement threads, a queue, or inference.
"""
from dataclasses import dataclass, field
import threading
from typing import Callable, Literal, TypeVar

from raven.errors import RavenError

OperationKind = Literal["user", "remote", "compaction", "preparation", "switch", "reset", "close"]
T = TypeVar("T")


@dataclass(frozen=True, eq=False)
class OperationLease:
    operation_id: int
    kind: OperationKind
    runtime_generation: int
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)


class OperationGate:
    """Serialize ownership and publication; never release on cleanup failure.

    Cancellation must be requested via cancel(), not by setting the lease's
    event directly. Workers receive the event only for observation.
    The authoritative session owner supplies publication and cleanup callbacks.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._active: OperationLease | None = None
        self._sequence = 0
        self._draining = False
        self._cleanup_in_progress = False
        self._closed = False

    @property
    def active(self) -> OperationLease | None:
        with self._lock:
            return self._active

    def acquire(self, kind: OperationKind, runtime_generation: int) -> OperationLease:
        with self._lock:
            if self._closed:
                raise RavenError("Inference admission is closed")
            if self._active is not None:
                raise RavenError("An inference operation is already owned")
            self._sequence += 1
            lease = OperationLease(self._sequence, kind, runtime_generation)
            self._draining = False
            self._cleanup_in_progress = False
            self._active = lease
            return lease

    def cancel(self, lease: OperationLease) -> bool:
        with self._lock:
            if self._active is not lease:
                return False
            lease.cancel_event.set()
            return True

    def publish(self, lease: OperationLease, action: Callable[[], T]) -> T:
        """Linearize a short authoritative publication against cancellation.

        The caller must already have validated source/session identity and
        completed the generating worker. The callback must not reenter the
        gate and must itself implement atomic session publication.
        """
        with self._lock:
            if (self._active is not lease or self._draining or self._closed
                    or lease.cancel_event.is_set()):
                raise RavenError("Operation is no longer eligible for publication")
            return action()

    def finish(self, lease: OperationLease, cleanup: Callable[[], None]) -> None:
        """Drain outside the lock, but keep admission blocked until proven safe.

        cleanup must raise on uncertain termination/idleness. It may be
        retried by the owner after a failure or runtime shutdown. No automatic
        retry, worker join, or process restart occurs in this primitive.
        """
        owns_cleanup = False
        try:
            with self._lock:
                if self._active is not lease:
                    raise RavenError("Operation is not the current owner")
                if self._cleanup_in_progress:
                    raise RavenError("Operation cleanup is already in progress")
                owns_cleanup = True
                self._draining = True
                self._cleanup_in_progress = True
            cleanup()
            with self._lock:
                # Release is the final ownership transition. If interrupted
                # before it, the lease remains draining and can be retried.
                self._active = None
        finally:
            if owns_cleanup:
                with self._lock:
                    if self._active is lease:
                        self._cleanup_in_progress = False

    def close_admission(self) -> OperationLease | None:
        """Permanently prohibit admission and invalidate active publication."""
        with self._lock:
            self._closed = True
            if self._active is not None:
                self._active.cancel_event.set()
            return self._active


def call_on_owner(post: Callable[[Callable], None], action: Callable[[], T],
                  cancel_event: threading.Event) -> T:
    """Dispatch a short mutation to the UI owner without blocking shutdown.

    post must raise if the owner loop cannot accept the callback. All actions
    still use the operation gate to linearize mutation versus cancellation.
    """
    completed = threading.Event()
    result = []
    errors = []

    def invoke():
        try:
            if cancel_event.is_set():
                raise KeyboardInterrupt
            result.append(action())
        except BaseException as error:
            errors.append(error)
        finally:
            completed.set()

    if cancel_event.is_set():
        raise KeyboardInterrupt
    post(invoke)
    while not completed.wait(0.05):
        if cancel_event.is_set():
            raise KeyboardInterrupt
    if errors:
        raise errors[0]
    if cancel_event.is_set():
        raise KeyboardInterrupt
    return result[0]
