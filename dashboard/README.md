# dashboard

Grafana dashboards, saved as JSON exports so they are versioned in git and can be imported again. Grafana runs in Docker from `infra/` or on the Grafana Cloud free tier; the plan has not picked one yet.

Filled in by step:

- Step 5: the first export, with one live value and one history graph (part of the vertical slice).
- Step 6: the 72 h run's full history, with every gap in the data visible.

Panels planned beyond those: reference pressure, temperature, tilt, signature OK rate, uptime and reboots, node state, and drone altitude against the ceiling.

Import instructions: added in step 5.
