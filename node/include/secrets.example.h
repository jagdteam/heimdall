// Template for the node's Wi-Fi and MQTT credentials.
// Copy this file to secrets.h in this folder and put the real values there.
// secrets.h is gitignored; never commit it.
// The broker's CA certificate is public, so it does not go here; step 3 puts it
// in a normal header.

// Include guard named for secrets.h, the copy the firmware actually includes.
#ifndef SECRETS_H
#define SECRETS_H

// Name (SSID) of the Wi-Fi network the node joins.
#define WIFI_SSID "<your-wifi-ssid>"

// Password for that Wi-Fi network.
#define WIFI_PASSWORD "change-me"

// Hostname of the MQTT broker the node publishes to: the machine running Mosquitto
// from infra/, as the node reaches it on its Wi-Fi network.
#define MQTT_HOST "<your-broker-hostname>"

// Broker port. 8883 is MQTT over TLS; the plaintext port 1883 is not used.
#define MQTT_PORT 8883

// Broker username for this node. Always node-01 for the first node: the broker in infra/ only
// has a login by that name, and its topic rules let it publish only node-01's readings.
#define MQTT_USERNAME "node-01"

// Password for that broker username, set when the broker user is created.
#define MQTT_PASSWORD "change-me"

#endif  // SECRETS_H
