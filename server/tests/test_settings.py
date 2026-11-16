"""Tests for Settings: the server reads its broker connection from .env and
refuses anything missing or still a placeholder from .env.example."""

import secrets
from pathlib import Path

import pytest

from heimdall_server.__main__ import load_node_keys, load_settings
from heimdall_server.settings import DroneSettings, InfluxSettings, Settings, SettingsError

BASE_DIR = Path("/repo")

# A random password made at run time: a literal one here would be flagged by
# the repo's secret check, which cannot tell a test value from a real one.
TEST_PASSWORD = secrets.token_hex(8)


def valid_env(**changes: str) -> dict[str, str]:
    """A complete, valid set of server settings, with the given keys changed."""
    env = {
        "MQTT_HOST": "localhost",
        "MQTT_PORT": "8883",
        "MQTT_PASSWORD": TEST_PASSWORD,
        "MQTT_CA_FILE": "infra/certs/ca.crt",
        "NODE_PUBLIC_KEY_PATH": "keys/node-01.pub",
        "SERVER_PRIVATE_KEY_PATH": "keys/server.pem",
    }
    env.update(changes)
    return env


def test_reads_every_setting():
    """Each key in .env lands in its setting, the port as a number."""
    settings = Settings.from_env(valid_env(MQTT_CA_FILE="/etc/heimdall/ca.crt"), BASE_DIR)
    assert settings.mqtt_host == "localhost"
    assert settings.mqtt_port == 8883
    assert settings.mqtt_password == TEST_PASSWORD
    assert settings.ca_file == Path("/etc/heimdall/ca.crt")
    assert settings.node_key_file == Path("/repo/keys/node-01.pub")
    assert settings.server_key_file == Path("/repo/keys/server.pem")


def test_relative_ca_file_is_resolved_from_the_env_files_folder():
    """A relative MQTT_CA_FILE is taken from the .env file's folder, not the current one."""
    settings = Settings.from_env(valid_env(), BASE_DIR)
    assert settings.ca_file == Path("/repo/infra/certs/ca.crt")


ALL_KEYS = [
    "MQTT_HOST",
    "MQTT_PORT",
    "MQTT_PASSWORD",
    "MQTT_CA_FILE",
    "NODE_PUBLIC_KEY_PATH",
    "SERVER_PRIVATE_KEY_PATH",
]


@pytest.mark.parametrize("key", ALL_KEYS)
def test_missing_or_empty_setting_is_refused_by_name(key):
    """A key that is missing or empty is refused with an error naming it."""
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
        ("MQTT_PASSWORD", "change-me"),
    ],
)
def test_placeholder_from_env_example_is_refused_by_name(key, placeholder):
    """A value left as its .env.example placeholder is refused with an error naming the key."""
    with pytest.raises(SettingsError, match=key):
        Settings.from_env(valid_env(**{key: placeholder}), BASE_DIR)


# "²" and "٨٨٨٣" (Arabic-Indic digits) are digits to Python's isdigit(), but
# not plain ASCII numbers, so they must be refused like any other non-number.
@pytest.mark.parametrize("port", ["eighty", "0", "65536", "²", "٨٨٨٣"])
def test_port_must_be_a_number_from_1_to_65535(port):
    """MQTT_PORT is refused, with a SettingsError, unless it is a whole number from 1 to 65535."""
    with pytest.raises(SettingsError, match="MQTT_PORT"):
        Settings.from_env(valid_env(MQTT_PORT=port), BASE_DIR)


def test_password_never_shows_when_settings_are_printed():
    """Printing or logging the settings never shows the password."""
    settings = Settings.from_env(valid_env(), BASE_DIR)
    assert TEST_PASSWORD not in repr(settings)
    assert TEST_PASSWORD not in str(settings)


def test_password_with_a_dollar_sign_is_refused():
    """A $ in MQTT_PASSWORD is refused: Docker Compose reads it as the start of
    a variable when it hands the password to the broker, so the broker and the
    server would end up with different passwords."""
    with pytest.raises(SettingsError, match=r"MQTT_PASSWORD.*\$"):
        Settings.from_env(valid_env(MQTT_PASSWORD=TEST_PASSWORD + "$x"), BASE_DIR)


