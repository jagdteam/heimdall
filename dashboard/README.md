# dashboard

Grafana dashboards, saved as JSON exports so they are versioned in git. Grafana runs in Docker from `infra/`, next to InfluxDB, so InfluxDB is never exposed to the internet.

At every start Grafana loads, with no clicking:

- `provisioning/datasources/influxdb.yml`: the InfluxDB data source, uid `heimdall-influxdb`, which reads with Grafana's own read-only InfluxDB login.
- `provisioning/dashboards/heimdall.yml`: every dashboard JSON file in this folder.
- `provisioning/alerting/ceiling.yml`: the ceiling alert.

Grafana cannot save over or delete these dashboards, so the files here stay the only copy. To change one, edit it in Grafana, export its JSON, and save the file here.

## The Heimdall dashboard

`heimdall.json`, at `http://localhost:3000/d/heimdall` on the machine running `infra/`. It refreshes every 5 s and shows the last hour. It has three sections: Live now, 72 h run, and Drone (ungraded demo).

| Panel | Shows | From (`docs/data-schema.md`) |
|---|---|---|
| **Live now** | | |
| System | The path a reading takes: node, broker, server, InfluxDB, Grafana, and the drone below the server, each box colored from what was written in the last 15 s, with its live value inside, or "No reading", "No state", or "No drone data" and the like when nothing was written. The broker and InfluxDB report no health of their own, so they are judged from evidence: readings arriving, and the server's state writes landing. | `node_reading`, `node_state`, `drone_altitude` |
| Reference pressure | The node's newest pressure, in hPa. Blank ("No reading") once no reading has arrived for 15 s, when the server calls the node stale. | `node_reading.p_hpa` |
| Node state | The server's state for the node: REF OK (green), Unarmed (blue), Stale (orange), Tamper or Rejecting (red). "No state" (orange) once the server has written none for 15 s. | `node_state.state` |
| Last reading age | How old the newest reading was at the server's last state write: green under 15 s, orange under 60 s, red above. | `node_state.age_s` |
| Signatures verified | Accepted readings as a percentage of accepted plus rejected messages in the time shown, leaving out duplicate resends. 100 % means nothing was dropped. "No rejects" while there is nothing rejected to count. | `node_reading.seq`, `node_reject.count` |
| **72 h run** | | |
| Readings received | Readings as a percentage of one every 5 s between the first and last reading in the time shown, so a node that was off before the first or after the last is not counted (Readings per hour shows that). | `node_reading.seq` |
| Reboots | How many times the node rebooted in the time shown: its highest boot number minus its lowest. | `node_reading.boot` |
| Rejected messages | Messages the server dropped in the time shown, every reason except `duplicate` (a QoS 1 resend of a reading already stored). Green at 0. | `node_reject.count` |
| Reference pressure history | Every reading. The line breaks wherever readings stop for more than 15 s, so a stopped node shows as a gap, never a flat line. | `node_reading.p_hpa` |
| Reference drift as height error | The change in mean pressure each 10 min as the height error a drone would get from a stale reference, at 8.43 m per hPa near sea level. Positive means the drone would read too high. | `node_reading.p_hpa` |
| Data freshness | The age of the newest reading at each state write, with a dashed line at 15 s, where the server calls the node stale. Breaks at a gap. | `node_state.age_s` |
| Temperature history | Every reading's temperature, in °C. Breaks at a gap like the pressure history. | `node_reading.temp_c` |
| Tilt history | The angle between gravity now and at arming, in degrees. No line while the node is not armed. | `node_reading.tilt_deg` |
| Uptime | Hours since the node last booted. A drop to zero is a reboot; a break in the line is a gap with no readings. | `node_reading.up_ms` |
| Readings per hour | Readings in each hour, with a dashed line at the 720 a node sending every 5 s makes. The first and last hour shown are partial. | `node_reading.seq` |
| Readings accepted and rejected | Readings accepted each minute (green), with the messages the server dropped stacked on top, one series per reason (red). A minute with nothing accepted shows as zero, so an outage is never hidden. The legend totals each series over the time shown. | `node_reading`, `node_reject.reason` |
| Node state history | The server's state over time, in the same colors as Node state. A blank stretch means the server wrote no state for more than 15 s. | `node_state.state` |
| **Drone (ungraded demo)** | | |
| Drone altitude vs ceiling | The server's drone altitude, and the ceiling as a dashed red line. A height the server could not correct with the node's reference, its fallback to the drone's own height, is drawn over in thick orange as "Not corrected", so it never passes for a corrected one. The ceiling alert's state shows by the title. | `drone_altitude.alt_m`, plus `ceiling_margin_m` for the ceiling and `corrected` for the orange line |
| Drone heights compared | The Tello's barometer, its own height, its downward distance sensor, and the server's corrected height, in meters, on one chart. | `drone_state.baro_m`, `h_cm`, `tof_cm`, `drone_altitude.alt_m` |
| Drone battery | The Tello's newest charge, with its history behind it: orange under 40 %, red under 20 %. | `drone_state.bat_pct` |

Three marks run through every graph: Reboots (the boot number went up), Resets (an operator reset, with its reason), and Ceiling alerts (the server flagged the drone inside the margin).

The ceiling alert, "Drone near the ceiling", fires when the server has flagged a drone inside the ceiling's alert margin (`ceiling_alert` true) in the last 15 s, checked every 10 s. Looking back further than the time between checks means a single flag that reaches InfluxDB a moment late is never missed. The margin lives in the server alone, so Grafana and the server can never disagree on it. No drone data is not an alert. It shows on the altitude panel and in Grafana's alert list; it sends no email or message. The panel draws the ceiling as `alt_m + ceiling_margin_m`, since `ceiling_margin_m` is the room left above the drone.

## Import into another Grafana

Only needed outside `infra/`, which loads everything by itself. Make an InfluxDB data source (InfluxQL, database `heimdall`) with uid `heimdall-influxdb`, since the panels name it by that uid. Then in Grafana open Dashboards, New, Import, upload `heimdall.json`, and save. The ceiling alert is not part of the import; make it from `provisioning/alerting/ceiling.yml` by hand.

## Filled in by step

- Step 5: this dashboard, with one live value, one history graph, and drone altitude against the ceiling (part of the vertical slice).
- Step 6: the panels for the 72 h run (temperature, tilt, uptime, reboots, accepted and rejected readings, and state history), with every gap in the data visible. To see the whole run, set the time range to the run's start and end; the saved export of that view comes after the run.
