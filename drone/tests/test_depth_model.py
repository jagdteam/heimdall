"""Tests for the depth model. The real model runs only when it is already in
the local Hugging Face cache, so the tests pass offline and never download it;
run `python -m heimdall_drone.depth.run` on a clip once online to fetch it."""

import numpy as np
import pytest
from PIL import Image

from heimdall_drone.depth.model import SMALL, DepthModel, device


def test_the_device_is_one_pytorch_can_use():
    """The model goes on Apple's GPU, an Nvidia GPU, or the CPU."""
    assert device() in ("mps", "cuda", "cpu")


def test_the_real_model_gives_metres_for_every_pixel():
    """A picture of a plain wall gives a depth map of finite, positive metres,
    and the model's own time is recorded."""
    try:
        model = DepthModel(SMALL, offline=True)
    except OSError:
        pytest.skip(f"{SMALL} is not in the local Hugging Face cache")
    depth = model.depth(Image.new("RGB", (320, 240), (180, 170, 160)))
    assert depth.ndim == 2 and np.isfinite(depth).all() and (depth > 0).all()
    assert len(model.timings_s) == 1
