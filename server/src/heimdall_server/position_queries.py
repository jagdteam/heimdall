"""The Flux queries Store.position reads a node back with at start, so a
restarted server goes on where it left off: no replay reopens, and the node's
state is what it was (docs/data-schema.md, Server checks and Node state).

InfluxDB OSS takes no query parameters, so values go in as Flux string
literals made by store.flux_string(), which no value can break out of.
"""

# Where every read-back stops. Flux stops at now by default, which would miss
# a reading stamped ahead of the server's clock; the server accepts those up
# to 60 s ahead (docs/data-schema.md, Server checks, rule 7).
FAR_FUTURE = 'time(v: "2100-01-01T00:00:00Z")'

# The newest node_reset point for a node, if it has one.
LATEST_RESET_FLUX = """
from(bucket: {bucket})
  |> range(start: 0, stop: {far_future})
  |> filter(fn: (r) => r._measurement == "node_reset" and r.node == {node})
  |> filter(fn: (r) => r._field == "reason")
  |> group()
  |> last()
"""

# The time, boot, and seq of the node's reading with the highest (boot, seq)
# from start on: boot first, then seq, the order the server accepts them in,
# so it is both the last accepted and the newest. Not the newest by time,
# since a node's clock can jump back while its counters only go up. Only boot
# and seq are pivoted, as every reading since the latest reset (about 500k
# over 30 days) is sorted; READING_AT_FLUX then fetches that one reading whole.
LATEST_POSITION_FLUX = """
from(bucket: {bucket})
  |> range(start: time(v: {start}), stop: {far_future})
  |> filter(fn: (r) => r._measurement == "node_reading" and r.node == {node})
  |> filter(fn: (r) => r._field == "boot" or r._field == "seq")
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> group()
  |> sort(columns: ["boot", "seq"], desc: true)
  |> limit(n: 1)
"""

# The node's reading with the given boot and seq, with every field, from its
# millisecond: start to stop is that one millisecond, as a datetime holds no
# nanoseconds, and boot and seq pick it from any other reading stored in it.
# They go in as the integers LATEST_POSITION_FLUX gave back, checked as such.
READING_AT_FLUX = """
from(bucket: {bucket})
  |> range(start: time(v: {start}), stop: time(v: {stop}))
  |> filter(fn: (r) => r._measurement == "node_reading" and r.node == {node})
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> filter(fn: (r) => r.boot == {boot} and r.seq == {seq})
"""

# The node's newest node_reject point that counts toward rejecting, from
# start on: any reason but duplicate, a normal resend after QoS 1. A drop
# before the latest reset belongs to the board before the erase. Each reason
# is its own series, so the newest of each is taken, then the newest of those.
LATEST_DROP_FLUX = """
from(bucket: {bucket})
  |> range(start: time(v: {start}), stop: {far_future})
  |> filter(fn: (r) => r._measurement == "node_reject" and r.node == {node})
  |> filter(fn: (r) => r._field == "count" and r.reason != "duplicate")
  |> last()
  |> group()
  |> sort(columns: ["_time"])
  |> last()
"""

# The newest node_tamper_clear point for a node, if it has one: when an
# operator last cleared its held tamper (ADR 0006).
LATEST_TAMPER_CLEAR_FLUX = """
from(bucket: {bucket})
  |> range(start: 0, stop: {far_future})
  |> filter(fn: (r) => r._measurement == "node_tamper_clear" and r.node == {node})
  |> filter(fn: (r) => r._field == "reason")
  |> group()
  |> last()
"""

# The node's first reading that says tamper from start on, the newest clear:
# it holds the node tamper until the next clear (ADR 0006). By time, since the
# clear is a time; and not only after the node's latest node_reset, since a
# flash erase does not clear the hold.
FIRST_TAMPER_FLUX = """
from(bucket: {bucket})
  |> range(start: time(v: {start}), stop: {far_future})
  |> filter(fn: (r) => r._measurement == "node_reading" and r.node == {node})
  |> filter(fn: (r) => r._field == "tamper" and r._value == true)
  |> group()
  |> sort(columns: ["_time"])
  |> first()
"""
