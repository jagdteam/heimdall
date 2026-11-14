// MQTT over TLS to the broker, without blocking the loop task.
#include "mqtt_link.h"

#include <Arduino.h>
#include <mbedtls/x509.h>
#include <mqtt_client.h>
#include <string.h>

#include "broker_ca.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

static const char* kTopic = "heimdall/v1/node/node-01/reading";
static const char* kClientId = "node-01";

static esp_mqtt_client_handle_t client = nullptr;

// What the esp-mqtt task saw, read by poll() on the loop task under the spinlock.
struct Shared {
  bool connected = false;
  int publishedId = -1;  // PUBACK for this message id, -1 for none waiting
  int deletedId = -1;    // outbox dropped this message id, -1 for none waiting
  uint32_t errorCount = 0;
  int errorType = 0;
  int espErr = 0;
  int tlsErr = 0;
  int verifyFlags = 0;
  int refusedCode = 0;
};
static Shared shared;
static portMUX_TYPE sharedLock = portMUX_INITIALIZER_UNLOCKED;

// Runs on the esp-mqtt task: records the event and returns.
static void onEvent(void*, esp_event_base_t, int32_t eventId, void* eventData) {
  esp_mqtt_event_handle_t event = static_cast<esp_mqtt_event_handle_t>(eventData);
  portENTER_CRITICAL(&sharedLock);
  switch (eventId) {
    case MQTT_EVENT_CONNECTED:
      shared.connected = true;
      break;
    case MQTT_EVENT_DISCONNECTED:
      shared.connected = false;
      break;
    case MQTT_EVENT_PUBLISHED:
      shared.publishedId = event->msg_id;
      break;
    case MQTT_EVENT_DELETED:
      shared.deletedId = event->msg_id;
      break;
    case MQTT_EVENT_ERROR:
      if (event->error_handle != nullptr) {
        shared.errorCount++;
        shared.errorType = event->error_handle->error_type;
        shared.espErr = event->error_handle->esp_tls_last_esp_err;
        shared.tlsErr = event->error_handle->esp_tls_stack_err;
        shared.verifyFlags = event->error_handle->esp_tls_cert_verify_flags;
        shared.refusedCode = event->error_handle->connect_return_code;
      }
      break;
    default:
      break;
  }
  portEXIT_CRITICAL(&sharedLock);
}

void MqttLink::begin() {
#if !BROKER_CA_PRESENT
  Serial.println("ERROR: no broker CA (infra/certs/ca.crt missing at build time); MQTT stays off");
  return;
#endif
  if (strchr(MQTT_HOST, '<') != nullptr) {
    Serial.println("ERROR: MQTT_HOST in include/secrets.h is still the placeholder; MQTT stays off");
    return;
  }
  esp_mqtt_client_config_t config = {};
  // Host, port and transport, not a mqtts:// URI: esp-mqtt's URI parser refuses a host name
  // with an underscore, such as a Windows laptop's <pc-name>.local.
  config.host = MQTT_HOST;
  config.port = MQTT_PORT;
  config.transport = MQTT_TRANSPORT_OVER_SSL;
  config.cert_pem = kBrokerCaPem;  // the broker must chain to our CA and name MQTT_HOST
  config.client_id = kClientId;
  config.username = MQTT_USERNAME;
  config.password = MQTT_PASSWORD;
  config.keepalive = 30;  // seconds; esp-mqtt's default 120 s would notice a dead link late
  config.reconnect_timeout_ms = 5000;
  config.network_timeout_ms = 10000;
  client = esp_mqtt_client_init(&config);
  if (client == nullptr) {
    Serial.println("ERROR: could not create the MQTT client; MQTT stays off");
    return;
  }
  esp_mqtt_client_register_event(client, static_cast<esp_mqtt_event_id_t>(ESP_EVENT_ANY_ID),
                                 onEvent, nullptr);
  enabled_ = true;
}

