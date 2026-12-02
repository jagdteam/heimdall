"""Depth from one camera picture: Depth Anything V2 Metric Indoor, which gives
each pixel's distance in metres (decision 0007 step 4).

It does not know the Tello's focal length, so its distances carry a constant
scale error on the Tello's lens until step 5 measures it (keepout.Settings.scale).
The Small model runs at about 15 depth maps a second on an Apple M5, but
squashes about 1 frame in 20 flat (keepout.is_collapsed); Base is steadier at
about 5.5 a second.
"""

import time

import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModelForDepthEstimation

SMALL = "depth-anything/Depth-Anything-V2-Metric-Indoor-Small-hf"
BASE = "depth-anything/Depth-Anything-V2-Metric-Indoor-Base-hf"


def device() -> str:
    """Apple's GPU when PyTorch can use it, an Nvidia GPU when there is one, else the CPU."""
    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


class DepthModel:
    """One loaded depth model, turning RGB pictures into depth maps in metres,
    and timing how long the model itself takes on each."""

    def __init__(self, name: str = SMALL, where: str | None = None, offline: bool = False) -> None:
        """Loads the model by its Hugging Face name onto the given device (the
        best one there is by default). offline loads only from the local cache,
        never downloading, and raises OSError when it is not there."""
        self.where = where or device()
        self._processor = AutoImageProcessor.from_pretrained(name, local_files_only=offline)
        model = AutoModelForDepthEstimation.from_pretrained(name, local_files_only=offline)
        self._model = model.to(self.where).eval()
        self.timings_s: list[float] = []

    def depth(self, image: Image.Image) -> np.ndarray:
        """The picture's depth map: rows x columns of metres, at the model's own
        size (the keep-out signal works in fractions of the frame, so any size
        lines up with the picture). Times the model alone, without the resizing."""
        inputs = self._processor(images=image.convert("RGB"), return_tensors="pt").to(self.where)
        start = time.perf_counter()
        with torch.no_grad():
            predicted = self._model(**inputs).predicted_depth
        if self.where == "mps":
            # MPS runs ahead of Python; wait for it so the time is the model's.
            torch.mps.synchronize()
        self.timings_s.append(time.perf_counter() - start)
        return predicted.squeeze().float().cpu().numpy()
