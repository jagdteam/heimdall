"""Tests for the camera model file: a calibration is saved as JSON and read
back exactly, and a file missing keys, not JSON, or not there is refused."""

import json

import pytest

from heimdall_drone.camera_model import CalibrationError, CameraModel
from tests.test_calibration import CX, FX, true_model


def test_the_model_survives_json_exactly(tmp_path):
    model = true_model(rms_px=0.30791234567)
    text = model.to_json()
    assert CameraModel.from_json(text) == model
    keys = "width height camera_matrix distortion rms_px views pattern square_mm"
    assert list(json.loads(text)) == keys.split()
    assert json.loads(text)["camera_matrix"][0] == [FX, 0.0, CX]
    model.save(tmp_path / "camera" / "tello.json")
    assert CameraModel.load(tmp_path / "camera" / "tello.json") == model


def test_a_model_file_that_is_missing_keys_or_not_json_is_refused(tmp_path):
    partial = json.loads(true_model().to_json())
    del partial["distortion"], partial["rms_px"]
    with pytest.raises(CalibrationError, match="missing.*distortion.*rms_px"):
        CameraModel.from_json(json.dumps(partial))
    with pytest.raises(CalibrationError, match="not valid JSON"):
        CameraModel.from_json("{")
    with pytest.raises(CalibrationError, match="nothing.json"):
        CameraModel.load(tmp_path / "nothing.json")
