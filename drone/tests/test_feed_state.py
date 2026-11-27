"""Tests for what the laptop shows of the server's feed: the node's state, the
height and whether it counts as corrected, the ceiling alert, and "server
lost". The laptop never works these out itself (decision 0008): it shows what
the server's signed messages say, and falls back to "not corrected" when it
cannot trust them."""

import pytest

from heimdall_drone.feed import Altitude, NodeState
from heimdall_drone.feed_state import ALTITUDE_WINDOW_S, SERVER_LOST_S, Feed, FeedState
from tests.signing import (
    DRONE_TOPIC,
    NODE_TOPIC,
    NOW_MS,
    altitude,
    node_state,
    sign,
    throwaway_key,
)


def node(state: str = "ok") -> NodeState:
    """A node state message for node-01."""
    return NodeState("node-01", NOW_MS, state, 1.0)


def height(**changes) -> Altitude:
    """A drone altitude message for tello-01, corrected by default."""
    fields = {
        "drone": "tello-01",
        "ts": NOW_MS,
        "alt_m": 0.665,
        "corrected": True,
        "ceiling_margin_m": 2.335,
        "ceiling_alert": False,
    }
    return Altitude(**(fields | changes))


def test_nothing_has_arrived_so_the_server_counts_as_lost():
    """With no broker, or before the first state, the feed shows as lost."""
    shown = FeedState().shown(0.0)
    assert shown.server_lost and shown.node_state is None and shown.height is None


def test_the_node_state_is_shown_while_it_is_fresh():
    """A valid node state shows, with its age, until the next one replaces it."""
    state = FeedState()
    state.accept(node("tamper"), 100.0)
    shown = state.shown(104.9)
    assert not shown.server_lost and shown.node_state == "tamper" and shown.node_age_s == 1.0
    state.accept(node("ok"), 105.0)
    assert state.shown(105.0).node_state == "ok"


def test_the_server_is_lost_after_15_s_without_a_node_state():
    """3 missed messages at one every 5 s: lost, and the old state is not shown."""
    state = FeedState()
    state.accept(node(), 100.0)
    assert not state.shown(100.0 + SERVER_LOST_S - 0.1).server_lost
    shown = state.shown(100.0 + SERVER_LOST_S)
    assert shown.server_lost and shown.node_state is None


def test_a_new_node_state_ends_server_lost():
    """The server coming back shows at once."""
    state = FeedState()
    state.accept(node(), 100.0)
    assert state.shown(200.0).server_lost
    state.accept(node(), 200.0)
    assert not state.shown(200.0).server_lost


def test_a_node_state_for_another_node_does_not_keep_the_server_alive():
    """Only the node the demo watches counts as news of the server."""
    state = FeedState(node="node-01")
    state.accept(NodeState("node-02", NOW_MS, "ok", 1.0), 100.0)
    assert state.shown(100.0).server_lost


def test_a_height_from_another_drone_is_ignored():
    """Only this laptop's drone's height is shown."""
    state = FeedState(drone="tello-01")
    state.accept(node(), 100.0)
    state.accept(height(drone="tello-02"), 100.0)
    assert state.shown(100.0).height is None


def test_a_corrected_height_counts_only_while_the_node_is_ok():
    """Corrected needs the message's flag and an ok node and a live server."""
    state = FeedState()
    state.accept(node("ok"), 100.0)
    state.accept(height(), 100.0)
    shown = state.shown(100.0)
    assert shown.height.alt_m == 0.665 and shown.height.corrected


@pytest.mark.parametrize("bad", ["rejecting", "tamper", "stale", "unarmed"])
def test_a_height_is_not_corrected_when_the_node_is_not_ok(bad):
    """Any state but ok shows the height as uncorrected (decision 0008), even
    when the server's message still says corrected."""
    state = FeedState()
    state.accept(node(bad), 100.0)
    state.accept(height(corrected=True), 100.0)
    shown = state.shown(100.0)
    assert shown.height is not None and not shown.height.corrected


def test_a_height_is_not_corrected_when_the_message_says_so():
    """corrected false is the drone's own height; an ok node does not change that."""
    state = FeedState()
    state.accept(node("ok"), 100.0)
    state.accept(height(corrected=False), 100.0)
    assert not state.shown(100.0).height.corrected


