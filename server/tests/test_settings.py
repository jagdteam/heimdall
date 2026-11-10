"""Tests for Settings: the server reads its broker connection from .env and
refuses anything missing or still a placeholder from .env.example."""

import secrets
from pathlib import Path

import pytest

from heimdall_server.settings import Settings, SettingsError

BASE_DIR = Path("/repo")

# A random password made at run time: a literal one here would be flagged by
# the repo's secret check, which cannot tell a test value from a real one.
TEST_PASSWORD = secrets.token_hex(8)


def valid_env(**changes: str) -> dict[str, str]:
    """A complete, valid set of server settings, with the given keys changed."""
    env = {
        "MQTT_HOST": "localhost",
        "MQTT_PORT": "8883",
        "MQTT_USERNAME": "server",
        "MQTT_PASSWORD": TEST_PASSWORD,
        "MQTT_CA_FILE": "infra/certs/ca.crt",
    }
    env.update(changes)
    return env


def test_reads_every_setting():
    settings = Settings.from_env(valid_env(MQTT_CA_FILE="/etc/heimdall/ca.crt"), BASE_DIR)
    assert settings.mqtt_host == "localhost"
    assert settings.mqtt_port == 8883
    assert settings.mqtt_username == "server"
    assert settings.mqtt_password == TEST_PASSWORD
    assert settings.ca_file == Path("/etc/heimdall/ca.crt")


def test_relative_ca_file_is_resolved_from_the_env_files_folder():
    settings = Settings.from_env(valid_env(), BASE_DIR)
    assert settings.ca_file == Path("/repo/infra/certs/ca.crt")


ALL_KEYS = ["MQTT_HOST", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD", "MQTT_CA_FILE"]


@pytest.mark.parametrize("key", ALL_KEYS)
def test_missing_or_empty_setting_is_refused_by_name(key):
    env = valid_env()
    del env[key]
    with pytest.raises(SettingsError, match=key):
        Settings.from_env(env, BASE_DIR)
    with pytest.raises(SettingsError, match=key):
        Settings.from_env(valid_env(**{key: ""}), BASE_DIR)


@pytest.mark.parametrize(
    ("key", "placeholder"),
    [
        ("MQTT_HOST", "<your-broker-hostname>"),
        ("MQTT_USERNAME", "<your-mqtt-username>"),
        ("MQTT_PASSWORD", "change-me"),
    ],
)
def test_placeholder_from_env_example_is_refused_by_name(key, placeholder):
    with pytest.raises(SettingsError, match=key):
        Settings.from_env(valid_env(**{key: placeholder}), BASE_DIR)


@pytest.mark.parametrize("port", ["eighty", "0", "65536"])
def test_port_must_be_a_number_from_1_to_65535(port):
    with pytest.raises(SettingsError, match="MQTT_PORT"):
        Settings.from_env(valid_env(MQTT_PORT=port), BASE_DIR)


def test_password_never_shows_when_settings_are_printed():
    settings = Settings.from_env(valid_env(), BASE_DIR)
    assert TEST_PASSWORD not in repr(settings)
    assert TEST_PASSWORD not in str(settings)
