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
  scheduleRetry(millis());  // if the first join fails, the first retry comes 1 s from now
  configTime(0, 0, "pool.ntp.org", "time.google.com");
}

// Plans the next rejoin and says when it is. The wait starts at 1 s, doubles after each retry
// (1, 2, 4, 8, 16, 32 s) and stops growing at 60 s.
void NetLink::scheduleRetry(uint32_t now) {
  nextRetryMs_ = now + retryDelayS_ * 1000UL;
  Serial.printf("WIFI: retry in %lu s\n", (unsigned long)retryDelayS_);
  retryDelayS_ = retryDelayS_ * 2 > kMaxRetryS ? kMaxRetryS : retryDelayS_ * 2;
}

void NetLink::poll() {
  bool up = WiFi.status() == WL_CONNECTED;
  if (up != wifiUp_) {
    wifiUp_ = up;
    if (up) {
      Serial.printf("WIFI: connected %s\n", WiFi.localIP().toString().c_str());
      reasonPrinted_ = 0;
      retryDelayS_ = 1;  // connected: the next drop starts again at 1 s
    } else {
      Serial.println("WIFI: lost");
      retryDelayS_ = 1;
      scheduleRetry(millis());
    }
  }
  uint8_t reason = lastReason;
  if (!up && reason != 0 && reason != reasonPrinted_) {
    reasonPrinted_ = reason;
    Serial.printf("WARNING: Wi-Fi join failed, reason %u\n", reason);
  }
  uint32_t now = millis();
  if (!up && (int32_t)(now - nextRetryMs_) >= 0) {
    WiFi.reconnect();  // returns at once; same network and password
    scheduleRetry(now);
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