def test_a_height_is_not_corrected_when_the_server_is_lost():
    """Without node state the correction cannot be trusted: shown as not corrected."""
    state = FeedState()
    state.accept(node("ok"), 100.0)
    state.accept(height(corrected=True), 100.0 + SERVER_LOST_S + 5)
    shown = state.shown(100.0 + SERVER_LOST_S + 5)
    assert shown.server_lost and shown.height is not None and not shown.height.corrected


def test_a_height_is_not_corrected_when_no_node_state_has_come():
    """An altitude with no node state yet is not corrected."""
    state = FeedState()
    state.accept(height(corrected=True), 100.0)
    assert not state.shown(100.0).height.corrected


def test_the_ceiling_alert_passes_through_with_its_height():
    """The laptop shows the server's ceiling_alert and the margin it was judged on."""
    state = FeedState()
    state.accept(node(), 100.0)
    state.accept(height(ceiling_alert=True, ceiling_margin_m=0.3), 100.0)
    shown = state.shown(100.0).height
    assert shown.ceiling_alert and shown.ceiling_margin_m == 0.3
    state.accept(height(ceiling_alert=False, ceiling_margin_m=0.9), 100.1)
    assert not state.shown(100.1).height.ceiling_alert


def test_the_ceiling_alert_is_shown_even_when_the_height_is_not_corrected():
    """Only the server compares against the margin; the laptop never hides its alert."""
    state = FeedState()
    state.accept(node("tamper"), 100.0)
    state.accept(height(corrected=False, ceiling_alert=True), 100.0)
    assert state.shown(100.0).height.ceiling_alert


def test_the_height_goes_away_when_no_altitude_arrives():
    """About 10 a second while flying, so a second of silence means the drone
    landed or the server has no drone state: nothing shows, not the old height."""
    state = FeedState()
    state.accept(node(), 100.0)
    state.accept(height(), 100.0)
    assert state.shown(100.0 + ALTITUDE_WINDOW_S - 0.01).height is not None
    assert state.shown(100.0 + ALTITUDE_WINDOW_S).height is None


def test_a_newer_altitude_keeps_the_height_on_screen():
    """Each message restarts the window."""
    state = FeedState()
    state.accept(node(), 100.0)
    for tick in range(30):
        state.accept(height(alt_m=tick / 10), 100.0 + tick * 0.1)
    assert state.shown(103.0).height.alt_m == 2.9


def test_the_window_is_a_second():
    """About 10 messages are missed before the height goes: long enough for a
    lossy Wi-Fi hop, short enough that a landed drone's height is gone at once."""
    assert ALTITUDE_WINDOW_S == 1.0 and SERVER_LOST_S == 15.0


def test_the_feed_takes_signed_messages_and_shows_them():
    """The checker and the state together: signed messages in, what to show out."""
    key = throwaway_key()
    clock = {"wall_ms": NOW_MS, "mono_s": 50.0}
    feed = Feed(key.public_key(), wall_ms=lambda: clock["wall_ms"], mono_s=lambda: clock["mono_s"])
    feed.on_message(NODE_TOPIC, sign(key, node_state(state="rejecting")))
    feed.on_message(DRONE_TOPIC, sign(key, altitude()))
    shown = feed.shown()
    assert shown.node_state == "rejecting" and not shown.height.corrected
    assert feed.drops_total() == 0


def test_a_forged_message_changes_nothing_and_is_counted():
    """A message signed by another key never reaches what is shown."""
    key = throwaway_key()
    feed = Feed(key.public_key(), wall_ms=lambda: NOW_MS, mono_s=lambda: 50.0)
    feed.on_message(NODE_TOPIC, sign(throwaway_key(), node_state()))
    assert feed.shown().server_lost and feed.drops_total() == 1


def test_the_clock_that_ends_server_lost_is_the_local_one():
    """The 15 s run from when the laptop got the message, not from its ts."""
    key = throwaway_key()
    clock = {"mono_s": 50.0}
    feed = Feed(key.public_key(), wall_ms=lambda: NOW_MS, mono_s=lambda: clock["mono_s"])
    feed.on_message(NODE_TOPIC, sign(key, node_state()))
    clock["mono_s"] = 50.0 + SERVER_LOST_S - 1
    assert not feed.shown().server_lost
    clock["mono_s"] = 50.0 + SERVER_LOST_S
    assert feed.shown().server_lost