def test_env_file_values_are_read_as_written(tmp_path, monkeypatch):
    """The .env file is read without filling in ${...}, so the server sees the
    password exactly as written there and refuses one with a $ in it."""
    for key in ALL_KEYS:
        monkeypatch.delenv(key, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "MQTT_HOST=localhost\n"
        "MQTT_PORT=8883\n"
        f"MQTT_PASSWORD={TEST_PASSWORD}${{HOME}}\n"
        "MQTT_CA_FILE=ca.crt\n"
    )
    with pytest.raises(SettingsError, match="MQTT_PASSWORD"):
        load_settings(env_file)


def valid_influx_env(**changes: str) -> dict[str, str]:
    """A complete, valid set of InfluxDB settings, with the given keys changed."""
    env = {
        "INFLUXDB_URL": "http://localhost:8086",
        "INFLUXDB_TOKEN": TEST_PASSWORD,
        "INFLUXDB_ORG": "heimdall",
        "INFLUXDB_BUCKET": "heimdall",
    }
    env.update(changes)
    return env


def test_reads_every_influxdb_setting():
    """Each InfluxDB key in .env lands in its setting."""
    settings = InfluxSettings.from_env(valid_influx_env(INFLUXDB_URL="https://influx.test:8086"))
    assert settings.url == "https://influx.test:8086"
    assert settings.token == TEST_PASSWORD
    assert settings.org == "heimdall"
    assert settings.bucket == "heimdall"


INFLUX_KEYS = ["INFLUXDB_URL", "INFLUXDB_TOKEN", "INFLUXDB_ORG", "INFLUXDB_BUCKET"]


@pytest.mark.parametrize("key", INFLUX_KEYS)
def test_missing_or_empty_influxdb_setting_is_refused_by_name(key):
    """An InfluxDB key that is missing or empty is refused with an error naming it."""
    env = valid_influx_env()
    del env[key]
    with pytest.raises(SettingsError, match=key):
        InfluxSettings.from_env(env)
    with pytest.raises(SettingsError, match=key):
        InfluxSettings.from_env(valid_influx_env(**{key: ""}))


def test_placeholder_influxdb_token_is_refused():
    """INFLUXDB_TOKEN left as change-me, as .env.example has it, is refused by name."""
    with pytest.raises(SettingsError, match="INFLUXDB_TOKEN"):
        InfluxSettings.from_env(valid_influx_env(INFLUXDB_TOKEN="change-me"))


@pytest.mark.parametrize("url", ["localhost:8086", "ftp://localhost:8086", "http://", "8086"])
def test_influxdb_url_must_be_http_or_https(url):
    """INFLUXDB_URL is refused unless it is an http or https address with a host."""
    with pytest.raises(SettingsError, match="INFLUXDB_URL"):
        InfluxSettings.from_env(valid_influx_env(INFLUXDB_URL=url))


def test_influxdb_token_never_shows_when_settings_are_printed():
    """Printing or logging the InfluxDB settings never shows the token."""
    settings = InfluxSettings.from_env(valid_influx_env())
    assert TEST_PASSWORD not in repr(settings)
    assert TEST_PASSWORD not in str(settings)


def test_an_absolute_node_key_path_is_kept():
    """An absolute NODE_PUBLIC_KEY_PATH is used as it is."""
    settings = Settings.from_env(
        valid_env(NODE_PUBLIC_KEY_PATH="/etc/heimdall/node-01.pub"), BASE_DIR
    )
    assert settings.node_key_file == Path("/etc/heimdall/node-01.pub")


