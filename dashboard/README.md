# dashboard

Grafana dashboards, saved as JSON exports so they are versioned in git. Grafana runs in Docker from `infra/`, next to InfluxDB, so InfluxDB is never exposed to the internet.

At every start Grafana loads, with no clicking:

- `provisioning/datasources/influxdb.yml`: the InfluxDB data source, uid `heimdall-influxdb`, which reads with Grafana's own read-only InfluxDB login.
- `provisioning/dashboards/heimdall.yml`: every dashboard JSON file in this folder.
- `provisioning/alerting/ceiling.yml`: the ceiling alert.

Grafana cannot save over or delete these dashboards, so the files here stay the only copy. To change one, edit it in Grafana, export its JSON, and save the file here.

## The Heimdall dashboard

`heimdall.json`, at `http://localhost:3000/d/heimdall` on the machine running `infra/`. It refreshes every 5 s and shows the last hour.

| Panel | Shows | From (`docs/data-schema.md`) |
|---|---|---|
| Reference pressure | The node's newest pressure, in hPa. Blank ("No reading") once no reading has arrived for 15 s, when the server calls the node stale. | `node_reading.p_hpa` |
| Node state | The server's state for the node: REF OK (green), Unarmed (blue), Stale (orange), Tamper or Rejecting (red). "No state" (orange) once the server has written none for 15 s. | `node_state.state` |
| Reference pressure history | Every reading. The line breaks wherever readings stop for more than 15 s, so a stopped node shows as a gap, never a flat line. | `node_reading.p_hpa` |
| Temperature history | Every reading's temperature, in °C. Breaks at a gap like the pressure history. | `node_reading.temp_c` |
| Tilt history | The angle between gravity now and at arming, in degrees. No line while the node is not armed. | `node_reading.tilt_deg` |
| Uptime | Hours since the node last booted. A drop to zero is a reboot; a break in the line is a gap with no readings. | `node_reading.up_ms` |
| Reboots | How many times the node rebooted in the time shown: its highest boot number minus its lowest. | `node_reading.boot` |
| Readings accepted and rejected | Readings accepted each minute (green), with the messages the server dropped stacked on top, one series per reason (red). A minute with nothing accepted shows as zero, so an outage is never hidden. The legend totals each series over the time shown. | `node_reading`, `node_reject.reason` |
| Node state history | The server's state over time, in the same colors as Node state. A blank stretch means the server wrote no state for more than 15 s. | `node_state.state` |
| Drone altitude vs ceiling | The server's drone altitude, and the ceiling as a dashed red line. A height the server could not correct with the node's reference, its fallback to the drone's own height, is drawn over in thick orange as "Not corrected", so it never passes for a corrected one. The ceiling alert's state shows by the title. | `drone_altitude.alt_m`, plus `ceiling_margin_m` for the ceiling and `corrected` for the orange line |

The ceiling alert, "Drone near the ceiling", fires when the server has flagged a drone inside the ceiling's alert margin (`ceiling_alert` true) in the last 15 s, checked every 10 s. Looking back further than the time between checks means a single flag that reaches InfluxDB a moment late is never missed. The margin lives in the server alone, so Grafana and the server can never disagree on it. No drone data is not an alert. It shows on the altitude panel and in Grafana's alert list; it sends no email or message. The panel draws the ceiling as `alt_m + ceiling_margin_m`, since `ceiling_margin_m` is the room left above the drone.

## Import into another Grafana

Only needed outside `infra/`, which loads everything by itself. Make an InfluxDB data source (InfluxQL, database `heimdall`) with uid `heimdall-influxdb`, since the panels name it by that uid. Then in Grafana open Dashboards, New, Import, upload `heimdall.json`, and save. The ceiling alert is not part of the import; make it from `provisioning/alerting/ceiling.yml` by hand.

## Filled in by step

- Step 5: this dashboard, with one live value, one history graph, and drone altitude against the ceiling (part of the vertical slice).
- Step 6: the panels for the 72 h run (temperature, tilt, uptime, reboots, accepted and rejected readings, and state history), with every gap in the data visible. To see the whole run, set the time range to the run's start and end; the saved export of that view comes after the run.