// Prints one broker error in plain words, adding what the certificate check found.
static void printError(const Shared& s) {
  if (s.errorType == MQTT_ERROR_TYPE_CONNECTION_REFUSED) {
    Serial.printf("ERROR: broker refused the login (code %d); check MQTT_USERNAME and MQTT_PASSWORD\n",
                  s.refusedCode);
    return;
  }
  // esp-tls hands over mbedtls's error code as a positive number (the bench showed 0x2700 for
  // mbedtls's -0x2700); print its size with the minus sign mbedtls uses, whichever sign it has.
  int tls = s.tlsErr < 0 ? -s.tlsErr : s.tlsErr;
  Serial.printf("ERROR: broker connection failed (esp 0x%x, tls -0x%x, cert flags 0x%x)\n",
                s.espErr, tls, s.verifyFlags);
  if (s.verifyFlags & MBEDTLS_X509_BADCERT_NOT_TRUSTED) {
    Serial.println("ERROR: the broker's certificate is not signed by our CA");
  }
  if (s.verifyFlags & MBEDTLS_X509_BADCERT_CN_MISMATCH) {
    Serial.printf("ERROR: the broker's certificate does not name %s as a DNS name\n", MQTT_HOST);
  }
  if (s.verifyFlags & MBEDTLS_X509_BADCERT_EXPIRED) {
    Serial.println("ERROR: the broker's certificate has expired");
  }
}

void MqttLink::poll(bool wifiUp, uint32_t nowMs) {
  if (!enabled_) {
    return;
  }
  if (!started_ && wifiUp) {
    esp_mqtt_client_start(client);  // returns at once; connects on the esp-mqtt task
    started_ = true;
  }
  static uint32_t errorCountSeen = 0;
  static int lastErrorKey[4] = {0, 0, 0, 0};
  portENTER_CRITICAL(&sharedLock);
  Shared s = shared;
  shared.publishedId = -1;
  shared.deletedId = -1;
  portEXIT_CRITICAL(&sharedLock);

  if (s.connected != connectedPrinted_) {
    connectedPrinted_ = s.connected;
    Serial.println(s.connected ? "MQTT: connected" : "MQTT: lost");
    if (s.connected) {
      memset(lastErrorKey, 0, sizeof(lastErrorKey));  // the same error after a recovery prints again
    }
  }
  if (s.errorCount != errorCountSeen) {
    errorCountSeen = s.errorCount;
    int key[4] = {s.errorType, s.espErr, s.tlsErr, s.verifyFlags ^ (s.refusedCode << 16)};
    if (memcmp(key, lastErrorKey, sizeof(key)) != 0) {  // print each distinct error once
      memcpy(lastErrorKey, key, sizeof(key));
      printError(s);
    }
  }
  if (s.publishedId >= 0 && inFlight_.acked(s.publishedId)) {
    Serial.printf("PUBACK: msg=%d\n", s.publishedId);
  }
  if (s.deletedId >= 0 && inFlight_.dropped(s.deletedId)) {
    Serial.printf("WARNING: msg=%d dropped from the outbox without a PUBACK\n", s.deletedId);
  }
  if (inFlight_.timedOut(nowMs)) {
    Serial.printf("WARNING: no PUBACK within %lu ms; slot freed\n", (unsigned long)kInFlightTimeoutMs);
  }
}

bool MqttLink::connected() const { return connectedPrinted_; }

bool MqttLink::busy() const { return inFlight_.busy(); }

int MqttLink::publish(const char* body, uint32_t nowMs) {
  if (!enabled_) {
    return -1;
  }
  // enqueue, not publish: the bytes go out on the esp-mqtt task, so this never waits on the network.
  int id = esp_mqtt_client_enqueue(client, kTopic, body, strlen(body), 1, 0, true);
  if (id >= 0) {
    inFlight_.start(id, nowMs);
  }
  return id;
}
