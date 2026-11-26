"""Reads the points the gap report needs for one node back from InfluxDB, with
the server's own token: its readings, node_state points, rejects, and resets."""

from datetime import datetime

from influxdb_client import InfluxDBClient

from heimdall_server.gaps import Event, NodeData, Report, Sample, build_report
from heimdall_server.settings import InfluxSettings
from heimdall_server.store import (
    EPOCH,
    ONE_MS,
    TIMEOUT_MS,
    StoreError,
    describe,
    flux_string,
)

# The points of one node in the range. InfluxDB OSS takes no query parameters,
# so values go in as Flux string literals made by flux_string().
NODE_FLUX = """
from(bucket: {bucket})
  |> range(start: time(v: {start}), stop: time(v: {stop}))
  |> filter(fn: (r) => r.node == {node})
"""
READINGS_FLUX = (
    NODE_FLUX
    + """
  |> filter(fn: (r) => r._measurement == "node_reading")
  |> filter(fn: (r) => r._field == "boot" or r._field == "seq")
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> group()
  |> sort(columns: ["_time"])
"""
)
STATES_FLUX = (
    NODE_FLUX
    + """
  |> filter(fn: (r) => r._measurement == "node_state" and r._field == "state")
  |> group()
"""
)
REJECTS_FLUX = (
    NODE_FLUX
    + """
  |> filter(fn: (r) => r._measurement == "node_reject" and r._field == "count")
  |> group()
"""
)
RESETS_FLUX = (
    NODE_FLUX
    + """
  |> filter(fn: (r) => r._measurement == "node_reset" and r._field == "reason")
  |> group()
"""
)


def to_ms(when: datetime) -> int:
    """A time as UTC milliseconds since the epoch, cut down to the millisecond."""
    return (when - EPOCH) // ONE_MS


def read_node_data(settings: InfluxSettings, node: str, start_ms: int, end_ms: int) -> NodeData:
    """Reads the node's readings, node_state points, rejects, and resets from
    start_ms up to but not including end_ms back from InfluxDB, oldest first.
    Raises StoreError, naming what it was reading, when InfluxDB cannot be reached."""
    quoted = {
        "bucket": flux_string(settings.bucket),
        "node": flux_string(node),
        "start": flux_string((EPOCH + start_ms * ONE_MS).isoformat()),
        "stop": flux_string((EPOCH + end_ms * ONE_MS).isoformat()),
    }

    def query(client: InfluxDBClient, flux: str, what: str) -> list:
        """Runs one query and returns its records, raising StoreError naming what it was reading."""
        try:
            tables = client.query_api().query(flux.format(**quoted))
        except Exception as error:
            raise StoreError(
                f"could not read {what} from InfluxDB at {settings.url}: {describe(error)}"
            ) from error
        return [record for table in tables for record in table.records]

    with InfluxDBClient(
        url=settings.url, token=settings.token, org=settings.org, timeout=TIMEOUT_MS
    ) as client:
        readings = query(client, READINGS_FLUX, f"the node_reading points of {node}")
        states = query(client, STATES_FLUX, f"the node_state points of {node}")
        rejects = query(client, REJECTS_FLUX, f"the node_reject points of {node}")
        resets = query(client, RESETS_FLUX, f"the node_reset points of {node}")
    return NodeData(
        readings=[Sample(to_ms(r.get_time()), r["boot"], r["seq"]) for r in readings],
        states=[to_ms(record.get_time()) for record in states],
        rejects=[
            Event(to_ms(r.get_time()), r.values["reason"], int(r.get_value())) for r in rejects
        ],
        resets=[Event(to_ms(record.get_time()), record.get_value()) for record in resets],
    )


def read_report(settings: InfluxSettings, node: str, start_ms: int, end_ms: int) -> Report:
    """The gap report for the node over the range, from the points read back
    from InfluxDB. Raises StoreError when InfluxDB cannot be reached."""
    return build_report(node, start_ms, end_ms, read_node_data(settings, node, start_ms, end_ms))
