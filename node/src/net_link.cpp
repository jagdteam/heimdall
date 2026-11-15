// Wi-Fi and SNTP, non-blocking.
#include "net_link.h"

#include <Arduino.h>
#include <WiFi.h>
#include <sys/time.h>
#include <time.h>

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#define SECRETS_PLACEHOLDER 1
#endif

static const time_t kClockSetEpoch = 1767225600;  // 2026-01-01 UTC; earlier means not set yet

// Set on the Wi-Fi event task, read in poll() on the loop task. A byte write is atomic on the ESP32.
static volatile uint8_t lastReason = 0;

void NetLink::begin() {
#ifdef SECRETS_PLACEHOLDER
  Serial.println("WARNING: include/secrets.h missing; using placeholder Wi-Fi, will not connect");
#endif
  WiFi.onEvent([](WiFiEvent_t, WiFiEventInfo_t info) { lastReason = info.wifi_sta_disconnected.reason; },
               ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);  // the core gives up after some failure reasons; poll() retries instead
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);  // returns at once; the link comes up in the background
  joinStartMs_ = millis();
  configTime(0, 0, "pool.ntp.org", "time.google.com");
}

void NetLink::poll() {
  bool up = WiFi.status() == WL_CONNECTED;
  if (up != wifiUp_) {
    wifiUp_ = up;
    if (up) {
      Serial.printf("WIFI: connected %s\n", WiFi.localIP().toString().c_str());
      reasonPrinted_ = 0;
    } else {
      Serial.println("WIFI: lost");
      WiFi.reconnect();  // returns at once
      joinStartMs_ = millis();
    }
  }
  uint8_t reason = lastReason;
  if (!up && reason != 0 && reason != reasonPrinted_) {
    reasonPrinted_ = reason;
    Serial.printf("WARNING: Wi-Fi join failed, reason %u\n", reason);
  }
  if (!up && millis() - joinStartMs_ >= kRetryMs) {
    WiFi.reconnect();  // returns at once; same network and password
    joinStartMs_ = millis();
  }
  if (!clockSet_ && time(nullptr) >= kClockSetEpoch) {
    clockSet_ = true;
    Serial.println("TIME: set");
  }
}

bool NetLink::wifiUp() const { return wifiUp_; }

bool NetLink::clockSet() const { return clockSet_; }

uint64_t NetLink::nowEpochMs() const {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return (uint64_t)tv.tv_sec * 1000ULL + (uint64_t)(tv.tv_usec / 1000);
}
