// Wi-Fi and the clock (SNTP) for the node, started without waiting so the tamper loop never stalls.
#ifndef NET_LINK_H
#define NET_LINK_H

#include <stdint.h>

// Joins Wi-Fi in the background and keeps the clock set from the network. Every call returns
// at once; none of them waits for the network.
class NetLink {
 public:
  // Starts Wi-Fi (station mode) and SNTP. Warns when the placeholder secrets are used.
  void begin();

  // Prints "WIFI: connected <ip>" or "WIFI: lost" once per change, "WARNING: Wi-Fi join failed,
  // reason <n>" when the failure reason changes, and "TIME: set" the first time the clock reads
  // 2026-01-01 or later. Rejoins 1 s after the link drops, then waits 2, 4, 8, 16, 32 and at
  // most 60 s between tries while it stays down; a successful join resets the wait to 1 s. Each
  // try prints "WIFI: retry in <s> s" when it is scheduled. The core's own auto reconnect is off because it gives up after some failure
  // reasons. Cheap; call it every loop pass.
  void poll();

  // True while Wi-Fi is connected (as of the last poll()).
  bool wifiUp() const;

  // True once the clock reads 2026-01-01 or later. Usually SNTP set it, but after a software or
  // watchdog reset the ESP32 keeps its clock, so it can be true before SNTP answers this boot
  // (docs/data-schema.md leaves that case to step 6).
  bool clockSet() const;

  // The current UTC time in ms since the Unix epoch.
  uint64_t nowEpochMs() const;

 private:
  static const uint32_t kMaxRetryS = 60;  // the longest wait between rejoin tries

  void scheduleRetry(uint32_t now);

  bool wifiUp_ = false;          // last Wi-Fi state printed
  bool clockSet_ = false;        // true once the clock reads 2026 or later
  uint32_t retryDelayS_ = 1;     // wait before the next rejoin try, in seconds
  uint32_t nextRetryMs_ = 0;     // millis() when the next rejoin try is due
  uint8_t reasonPrinted_ = 0;    // last failure reason printed, 0 for none
};

#endif
