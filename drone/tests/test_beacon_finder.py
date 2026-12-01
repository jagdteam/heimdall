"""Tests for the beacon finder: the node's two LEDs blinking together at 2 Hz
are found in the picture with the glow close around them, and steady lights,
other blink rates, single flickers and far blinks are not taken for them."""

import math

import numpy as np
import pytest

from heimdall_drone.beacon.finder import NOT_FOUND, Beacon, BeaconFinder, Blob
from tests.beacon_scenes import WIDTH, Dot, centre_offset, picture, scene

# The two LEDs side by side, 12 px apart (inside the finder's reach of 0.08 of
# the 240 px width), left of and below the centre; CENTRE is halfway between.
LEFT, RIGHT = Dot(110, 110), Dot(122, 110)
CENTRE = (116, 110)
# A test dot of radius 2.5 covers 21 pixels.
DOT_AREA = 21


def disc(area: float) -> float:
    """The diameter of a disc of area pixels, as the finder reports ds."""
    return 2.0 * math.sqrt(area / math.pi)


def run(frames, finder: BeaconFinder | None = None) -> list[Beacon]:
    """Feeds every frame to a finder and returns what it reported for each."""
    finder = finder or BeaconFinder()
    return [finder.update(time_ms, image) for time_ms, image in frames]


def test_two_dots_blinking_at_2_hz_are_found_with_their_centre_and_size():
    """The beacon is the point halfway between the two dots, and ds the
    diameter of a disc as big as both together."""
    beacons = run(scene(2.0, [LEFT, RIGHT]))
    dx, dy = centre_offset(*CENTRE)
    for beacon in beacons[40:]:
        assert beacon.ok is True
        assert beacon.dx == pytest.approx(dx, abs=0.5)
        assert beacon.dy == pytest.approx(dy, abs=0.5)
        assert beacon.ds == pytest.approx(disc(2 * DOT_AREA), abs=0.01)
        assert len(beacon.blobs) == 2


def test_nothing_is_reported_before_most_of_a_second_has_been_seen():
    """With under 0.75 s of frames there is too little to judge a 2 Hz blink."""
    beacons = run(scene(0.7, [LEFT, RIGHT]))
    assert all(beacon.ok is False for beacon in beacons)
    assert (beacons[-1].dx, beacons[-1].dy, beacons[-1].ds) == (0.0, 0.0, 1.0)


def test_a_steady_bright_lamp_is_not_the_beacon():
    """A lamp that is always on never swings, however bright it is."""
    lamp = Dot(60, 40, level=200, hz=0, radius=8)
    assert not any(beacon.ok for beacon in run(scene(3.0, [lamp])))


def test_the_beacon_is_found_beside_a_steady_lamp():
    """A lamp in the same picture does not move the beacon."""
    lamp = Dot(60, 40, level=200, hz=0, radius=8)
    beacon = run(scene(2.0, [lamp, LEFT, RIGHT]))[-1]
    assert beacon.ok is True
    assert beacon.dx == pytest.approx(centre_offset(*CENTRE)[0], abs=0.5)


@pytest.mark.parametrize("hz", [0.5, 6.0, 7.5])
def test_a_dot_blinking_at_a_very_different_rate_is_not_the_beacon(hz):
    """Slow fades and fast flicker do not fit a 2 Hz blink."""
    beacons = run(scene(4.0, [Dot(110, 110, hz=hz), Dot(122, 110, hz=hz)]))
    assert not any(beacon.ok for beacon in beacons)


def test_one_flash_is_not_the_beacon():
    """A single bright flicker, one frame long, is not a blink."""
    frames = list(scene(3.0, []))
    flash = picture(0.0, [Dot(100, 110, level=200, hz=0)], np.random.default_rng(2))
    frames[45] = (frames[45][0], flash)
    assert not any(beacon.ok for beacon in run(frames))


def test_one_dot_alone_is_the_beacon_with_its_own_size():
    """With only one LED seen, the beacon is that dot and ds its size, over 1."""
    beacon = run(scene(2.0, [Dot(150, 60)]))[-1]
    assert beacon.ok is True
    dx, dy = centre_offset(150, 60)
    assert beacon.dx == pytest.approx(dx, abs=0.5)
    assert beacon.dy == pytest.approx(dy, abs=0.5)
    assert beacon.ds == pytest.approx(disc(DOT_AREA), abs=0.01)
    assert beacon.ds > 1.0
    assert len(beacon.blobs) == 1


def test_a_bigger_dot_reports_a_bigger_size():
    """ds grows with how big the board looks, so it can tell how close it is."""
    small = run(scene(2.0, [Dot(150, 60, radius=3)]))[-1]
    big = run(scene(2.0, [Dot(150, 60, radius=6)]))[-1]
    assert big.ds == pytest.approx(2 * small.ds, rel=0.1)


