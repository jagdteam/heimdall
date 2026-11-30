"""Tests that the live drone feed hands each altitude to the server's
publisher for the drone laptop (docs/data-schema.md, Server to drone laptop):
one per accepted state while the drone flies, the same values it stores, and
even when InfluxDB could not take it. No broker or InfluxDB: the store is a
recorder and the node is the server's own memory of it."""

from heimdall_server.altitude import Altitude
from heimdall_server.checks import NodeKeys
from heimdall_server.drone_checks import DroneChecker
from heimdall_server.live_drone import DroneFeed
from heimdall_server.nodes import Nodes
from heimdall_server.settings import DroneSettings
from tests.fake_drone import FakeDrone
from tests.influxdb_setup import reading
from tests.test_live_drone import P0, START, Flight, Recorder


class Announcements:
    """Stands in for the server's publisher to the drone laptop: keeps every
    altitude handed to it as (drone, ts, altitude)."""

    def __init__(self) -> None:
        """Starts with nothing announced."""
        self.sent: list[tuple[str, int, Altitude]] = []

    def __call__(self, drone: str, ts: int, altitude: Altitude) -> None:
        """Keeps one announced altitude."""
        self.sent.append((drone, ts, altitude))


def flying_feed() -> tuple[Flight, Recorder, Announcements]:
    """A fake tello-01 sending into a feed with a 3 m ceiling and an ok node,
    which stores in a recorder and announces to Announcements."""
    drone = FakeDrone()
    nodes = Nodes()
    nodes.accepted(reading("node-01", seq=1, ts=START, p_hpa=P0))
    recorder = Recorder()
    announced = Announcements()
    feed = DroneFeed(
        DroneChecker(NodeKeys({"tello-01": drone.public_key})),
        DroneSettings(ceiling_m=3.0, alert_margin_m=0.5),
        lambda at: nodes.reference("node-01", at),
        recorder,
        announce=announced,
    )
    return Flight(feed, drone), recorder, announced


def test_nothing_is_announced_before_takeoff():
    """On the ground there is no altitude, so nothing goes to the laptop."""
    flight, _, announced = flying_feed()
    for _ in range(10):
        flight.send()
    assert announced.sent == []


def test_each_altitude_in_flight_is_announced_as_it_is_stored():
    """Each accepted state in flight announces one altitude, for its drone and
    the laptop's ts, with the same values stored as drone_altitude."""
    flight, recorder, announced = flying_feed()
    flight.take_off()
    flight.fly_for(3, baro_m=41.0)
    assert len(announced.sent) == 4
    assert [altitude for _, _, altitude in announced.sent] == recorder.altitudes
    assert {drone for drone, _, _ in announced.sent} == {"tello-01"}
    assert announced.sent[-1][1] == flight.now


def test_an_altitude_influxdb_could_not_take_is_still_announced():
    """With InfluxDB down, the laptop still gets the height: it is live, and
    the ceiling alert in it matters more than the stored copy."""
    flight, recorder, announced = flying_feed()
    flight.take_off()
    recorder.failing = True
    flight.fly_for(1, baro_m=41.0)
    assert recorder.altitudes == [announced.sent[0][2]]
    assert len(announced.sent) == 2
