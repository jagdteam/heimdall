"""The server's settings: where the MQTT broker is and how to log in to it,
read from .env at the repo root (.env.example lists every key)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

# The password placeholder in .env.example; a server must never run with it.
# Ruff's S105 reads this as a hardcoded password; it is the known placeholder that is refused.
PLACEHOLDER_PASSWORD = "change-me"  # noqa: S105


class SettingsError(ValueError):
    """A setting is missing, still a .env.example placeholder, or not a valid value."""


@dataclass(frozen=True)
class Settings:
    """Where the broker is, the server's login, and the CA that signed the
    broker's certificate. The password is left out of repr, so printing or
    logging the settings never shows it."""

    mqtt_host: str
    mqtt_port: int
    mqtt_username: str
    mqtt_password: str = field(repr=False)
    ca_file: Path

    @classmethod
    def from_env(cls, env: Mapping[str, str], base_dir: Path) -> "Settings":
        """Builds the settings from .env values. A relative MQTT_CA_FILE is taken
        from base_dir, the .env file's folder. Raises SettingsError naming the
        first key that is missing, empty, or still a placeholder."""
        ca_file = Path(_required(env, "MQTT_CA_FILE"))
        return cls(
            mqtt_host=_required(env, "MQTT_HOST"),
            mqtt_port=_port(env),
            mqtt_username=_required(env, "MQTT_USERNAME"),
            mqtt_password=_required(env, "MQTT_PASSWORD"),
            ca_file=ca_file if ca_file.is_absolute() else base_dir / ca_file,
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


def _port(env: Mapping[str, str]) -> int:
    """Returns MQTT_PORT as a number, refusing anything but a whole number from 1 to 65535."""
    text = _required(env, "MQTT_PORT")
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise SettingsError(f"MQTT_PORT must be a number from 1 to 65535, not {text!r}")
    return int(text)