def test_a_dimmer_glow_close_by_joins_the_beacon_and_grows_its_size():
    """The LEDs' blink lighting what is next to them, in phase, is part of the board."""
    glow = Dot(116, 124, level=90)
    beacon = run(scene(2.0, [LEFT, RIGHT, glow]))[-1]
    assert len(beacon.blobs) == 3
    assert beacon.dx == pytest.approx(centre_offset(*CENTRE)[0], abs=0.5)
    assert beacon.ds == pytest.approx(disc(3 * DOT_AREA), abs=0.01)


def test_a_far_blink_in_phase_does_not_move_the_beacon():
    """A dimmer blob blinking in step far away (a textured edge pulsing with
    the video's keyframes) stays out of the beacon."""
    far = Dot(200, 40, level=90)
    beacon = run(scene(2.0, [LEFT, RIGHT, far]))[-1]
    assert len(beacon.blobs) == 2
    assert beacon.dx == pytest.approx(centre_offset(*CENTRE)[0], abs=0.5)


def test_a_dimmer_reflection_farther_below_is_left_out():
    """A dimmer copy of the left LED 30 px below it, past the reach, is left out."""
    reflection = Dot(110, 140, level=90)
    beacon = run(scene(2.0, [LEFT, RIGHT, reflection]))[-1]
    assert beacon.ok is True
    assert beacon.dx == pytest.approx(centre_offset(*CENTRE)[0], abs=0.5)
    assert beacon.dy == pytest.approx(centre_offset(*CENTRE)[1], abs=0.5)
    assert len(beacon.blobs) == 2


def test_a_dimmer_reflection_of_both_leds_is_left_out():
    """Two dimmer copies 40 px below, side by side, stay out of the beacon."""
    reflections = [Dot(110, 150, level=80), Dot(122, 150, level=80)]
    beacon = run(scene(2.0, [LEFT, RIGHT, *reflections]))[-1]
    assert beacon.dy == pytest.approx(centre_offset(*CENTRE)[1], abs=0.5)
    assert len(beacon.blobs) == 2


def test_a_dot_blinking_in_turn_close_by_is_left_out():
    """Side by side but out of phase: not the node's LEDs, which blink together."""
    beacon = run(scene(2.0, [LEFT, Dot(122, 110, phase_s=0.25)]))[-1]
    assert len(beacon.blobs) == 1
    assert beacon.ds == pytest.approx(disc(DOT_AREA), abs=0.01)


def test_a_blue_led_counts_though_it_adds_little_to_gray():
    """Brightness is the brightest of blue, green and red, so a blue LED shows."""
    beacon = run(scene(2.0, [LEFT, RIGHT], colour=0))[-1]
    assert beacon.ok is True
    assert beacon.ds == pytest.approx(disc(2 * DOT_AREA), abs=0.01)


def test_a_short_gap_in_the_frames_does_not_stop_it():
    """200 ms of video missing: the finder goes on and still finds the beacon."""
    beacons = run(scene(2.5, [LEFT, RIGHT], missing=(1.2, 1.4)))
    assert all(beacon.ok for beacon in beacons[-20:])
    assert beacons[-1].ds == pytest.approx(disc(2 * DOT_AREA), abs=0.01)


def test_a_gap_longer_than_the_window_starts_it_over():
    """After 2 s with no video, it waits for most of a second again."""
    beacons = run(scene(4.0, [LEFT, RIGHT], missing=(1.2, 3.2)))
    after_gap = beacons[36:]  # frames from 3.2 s on
    assert after_gap[0].ok is False
    assert after_gap[-1].ok is True


def test_time_going_back_starts_it_over():
    """A frame older than the last one (a restarted relay) empties the window."""
    finder = BeaconFinder()
    run(scene(2.0, [LEFT, RIGHT]), finder)
    time_ms, image = next(iter(scene(1.0, [LEFT, RIGHT], start_ms=1_000)))
    assert finder.update(time_ms, image).ok is False


def test_the_numbers_are_plain_python_types():
    """dx, dy, ds are float and ok is bool, as the signed message needs."""
    beacon = run(scene(2.0, [LEFT, RIGHT]))[-1]
    assert type(beacon.ok) is bool
    assert {type(beacon.dx), type(beacon.dy), type(beacon.ds)} == {float}


def test_scaling_a_beacon_scales_its_place_and_size_but_not_not_found():
    """A beacon found on a half-size picture is doubled back to full-size pixels."""
    blob = Blob(10.0, 20.0, 4, 100.0, 0.0)
    pair = Beacon(True, -3.0, 4.5, 12.0, (blob, blob)).scaled(2.0)
    assert (pair.dx, pair.dy, pair.ds) == (-6.0, 9.0, 24.0)
    assert (pair.blobs[0].x, pair.blobs[0].y) == (20.5, 40.5)
    alone = Beacon(True, -3.0, 4.5, 3.0, (blob,)).scaled(2.0)
    assert alone.ds == 6.0
    assert NOT_FOUND.scaled(2.0).ds == 1.0


def test_the_whole_picture_width_is_used():
    """A dot near the right edge is still found where it is."""
    beacon = run(scene(2.0, [Dot(WIDTH - 6, 90)]))[-1]
    assert beacon.dx == pytest.approx(centre_offset(WIDTH - 6, 90)[0], abs=0.5)
