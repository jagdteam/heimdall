"""Tests for the floor demo: what the side panel says, what is logged to
Rerun, keeping only the newest frame, and the live command end to end on made
up video with no viewer, no broker, and no drone."""

import threading

import numpy as np
import pytest
import rerun as rr

from heimdall_drone import floor
from heimdall_drone.calibration import CalibrationError, Undistorter
from heimdall_drone.feed_state import Shown, ShownHeight
from heimdall_drone.floor_view import Display, panel_markdown
from heimdall_drone.frames import H264Frames
from heimdall_drone.people import Person
from tests.samples import datagrams, h264_stream
from tests.test_relay import free_port, send_later
from tests.test_undistort import model


def shown(**changes) -> Shown:
    """A live feed with an ok node and a corrected height, with changes applied."""
    height = ShownHeight(alt_m=0.665, corrected=True, ceiling_margin_m=2.3, ceiling_alert=False)
    fields = {"server_lost": False, "node_state": "ok", "node_age_s": 2.3, "height": height}
    return Shown(**(fields | changes))


def height(**changes) -> ShownHeight:
    """A height with changes applied."""
    fields = {"alt_m": 0.665, "corrected": True, "ceiling_margin_m": 2.3, "ceiling_alert": False}
    return ShownHeight(**(fields | changes))


def frames(count: int) -> list:
    """count decoded frames of made-up video."""
    decoder = H264Frames()
    found = []
    for piece in datagrams(h264_stream(count)):
        found += decoder.feed(piece, 0.0)
    return found + decoder.flush()


def test_the_panel_shows_the_count_the_corrected_height_and_the_node():
    """The calm case: nothing loud, everything labelled."""
    text = panel_markdown(shown(), people=3)
    assert "People: 3" in text
    assert "Height: 0.66 m (corrected)" in text or "Height: 0.67 m (corrected)" in text
    assert "Node: OK (reading 2.3 s old)" in text
    assert "NOT CORRECTED" not in text and "!!!" not in text and "ALERT" not in text


def test_a_height_that_is_not_corrected_says_so():
    """The drone's own height is never shown as the true one."""
    text = panel_markdown(shown(height=height(corrected=False)), people=0)
    assert "NOT CORRECTED" in text and "(corrected)" not in text


@pytest.mark.parametrize(("state", "word"), [("rejecting", "REJECTED"), ("tamper", "TAMPER")])
def test_rejected_and_tamper_come_first_and_loud(state, word):
    """The loud states head the panel, before the people count."""
    text = panel_markdown(shown(node_state=state, height=height(corrected=False)), people=2)
    assert text.startswith(f"# !!! NODE {word} !!!")
    assert f"Node: {word}" in text


@pytest.mark.parametrize(("state", "word"), [("stale", "STALE"), ("unarmed", "UNARMED")])
def test_the_quiet_states_are_named_but_not_loud(state, word):
    """Stale and unarmed show the state, and the height as not corrected."""
    text = panel_markdown(shown(node_state=state, height=height(corrected=False)), people=2)
    assert f"Node: {word}" in text and "!!!" not in text and "NOT CORRECTED" in text


def test_the_ceiling_alert_shows_with_the_room_left():
    """The server's alert, with the margin it was judged on."""
    text = panel_markdown(shown(height=height(ceiling_alert=True, ceiling_margin_m=0.3)), 1)
    assert "# CEILING ALERT: 0.30 m left" in text


def test_server_lost_is_shown_and_hides_the_node_state():
    """Without the server there is no node state to show."""
    text = panel_markdown(shown(server_lost=True, node_state=None, node_age_s=None), people=1)
    assert "SERVER LOST" in text and "Node:" not in text


def test_no_altitude_says_the_drone_is_on_the_ground_or_has_no_state():
    """Nothing is shown as a height, and the panel says why."""
    text = panel_markdown(shown(height=None), people=1)
    assert "Height: none" in text and "m (" not in text


def test_no_people_count_yet_shows_a_dash():
    """Before the first frame there is no count."""
    assert "People: -" in panel_markdown(shown(), people=None)


def test_display_logs_the_video_the_boxes_and_the_panel():
    """A frame, its boxes and the panel go to the recording, with no viewer."""
    stream = rr.RecordingStream("heimdall-floor-test")
    memory = stream.memory_recording()
    people = [Person(1, 0.9, (10.0, 10.0, 50.0, 90.0)), Person(2, 0.8, (60.0, 20.0, 90.0, 100.0))]
    Display(stream).show(1794212350.5, np.zeros((120, 160, 3), np.uint8), people, shown())
    Display(stream).show(1794212350.6, np.zeros((120, 160, 3), np.uint8), [], shown())
    stream.flush()
    assert memory.num_msgs() > 0 and len(memory.drain_as_bytes()) > 1000


class CountingFinder:
    """Stands in for PeopleFinder: two people in every frame, and the sizes of
    the frames it was given."""

    def __init__(self) -> None:
        """Starts with no frames seen."""
        self.sizes: list[tuple[int, int]] = []

    def people(self, frame) -> list[Person]:
        """Two made-up people."""
        self.sizes.append((frame.width, frame.height))
        return [Person(1, 0.9, (0.0, 0.0, 1.0, 1.0)), Person(2, 0.9, (2.0, 2.0, 3.0, 3.0))]


