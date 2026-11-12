// Wi-Fi and the clock (SNTP) for the node, started without waiting so the tamper loop never stalls.
#ifndef NET_LINK_H
#define NET_LINK_H

#include <stdint.h>

// Joins Wi-Fi in the background and keeps the clock set from the network. Every call returns
// at once; none of them waits for the network.
class NetLink {
 public:
  // Starts Wi-Fi (station mode, auto reconnect) and SNTP. Warns when the placeholder secrets are used.
  void begin();

  // Prints "WIFI: connected <ip>" or "WIFI: lost" once per change, and "TIME: set" the first time
  // the clock reads 2026-01-01 or later. Cheap; call it every loop pass.
  void poll();

  // True once the clock has been set from the network.
  bool clockSet() const;

  // The current UTC time in ms since the Unix epoch.
  uint64_t nowEpochMs() const;

 private:
  bool wifiUp_ = false;    // last Wi-Fi state printed
  bool clockSet_ = false;  // true once SNTP has set the clock
};

#endif
