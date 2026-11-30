"""Why the server stops: the errors its broker connection raises (subscriber.py)
and the one the reading pipeline raises when the server stops mid-reading; and
the one InfluxDB's store raises (store.py, readback.py)."""


class LoginRefusedError(RuntimeError):
    """The broker refused the server's login or its subscription."""


class BrokerUnreachableError(RuntimeError):
    """The broker could not be reached when the server started."""


class AnotherServerError(RuntimeError):
    """Another server logged in with the same client id and took the session over."""


class ReadingHandlerError(RuntimeError):
    """Handing a reading on failed, such as printing it to a closed pipe."""


class NotStored(Exception):  # noqa: N818 - it names what happened, as StopIteration does
    """Raised by on_reading when the server stops before the reading could be
    stored. The reading is left unconfirmed, so the broker sends it again
    after the restart. Raised while the server is not stopping, it stops the
    server as a ReadingHandlerError."""


class StoreError(RuntimeError):
    """InfluxDB could not be reached, or refused a write or a query. The message
    says what was being written or read and where InfluxDB was, and never holds the token."""
