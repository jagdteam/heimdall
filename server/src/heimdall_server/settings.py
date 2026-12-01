"""The server's settings: where the MQTT broker is and how to log in to it,
and where InfluxDB is, read from .env at the repo root (.env.example lists
every key)."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

# The password placeholder in .env.example; a server must never run with it.
# Ruff's S105 reads this as a hardcoded password; it is the known placeholder that is refused.
PLACEHOLDER_PASSWORD = "change-me"  # noqa: S105

# The server's broker login. Not a setting: the broker's start.sh and its
# access rules (infra/mosquitto/acl) only know a login by this name.
MQTT_USERNAME = "server"


class SettingsError(ValueError):
    """A setting is missing, still a .env.example placeholder, or not a valid value."""


def read_env(env_file: Path) -> dict[str, str]:
    """Reads every value from the env file. A variable already set in the
    shell wins over the file, as usual for .env files. Values are read as
    written, with no ${...} filled in, so a $ in a password is seen and refused."""
    if not env_file.is_file():
        raise SettingsError(f"no env file at {env_file}; copy .env.example to .env (README.md)")
    values = {
        key: value
        for key, value in dotenv_values(env_file, interpolate=False).items()
        if value is not None
    }
    values.update(os.environ)
    return values


@dataclass(frozen=True)
class Settings:
    """Where the broker is, the server's password, the CA that signed the
    broker's certificate, the node's public key file, and the server's own
    private key file, which signs acks. The password is left out of repr, so
    printing or logging the settings never shows it."""

    mqtt_host: str
    mqtt_port: int
    mqtt_password: str = field(repr=False)
    ca_file: Path
    node_key_file: Path
    server_key_file: Path

    @classmethod
    def from_env(cls, env: Mapping[str, str], base_dir: Path) -> "Settings":
        """Builds the settings from .env values. A relative MQTT_CA_FILE,
        NODE_PUBLIC_KEY_PATH, or SERVER_PRIVATE_KEY_PATH is taken from base_dir,
        the .env file's folder.
        Raises SettingsError naming the first key that is missing, empty, or
        still a placeholder."""
        return cls(
            mqtt_host=_required(env, "MQTT_HOST"),
            mqtt_port=_port(env),
            mqtt_password=_password(env),
            ca_file=_path(env, "MQTT_CA_FILE", base_dir),
            node_key_file=node_key_path(env, base_dir),
            server_key_file=server_key_path(env, base_dir),
        )


@dataclass(frozen=True)
class InfluxSettings:
    """Where InfluxDB is, the server's token, and the org and bucket that hold
    every point (docs/data-schema.md, InfluxDB). Kept apart from Settings so a
    command that only touches InfluxDB, such as reset-node, needs no broker
    settings. The token is left out of repr, so printing or logging the
    settings never shows it."""

    url: str
    token: str = field(repr=False)
    org: str
    bucket: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "InfluxSettings":
        """Builds the settings from .env values. Raises SettingsError naming the
        first key that is missing, empty, or still a placeholder, or an
        INFLUXDB_URL that is not an http or https address."""
        url = _required(env, "INFLUXDB_URL")
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise SettingsError(
                f"INFLUXDB_URL must be an http:// or https:// address, such as "
                f"http://localhost:8086, not {url!r}"
            )
        return cls(
            url=url,
            token=_required(env, "INFLUXDB_TOKEN"),
            org=_required(env, "INFLUXDB_ORG"),
            bucket=_required(env, "INFLUXDB_BUCKET"),
        )


def _required(env: Mapping[str, str], key: str) -> str:
    """Returns the key's value, refusing it when it is missing, empty, or a
    .env.example placeholder: change-me, or a hint in angle brackets like <your-mqtt-username>."""
    value = env.get(key) or ""
    if not value:
        raise SettingsError(f"{key} is missing or empty in .env")
    if value == PLACEHOLDER_PASSWORD or (value.startswith("<") and value.endswith(">")):
        raise SettingsError(f"{key} is still the .env.example placeholder; set a real value")
    return value


@dataclass(frozen=True)
class DroneSettings:
    """The room's ceiling, in metres above the drone's takeoff point, and the
    alert margin below it: the ceiling alert is on while the drone is closer
    to the ceiling than that (docs/data-schema.md, Drone altitude)."""

    ceiling_m: float
    alert_margin_m: float

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "DroneSettings":
        """Builds the settings from .env values. Raises SettingsError naming the
        key when the ceiling is not a positive number of metres, or the margin
        is not from 0 to below the ceiling."""
        ceiling_m = _metres(env, "CEILING_M")
        if ceiling_m <= 0:
            raise SettingsError(f"CEILING_M must be above 0 m, not {ceiling_m}")
        margin_m = _metres(env, "CEILING_ALERT_MARGIN_M")
        if not 0 <= margin_m < ceiling_m:
            raise SettingsError(
                f"CEILING_ALERT_MARGIN_M must be from 0 to below CEILING_M ({ceiling_m} m), "
                f"not {margin_m}"
            )
        return cls(ceiling_m=ceiling_m, alert_margin_m=margin_m)


def _metres(env: Mapping[str, str], key: str) -> float:
    """Returns the key's value as a finite number of metres."""
    text = _required(env, key)
    try:
        value = float(text)
    except ValueError as error:
        raise SettingsError(f"{key} must be a number of metres, not {text!r}") from error
    if not math.isfinite(value):
        raise SettingsError(f"{key} must be a number of metres, not {text!r}")
    return value


def server_key_path(env: Mapping[str, str], base_dir: Path) -> Path:
    """Returns SERVER_PRIVATE_KEY_PATH, taking a relative one from base_dir.
    The make-server-key command needs only this setting."""
    return _path(env, "SERVER_PRIVATE_KEY_PATH", base_dir)


def node_key_path(env: Mapping[str, str], base_dir: Path) -> Path:
    """Returns NODE_PUBLIC_KEY_PATH, taking a relative one from base_dir. The
    clear-tamper command needs it to refuse a node the server has no key for."""
    return _path(env, "NODE_PUBLIC_KEY_PATH", base_dir)


def _path(env: Mapping[str, str], key: str, base_dir: Path) -> Path:
    """Returns the key's value as a path, taking a relative one from base_dir."""
    path = Path(_required(env, key))
    return path if path.is_absolute() else base_dir / path


def _password(env: Mapping[str, str]) -> str:
    """Returns MQTT_PASSWORD, refusing one with a $. Docker Compose reads a $
    in .env as the start of a variable when it hands the password to the
    broker, so the broker would get a different password than the server."""
    value = _required(env, "MQTT_PASSWORD")
    if "$" in value:
        raise SettingsError("MQTT_PASSWORD contains a $; use letters and digits only")
    return value


def _port(env: Mapping[str, str]) -> int:
    """Returns MQTT_PORT as a number, refusing anything but a whole number from
    1 to 65535 in plain ASCII digits."""
    text = _required(env, "MQTT_PORT")
    if not (text.isascii() and text.isdecimal()) or not 1 <= int(text) <= 65535:
        raise SettingsError(f"MQTT_PORT must be a number from 1 to 65535, not {text!r}")
    return int(text)
