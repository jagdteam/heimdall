# dashboard

Grafana dashboards, saved as JSON exports so they are versioned in git. Grafana runs in Docker from `infra/`, next to InfluxDB, so InfluxDB is never exposed to the internet.

At every start Grafana loads, with no clicking:

- `provisioning/datasources/influxdb.yml`: the InfluxDB data source, uid `heimdall-influxdb`, which reads with Grafana's own read-only InfluxDB login.
- `provisioning/dashboards/heimdall.yml`: every dashboard JSON file in this folder.

Grafana cannot save over or delete these dashboards, so the files here stay the only copy. To change one, edit it in Grafana, export its JSON, and save the file here.

Filled in by step:

- Step 5: the first dashboard, with one live value, one history graph, and drone altitude against the ceiling (part of the vertical slice).
- Step 6: the 72 h run's full history, with every gap in the data visible.

Panels planned beyond those: reference pressure, temperature, tilt, signature OK rate, uptime and reboots, and node state.
