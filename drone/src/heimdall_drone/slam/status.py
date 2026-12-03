"""The room map's status line, for the person holding or flying the drone:
how to get ORB-SLAM3 started, that it is tracking, or that it has lost the
room. With one camera, ORB-SLAM3 starts its map only after a sideways move in
front of something with detail; a turn in place gives it no depth to start from
(today's hand-held clip, 2026-11-30, sat at 0% for its first 27 s)."""

from heimdall_drone.slam.protocol import OK_STATE, FrameResult

STARTING = (
    "Starting the map: slide sideways slowly, facing something detailed "
    "(shelves, posters). Turning in place will not start it."
)
TRACKING = "Tracking"
LOST = "Lost: slide sideways slowly, or go back to a spot it saw before"
# Not OK for longer than this, after having tracked, counts as lost. Shorter
# gaps are a blurred frame or two and come back by themselves.
LOST_AFTER_S = 1.0
# Frame times are index / fps, so equal gaps can differ in the last bit.
_EPSILON_S = 1e-9


class LockStatus:
    """Turns frame results into the status line. update() returns the new
    line when it changes and None otherwise, so it is shown only on a change.
    first_ok_s is the time of the first OK frame, or None before it."""

    def __init__(self) -> None:
        """Starts before any frame."""
        self.first_ok_s: float | None = None
        self._last_ok_s: float | None = None
        self._status: str | None = None

    def update(self, result: FrameResult) -> str | None:
        """Takes one frame result; returns the status if it just changed."""
        if result.state == OK_STATE:
            if self.first_ok_s is None:
                self.first_ok_s = result.time_s
            self._last_ok_s = result.time_s
            status = TRACKING
        elif self._last_ok_s is None:
            status = STARTING
        elif result.time_s - self._last_ok_s > LOST_AFTER_S + _EPSILON_S:
            status = LOST
        else:
            status = self._status
        if status == self._status:
            return None
        self._status = status
        return status
