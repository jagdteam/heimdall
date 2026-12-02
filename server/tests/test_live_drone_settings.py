"""Tests of the live drone feed's settings: off while DRONE_PUBLIC_KEY_PATH is
empty, and with it set, the laptop's key and the ceiling settings are needed."""

import secrets
from pathlib import Path

import pytest

from heimdall_server.live_drone import LiveDronePlan
from heimdall_server.settings import SettingsError
from tests.fake_drone import FakeDrone

INFLUX = {
    "INFLUXDB_URL": "http://localhost:8086",
    # Made at run time: the repo's secret check flags any literal token.
    "INFLUXDB_TOKEN": secrets.token_hex(8),
    "INFLUXDB_ORG": "heimdall",
    "INFLUXDB_BUCKET": "heimdall",
}
CEILING = {"CEILING_M": "3.0", "CEILING_ALERT_MARGIN_M": "0.5"}


def write_key(folder: Path, name: str = "tello-01.pub") -> Path:
    """Writes a throwaway laptop public key named name in folder and returns its path."""
    path = folder / name
    path.write_bytes(FakeDrone().public_key_pem())
    return path


@pytest.mark.parametrize("env", [{}, {"DRONE_PUBLIC_KEY_PATH": ""}])
def test_no_drone_key_means_no_live_drone(env, tmp_path):
    """Unset or empty, as .env.example has it, the server runs without a live drone."""
    assert LiveDronePlan.load({**env, **INFLUX}, tmp_path) is None


def test_a_relative_key_path_is_taken_from_the_env_files_folder(tmp_path):
    """keys/tello-01.pub is read next to the .env file, and names the drone."""
    (tmp_path / "keys").mkdir()
    write_key(tmp_path / "keys")
    env = {"DRONE_PUBLIC_KEY_PATH": "keys/tello-01.pub", **INFLUX, **CEILING}
    plan = LiveDronePlan.load(env, tmp_path)
    assert plan is not None
    assert plan.keys.nodes == ("tello-01",)
    assert (plan.drone.ceiling_m, plan.drone.alert_margin_m) == (3.0, 0.5)


def test_a_missing_key_file_is_refused_by_name(tmp_path):
    """A key path with no file behind it is refused, naming the setting."""
    env = {"DRONE_PUBLIC_KEY_PATH": str(tmp_path / "tello-01.pub"), **INFLUX, **CEILING}
    with pytest.raises(SettingsError, match="DRONE_PUBLIC_KEY_PATH"):
        LiveDronePlan.load(env, tmp_path)


def test_a_key_file_not_named_after_a_drone_is_refused(tmp_path):
    """The key's file name is the drone's id, so it must be one."""
    env = {"DRONE_PUBLIC_KEY_PATH": str(write_key(tmp_path, "Tello.pub")), **INFLUX, **CEILING}
    with pytest.raises(SettingsError, match="DRONE_PUBLIC_KEY_PATH"):
        LiveDronePlan.load(env, tmp_path)


def test_a_live_drone_needs_the_ceiling(tmp_path):
    """Without CEILING_M the server cannot raise the ceiling alert, so it refuses to start."""
    env = {"DRONE_PUBLIC_KEY_PATH": str(write_key(tmp_path)), **INFLUX}
    with pytest.raises(SettingsError, match="CEILING_M"):
        LiveDronePlan.load(env, tmp_path)