class RecordingDisplay:
    """Stands in for Display: keeps what it was asked to show."""

    def __init__(self) -> None:
        """Starts with nothing shown."""
        self.calls: list[tuple[float, tuple, int, Shown]] = []

    def show(self, time_s, image, people, shown) -> None:
        """Keeps one call's time, image shape, people count, and feed."""
        self.calls.append((time_s, image.shape, len(people), shown))


def test_with_no_feed_the_demo_shows_the_server_as_lost():
    """No broker: the video and the count work, and the feed says lost."""
    display = RecordingDisplay()
    demo = floor.FloorDemo(CountingFinder(), display, feed=None)
    assert demo.process(frames(2)[0]) == 2
    _, shape, count, feed = display.calls[0]
    assert shape[2] == 3 and count == 2 and feed.server_lost and feed.height is None


def test_the_demo_asks_the_feed_what_to_show_for_each_frame():
    """The feed's answer at the moment of the frame goes to the display."""

    class OneFeed:
        """A feed that always shows tamper."""

        def shown(self) -> Shown:
            """The panel's input."""
            return shown(node_state="tamper")

    display = RecordingDisplay()
    floor.FloorDemo(CountingFinder(), display, feed=OneFeed()).process(frames(1)[0])
    assert display.calls[0][3].node_state == "tamper"


def test_a_camera_model_straightens_the_frame_before_the_count():
    """With a model, the finder sees the undistorted frame, the same size."""
    finder = CountingFinder()
    demo = floor.FloorDemo(finder, RecordingDisplay(), None, Undistorter(model()))
    straight = floor.undistorted(frames(1)[0], Undistorter(model()))
    demo.process(frames(1)[0])
    assert finder.sizes == [(straight.width, straight.height)] == [(160, 120)]


def test_a_model_for_another_frame_size_is_refused():
    """The model's size must be the frame's; a wrong one is never applied silently."""
    with pytest.raises(CalibrationError):
        floor.undistorted(frames(1)[0], Undistorter(model(320, 240)))


def test_only_the_newest_frame_is_kept_and_older_ones_are_counted():
    """A slow people count never works through a backlog."""
    latest = floor.LatestFrame()
    video = frames(5)
    for frame in video:
        latest.put(frame)
    assert latest.take() is video[-1]
    assert latest.dropped == 4
    latest.close()
    assert latest.take() is None


def test_a_waiting_taker_wakes_when_a_frame_arrives_and_ends_on_close():
    """take() blocks until there is a frame, and returns None after close."""
    latest = floor.LatestFrame()
    video = frames(1)
    got = []
    taker = threading.Thread(target=lambda: got.extend([latest.take(), latest.take()]))
    taker.start()
    latest.put(video[0])
    latest.close()
    taker.join(timeout=5)
    assert got == [video[0], None]


def test_an_error_that_ended_the_relay_is_raised_to_the_taker():
    """A failed read is never hidden: take() raises it."""
    latest = floor.LatestFrame()
    latest.close(OSError("port went away"))
    with pytest.raises(OSError, match="port went away"):
        latest.take()


@pytest.mark.parametrize("port", ["11111", "8890"])
def test_the_tellos_own_ports_are_refused_before_anything_loads(port):
    """Only Gjallarhorn opens them; the command fails at once, without the model."""
    assert floor.main(["--relay-port", port]) == 1


def test_a_broker_with_no_password_is_refused(monkeypatch, tmp_path):
    """An empty MQTT_FLOOR_VIEW_PASSWORD means the login does not exist yet."""
    monkeypatch.delenv(floor.LOGIN_ENV, raising=False)
    args = floor.parse_args(["--relay-port", "5000", "--broker", "example.invalid"])
    with pytest.raises(ValueError, match=floor.LOGIN_ENV):
        floor.start_feed(args)


def test_with_no_broker_there_is_no_feed():
    """No --broker: no connection is made, and the demo runs on video alone."""
    args = floor.parse_args(["--relay-port", "5000", "--broker", ""])
    assert floor.start_feed(args) == (None, None)


def test_the_live_command_reads_the_relay_counts_and_records(monkeypatch, tmp_path, capsys):
    """Made-up video sent to the relay port the way Gjallarhorn sends it comes
    out as shown frames in a Rerun file, with no broker and no viewer."""
    finder = CountingFinder()
    monkeypatch.setattr(floor, "PeopleFinder", lambda weights: finder)
    port = free_port()
    out = tmp_path / "floor.rrd"
    args = floor.parse_args(
        ["--relay-port", str(port), "--broker", "", "--rrd", str(out), "--idle-s", "0.5"]
    )
    sender = send_later(port, datagrams(h264_stream(20)), delay_s=0.3)
    count = floor.run(args)
    sender.join()
    assert 1 <= count <= 20 and len(finder.sizes) == count
    assert out.stat().st_size > 1000
