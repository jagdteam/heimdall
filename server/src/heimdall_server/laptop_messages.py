"""The two signed messages the server sends the drone laptop
(docs/data-schema.md, Server to drone laptop): each node's state every 5 s,
and the drone's altitude for each accepted drone state while it flies.

Both are signed with the server's key, the one that signs the node's acks,
which the laptop checks against keys/server.pub. Anyone with a broker login
could otherwise send the laptop a false height, or an ok that hides a tamper.
The laptop shows what they say and works out nothing of its own (decision
0008 in the team brain).
"""

import json

from heimdall_server.acks import AckSigner
from heimdall_server.altitude import Altitude
from heimdall_server.state import NodeState

# The topics, one per node and one per drone; only the server may publish
# there (infra/mosquitto/acl).
NODE_STATE_TOPIC = "heimdall/v1/node/{node}/state"
ALTITUDE_TOPIC = "heimdall/v1/drone/{drone}/altitude"

# Seconds and metres are sent to the millisecond and the millimetre.
DECIMALS = 3


def compact(fields: dict) -> bytes:
    """The fields as compact JSON, in the order given, as every signed body is."""
    return json.dumps(fields, separators=(",", ":")).encode("ascii")


def node_state_body(node: str, ts: int, state: NodeState, age_s: float | None) -> bytes:
    """The node state body: the node's state worked out at ts by the server's
    clock, and the age of its newest accepted reading then, to the
    millisecond, or null with no reading since its reset."""
    age = None if age_s is None else round(age_s, DECIMALS)
    return compact({"v": 1, "node": node, "ts": ts, "state": state.value, "age_s": age})


def altitude_body(drone: str, ts: int, altitude: Altitude) -> bytes:
    """The drone altitude body for the drone state stamped ts by the laptop:
    the same values as its drone_altitude point, heights to the millimetre.
    ceiling_alert was judged on the unrounded margin, so it is sent as it is."""
    return compact(
        {
            "v": 1,
            "drone": drone,
            "ts": ts,
            # float() so a whole height is still written with a decimal point.
            "alt_m": round(float(altitude.alt_m), DECIMALS),
            "corrected": altitude.corrected,
            "ceiling_margin_m": round(float(altitude.ceiling_margin_m), DECIMALS),
            "ceiling_alert": altitude.ceiling_alert,
        }
    )


class LaptopMessages:
    """Builds the server's signed messages to the drone laptop, each with the
    topic to publish it on."""

    def __init__(self, signer: AckSigner) -> None:
        """Signs with the server's key, held by the ack signer."""
        self._signer = signer

    def node_state(
        self, node: str, ts: int, state: NodeState, age_s: float | None
    ) -> tuple[str, str]:
        """The topic and signed message for one node's state at ts."""
        topic = NODE_STATE_TOPIC.format(node=node)
        return topic, self._signer.sign(node_state_body(node, ts, state, age_s))

    def altitude(self, drone: str, ts: int, altitude: Altitude) -> tuple[str, str]:
        """The topic and signed message for one drone altitude at ts."""
        topic = ALTITUDE_TOPIC.format(drone=drone)
        return topic, self._signer.sign(altitude_body(drone, ts, altitude))
