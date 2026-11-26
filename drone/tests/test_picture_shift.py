"""Tests for PictureShift: how far the picture moved from one frame to the next."""

import cv2
import numpy as np
import pytest

from heimdall_drone.drift.picture_shift import (
    ANCHOR_FRAMES,
    AnchorScale,
    PictureShift,
    measure_pair,
)


def texture(width: int = 320, height: int = 240, seed: int = 1) -> np.ndarray:
    """A grayscale picture full of corners to follow: random dots, blurred so
    each one spans a few pixels, as a real scene's edges do."""
    noise = np.random.default_rng(seed).integers(0, 256, (height, width), dtype=np.uint8)
    return cv2.GaussianBlur(noise, (5, 5), 1.5)


def moved(picture: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """picture slid dx pixels right and dy pixels down, edges filled by mirroring."""
    shift = np.float32([[1, 0, dx], [0, 1, dy]])
    size = (picture.shape[1], picture.shape[0])
    return cv2.warpAffine(
        picture, shift, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT
    )


def test_the_first_frame_has_no_shift():
    """There is nothing to compare the first frame with."""
    assert PictureShift().step(texture()) is None


@pytest.mark.parametrize(("dx", "dy"), [(2.5, -1.25), (-6.0, 0.0), (0.0, 4.0)])
def test_a_slid_picture_reads_its_slide(dx, dy):
    """A picture slid right and down reads that slide, to a tenth of a pixel."""
    shift = PictureShift()
    shift.step(texture())
    result = shift.step(moved(texture(), dx, dy))
    assert result is not None
    assert result == pytest.approx((dx, dy), abs=0.1)


def test_a_still_picture_with_sensor_noise_adds_up_to_under_half_a_pixel():
    """150 frames (5 s) of the same scene, each with its own sensor noise,
    add up to under half a pixel either way."""
    rng = np.random.default_rng(2)
    shift = PictureShift()
    total = np.zeros(2)
    for _ in range(150):
        noisy = np.clip(texture() + rng.normal(0, 2, (240, 320)), 0, 255).astype(np.uint8)
        step = shift.step(noisy)
        total += step if step is not None else 0
    assert np.abs(total).max() < 0.5


def test_a_blank_picture_has_no_shift():
    """A flat gray picture has no corners to follow, so no shift is made up."""
    shift = PictureShift()
    shift.step(texture())
    assert shift.step(np.full((240, 320), 128, np.uint8)) is None
    assert shift.step(np.full((240, 320), 128, np.uint8)) is None


def zoomed(picture: np.ndarray, factor: float) -> np.ndarray:
    """picture enlarged by factor about its centre, edges filled by mirroring."""
    height, width = picture.shape
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), 0, factor)
    return cv2.warpAffine(
        picture, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT
    )


def test_a_five_percent_zoom_reads_a_scale_near_1_05():
    """A picture that grows 5% (the drone moved toward the scene) reads scale
    about 1.05. (Its median slide is not tested: corners are not spread evenly, so it is not 0.)"""
    tracker = PictureShift()
    tracker.measure(texture())
    move = tracker.measure(zoomed(texture(), 1.05))
    assert move is not None
    assert move.scale == pytest.approx(1.05, abs=0.01)


def test_a_pure_slide_reads_a_scale_of_1():
    """Sliding the picture changes its position, not its size."""
    tracker = PictureShift()
    tracker.measure(texture())
    move = tracker.measure(moved(texture(), 4.0, -2.0))
    assert move is not None
    assert move.scale == pytest.approx(1.0, abs=0.005)
    assert (move.dx, move.dy) == pytest.approx((4.0, -2.0), abs=0.1)


def test_step_still_returns_only_the_slide():
    """step() keeps its two-number answer for the live tracker."""
    tracker = PictureShift()
    tracker.step(texture())
    assert len(tracker.step(moved(texture(), 3.0, 0.0))) == 2


def anchored_scales(frames: list[np.ndarray]) -> list[float]:
    """The anchored scale AnchorScale gives for each frame in a row."""
    anchor = AnchorScale()
    return [anchor.step(frame) for frame in frames]


def test_the_anchored_scale_is_not_known_before_one_anchor_step_has_passed():
    """Frames 0 to ANCHOR_FRAMES - 1 have no frame ANCHOR_FRAMES back, so NaN."""
    scales = anchored_scales([texture()] * (ANCHOR_FRAMES + 1))
    assert all(np.isnan(scales[:ANCHOR_FRAMES]))
    assert scales[ANCHOR_FRAMES] == pytest.approx(1.0, abs=0.005)


def step_product(scales: list[float]) -> float:
    """The product of the anchored scales at frames 15, 30, 45 and so on."""
    return float(np.prod(scales[ANCHOR_FRAMES::ANCHOR_FRAMES]))


def test_anchored_steps_of_a_half_percent_zoom_a_frame_multiply_to_1_005_to_the_60():
    """60 frames each 0.5% bigger than the one before: x1.349 in all, within 3%."""
    frames = [zoomed(texture(), 1.005**k) for k in range(61)]
    assert step_product(anchored_scales(frames)) == pytest.approx(1.005**60, rel=0.03)


def test_anchored_steps_of_a_pure_slide_multiply_to_1():
    """60 frames each sliding half a pixel: the scale stays 1.0 within 1%."""
    frames = [moved(texture(), 0.5 * k, 0.0) for k in range(61)]
    assert step_product(anchored_scales(frames)) == pytest.approx(1.0, rel=0.01)


def test_anchored_steps_of_a_still_noisy_scene_do_not_pile_up_a_bias():
    """150 frames of one scene with sensor noise: the steps multiply to 1.0
    within 2%, where a tiny bias in every frame pair would have compounded."""
    rng = np.random.default_rng(3)
    frames = [
        np.clip(texture() + rng.normal(0, 2, (240, 320)), 0, 255).astype(np.uint8)
        for _ in range(151)
    ]
    assert step_product(anchored_scales(frames)) == pytest.approx(1.0, rel=0.02)


def test_measure_pair_reads_the_scale_between_two_frames_far_apart():
    """The scale between a frame and one 1.1 times bigger reads 1.1."""
    move = measure_pair(texture(), zoomed(texture(), 1.1))
    assert move is not None
    assert move.scale == pytest.approx(1.1, abs=0.01)
