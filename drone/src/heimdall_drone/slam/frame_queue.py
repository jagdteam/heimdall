"""A small queue between the video and the runner's stdin."""

import threading
from collections import deque
from typing import Any


class FrameQueue:
    """Holds at most size frames between the thread reading video and the one
    writing to the runner. When full, drop_oldest throws away the oldest frame
    to make room (live video must never fall behind the drone) and counts it;
    otherwise put waits for room (a file is fed every frame)."""

    def __init__(self, size: int, drop_oldest: bool) -> None:
        """Starts empty and open."""
        self._items: deque[Any] = deque()
        self._size = size
        self._drop_oldest = drop_oldest
        self._changed = threading.Condition()
        self._closed = False
        self.dropped = 0

    def put(self, item: Any) -> None:
        """Adds an item, dropping the oldest or waiting if the queue is full.
        An item put after close is ignored."""
        with self._changed:
            while len(self._items) >= self._size and not self._closed:
                if self._drop_oldest:
                    self._items.popleft()
                    self.dropped += 1
                else:
                    self._changed.wait()
            if not self._closed:
                self._items.append(item)
                self._changed.notify_all()

    def get(self) -> Any:
        """Takes the oldest item, waiting for one. Returns None once the queue
        is closed and empty."""
        with self._changed:
            while not self._items and not self._closed:
                self._changed.wait()
            if not self._items:
                return None
            item = self._items.popleft()
            self._changed.notify_all()
            return item

    def close(self) -> None:
        """Ends the queue: what is left can still be taken, then get gives None."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    def abandon(self) -> None:
        """Closes the queue and throws away what is left, for a runner that is gone."""
        with self._changed:
            self._items.clear()
        self.close()