def write_env_file(folder: Path, node_key_path: str, server_key_path: str = "server.pem") -> Path:
    """Writes a complete .env in the folder, with a CA file and a server key
    file that exist, and the given NODE_PUBLIC_KEY_PATH and
    SERVER_PRIVATE_KEY_PATH, and returns its path."""
    (folder / "ca.crt").write_text("a CA certificate\n")
    (folder / "server.pem").write_text("a server key\n")
    env_file = folder / ".env"
    env_file.write_text(
        "MQTT_HOST=localhost\n"
        "MQTT_PORT=8883\n"
        f"MQTT_PASSWORD={TEST_PASSWORD}\n"
        "MQTT_CA_FILE=ca.crt\n"
        f"NODE_PUBLIC_KEY_PATH={node_key_path}\n"
        f"SERVER_PRIVATE_KEY_PATH={server_key_path}\n"
    )
    return env_file


def test_a_missing_node_key_file_is_refused_by_name(tmp_path, monkeypatch):
    """With no file at NODE_PUBLIC_KEY_PATH the server refuses to start, naming
    the key, rather than dropping every reading as unknown_id."""
    for key in ALL_KEYS:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(SettingsError, match="NODE_PUBLIC_KEY_PATH.*node-01.pub"):
        load_settings(write_env_file(tmp_path, "keys/node-01.pub"))


def test_a_node_key_file_that_is_not_a_public_key_is_refused_by_name(tmp_path, monkeypatch):
    """A file at NODE_PUBLIC_KEY_PATH that holds no P-256 public key is refused, naming the key."""
    for key in ALL_KEYS:
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "node-01.pub").write_text("not a key\n")
    settings = load_settings(write_env_file(tmp_path, "node-01.pub"))
    with pytest.raises(SettingsError, match="NODE_PUBLIC_KEY_PATH"):
        load_node_keys(settings)


def test_a_missing_server_key_file_is_refused_by_name(tmp_path, monkeypatch):
    """With no file at SERVER_PRIVATE_KEY_PATH the server refuses to start,
    naming the key and the command that makes one."""
    for key in ALL_KEYS:
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "node-01.pub").write_text("a node key\n")
    env_file = write_env_file(tmp_path, "node-01.pub", "keys/server.pem")
    with pytest.raises(SettingsError, match="SERVER_PRIVATE_KEY_PATH.*make-server-key"):
        load_settings(env_file)


def test_reads_the_ceiling_and_its_alert_margin():
    """CEILING_M and CEILING_ALERT_MARGIN_M are read as metres."""
    drone = DroneSettings.from_env({"CEILING_M": "3.05", "CEILING_ALERT_MARGIN_M": "0.5"})
    assert (drone.ceiling_m, drone.alert_margin_m) == (3.05, 0.5)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("CEILING_M", ""),
        ("CEILING_M", "<your-ceiling-height-in-m>"),
        ("CEILING_M", "high"),
        ("CEILING_M", "0"),
        ("CEILING_M", "-3"),
        ("CEILING_M", "nan"),
        ("CEILING_M", "inf"),
        ("CEILING_ALERT_MARGIN_M", "-0.5"),
        ("CEILING_ALERT_MARGIN_M", "3.05"),  # as high as the ceiling: the alert would never end
    ],
)
def test_a_ceiling_setting_that_is_not_a_usable_height_is_refused_by_name(key, value):
    """The ceiling must be a positive number of metres, the margin from 0 to below it."""
    env = {"CEILING_M": "3.05", "CEILING_ALERT_MARGIN_M": "0.5", key: value}
    with pytest.raises(SettingsError, match=key):
        DroneSettings.from_env(env)


def test_a_missing_server_key_with_its_public_key_committed_says_to_copy_it(tmp_path, monkeypatch):
    """On a fresh clone keys/server.pub is there and make-server-key refuses,
    so the error says to copy the real key or use the stand-in's throwaway one."""
    for key in ALL_KEYS:
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "node-01.pub").write_text("a node key\n")
    (tmp_path / "keys").mkdir()
    (tmp_path / "keys" / "server.pub").write_text("the committed key\n")
    env_file = write_env_file(tmp_path, "node-01.pub", "keys/server.pem")
    with pytest.raises(SettingsError) as refused:
        load_settings(env_file)
    message = str(refused.value)
    assert "server.pub is already there" in message
    assert "copy it from there" in message
    assert "python -m tests.stand_in_node" in message
    assert "make-server-key" not in message
