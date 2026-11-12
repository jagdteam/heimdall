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

void NetLink::begin() {
#ifdef SECRETS_PLACEHOLDER
  Serial.println("WARNING: include/secrets.h missing; using placeholder Wi-Fi, will not connect");
#endif
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);  // returns at once; the link comes up in the background
  configTime(0, 0, "pool.ntp.org", "time.google.com");
}

void NetLink::poll() {
  bool up = WiFi.status() == WL_CONNECTED;
  if (up != wifiUp_) {
    wifiUp_ = up;
    if (up) {
      Serial.printf("WIFI: connected %s\n", WiFi.localIP().toString().c_str());
    } else {
      Serial.println("WIFI: lost");
    }
  }
  if (!clockSet_ && time(nullptr) >= kClockSetEpoch) {
    clockSet_ = true;
    Serial.println("TIME: set");
  }
}

bool NetLink::clockSet() const { return clockSet_; }

uint64_t NetLink::nowEpochMs() const {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return (uint64_t)tv.tv_sec * 1000ULL + (uint64_t)(tv.tv_usec / 1000);
}
