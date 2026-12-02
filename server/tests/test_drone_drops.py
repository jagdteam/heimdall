"""Tests of how the live drone feed counts and logs its drops: every drop is
counted, a full queue included, but each drone and reason is logged at most
once every 10 s, so a laptop with a stuck or wrong clock, whose every state
is dropped, gives one line every 10 s and not 10 a second."""

import logging
import threading
import time

from heimdall_server.checks import NodeKeys, Reason
from heimdall_server.drone_checks import DroneChecker
from heimdall_server.drop_log import LOG_EVERY_S, DropLog
from heimdall_server.live_drone import QUEUE_LIMIT, DroneFeed
from heimdall_server.settings import DroneSettings
from tests.fake_drone import FakeDrone
from tests.test_live_drone import START, TOPIC, Recorder


class Clock:
    """A monotonic clock that moves only when the test moves it."""

    def __init__(self) -> None:
        """Starts at 0 s."""
        self.now = 0.0

    def __call__(self) -> float:
        """The time now, in seconds."""
        return self.now


def dropped_lines(caplog) -> list[str]:
    """Every drop line logged so far."""
    return [record.getMessage() for record in caplog.records if "dropped" in record.getMessage()]


def test_the_first_drop_is_logged_then_at_most_one_line_every_10_s(caplog):
    """Ten drops in a second give one line; the next after 10 s gives a second
    line with the count of all of them, so nothing goes unseen."""
    clock = Clock()
    drops = DropLog(clock)
    with caplog.at_level(logging.WARNING):
        for _ in range(10):
            drops.drop("tello-01", Reason.REPLAY, "ts 5 is not newer than the last accepted 5")
            clock.now += 0.1
        clock.now = LOG_EVERY_S
        drops.drop("tello-01", Reason.REPLAY, "ts 5 is not newer than the last accepted 5")
    lines = dropped_lines(caplog)
    assert len(lines) == 2
    assert "1 replay from it so far" in lines[0]
    assert "11 replay from it so far" in lines[1]
    assert drops.count("tello-01", Reason.REPLAY) == 11


def test_each_drone_and_reason_is_logged_on_its_own(caplog):
    """A new reason is logged at once, even while another is held back."""
    drops = DropLog(Clock())
    with caplog.at_level(logging.WARNING):
        drops.drop("tello-01", Reason.REPLAY, "old")
        drops.drop("tello-01", Reason.REPLAY, "old")
        drops.drop("tello-01", Reason.BAD_TIME, "far off")
    assert len(dropped_lines(caplog)) == 2


def test_drops_from_many_threads_are_all_counted():
    """The paho thread and the feed thread both count; none is lost."""
    drops = DropLog(Clock())

    def drop_many() -> None:
        """Counts 1000 drops."""
        for _ in range(1000):
            drops.drop("tello-01", Reason.REPLAY, "old")

    threads = [threading.Thread(target=drop_many) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert drops.count("tello-01", Reason.REPLAY) == 8000


def make_feed(drone: FakeDrone, recorder: Recorder) -> DroneFeed:
    """A feed for the fake laptop's key and no node."""
    return DroneFeed(
        DroneChecker(NodeKeys({"tello-01": drone.public_key})),
        DroneSettings(ceiling_m=3.0, alert_margin_m=0.5),
        lambda at: None,
        recorder,
    )


def test_a_full_queue_drop_is_counted_against_the_topics_drone(caplog):
    """With the feed thread behind by QUEUE_LIMIT states, the next is dropped,
    counted as queue_full for the drone the topic names, and logged."""
    drone = FakeDrone()
    feed = make_feed(drone, Recorder())
    message = drone.sign(drone.state_body(0, 40.0, 0, ts=START)).encode()
    for _ in range(QUEUE_LIMIT):
        feed.receive(TOPIC, message)
    with caplog.at_level(logging.WARNING):
        feed.receive(TOPIC, message)
        feed.receive(TOPIC, message)
    assert feed.drops("tello-01", "queue_full") == 2
    assert "dropped a drone state from tello-01: queue_full" in caplog.text


def test_states_received_on_many_threads_are_each_stored_or_counted():
    """States arriving from several threads while the feed thread runs are each
    either stored or counted as a drop: none goes missing."""
    drone = FakeDrone()
    recorder = Recorder()
    feed = make_feed(drone, recorder)
    stopping = threading.Event()
    worker = threading.Thread(target=feed.run, args=(stopping,), daemon=True)
    worker.start()
    sent_per_thread = 200

    def send(first_ts: int) -> None:
        """Sends sent_per_thread signed states with rising ts."""
        for tick in range(sent_per_thread):
            body = drone.state_body(0, 40.0, 0, ts=first_ts + tick)
            feed.receive(TOPIC, drone.sign(body).encode())

    now = time.time_ns() // 1_000_000
    senders = [threading.Thread(target=send, args=(now + 1000 * n,)) for n in range(4)]
    for sender in senders:
        sender.start()
    for sender in senders:
        sender.join()
    total = 4 * sent_per_thread

    def handled() -> int:
        """States stored plus states counted as dropped so far."""
        reasons = (Reason.REPLAY, Reason.BAD_TIME, "queue_full")
        return len(recorder.states) + sum(feed.drops("tello-01", r) for r in reasons)

    deadline = time.monotonic() + 10
    while handled() < total and time.monotonic() < deadline:
        time.sleep(0.01)
    stopping.set()
    worker.join(timeout=5)
    assert handled() == total
    assert len(recorder.states) > 0
