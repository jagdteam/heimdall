// CryptoAuthLib custom HAL on Arduino Wire. See atecc_hal.h.
//
// Two library facts shape this file (CryptoAuthLib v3.8.0, lib/calib/calib_basic.c):
// - calib_wakeup() does nothing for ATCA_CUSTOM_IFACE, so the HAL must wake the chip itself.
// - calib_idle() and calib_sleep() reach the chip through halsend as word address 0x02 and 0x01
//   with no data, and calib_execute_command() idles the chip after every command.
// So the HAL tracks whether the chip is awake and wakes it before the next command after an idle or
// a sleep. Without this, every other command fails with ATCA_COMM_FAIL (the chip does not answer).
#include "atecc_hal.h"

#include <Arduino.h>
#include <Wire.h>
#include <string.h>

namespace {

const uint8_t kAddr7 = 0x60;             // 7-bit I2C address; 0xC0 in the chip's 8-bit form
const uint32_t kClockHz = 100000;        // the wake pulse below relies on 100 kHz
const uint8_t kWordSleep = 0x01;
const uint8_t kWordIdle = 0x02;

bool awake = false;  // asleep at power-up

// Wakes the chip: holds SDA low long enough, waits for it to start, and checks its wake reply.
// Sets `awake` only when the reply is the expected one.
ATCA_STATUS wake() {
  Wire.setClock(kClockHz);
  // Addressing 0x00 holds SDA low for 9 bit times (90 us), longer than the 60 us wake pulse
  // the chip needs. Nothing answers, so the result is ignored.
  Wire.beginTransmission(0x00);
  (void)Wire.endTransmission(true);
  delayMicroseconds(1500);  // tWHI: the chip is ready 1.5 ms after the pulse
  uint8_t resp[4] = {0};
  if (Wire.requestFrom(kAddr7, (size_t)4, true) != 4) return ATCA_WAKE_FAILED;
  for (uint8_t i = 0; i < 4; i++) resp[i] = (uint8_t)Wire.read();
  ATCA_STATUS status = hal_check_wake(resp, 4);
  awake = (status == ATCA_SUCCESS);
  return status;
}

// CryptoAuthLib's init hook. Does nothing: the shared I2C bus is started by the caller.
ATCA_STATUS halInit(void* hal, void* cfg) {
  (void)hal;
  (void)cfg;
  return ATCA_SUCCESS;  // Wire.begin() is the caller's job, since other sensors share the bus
}

// Runs after init: sets the bus to the 100 kHz the wake pulse is timed for.
ATCA_STATUS halPostInit(void* iface) {
  (void)iface;
  Wire.setClock(kClockHz);
  return ATCA_SUCCESS;
}

// Sends one word address and its data. Idle and sleep only mark the chip asleep (once); anything
// else wakes it first if needed, so the next command after an idle reaches an awake chip.
ATCA_STATUS halSend(void* iface, uint8_t wordAddress, uint8_t* txdata, int txlength) {
  (void)iface;
  if (wordAddress == kWordSleep || wordAddress == kWordIdle) {
    if (!awake) return ATCA_SUCCESS;  // already idle or asleep
    awake = false;
  } else if (!awake) {
    ATCA_STATUS status = wake();
    if (status != ATCA_SUCCESS) return status;
  }
  Wire.beginTransmission(kAddr7);
  Wire.write(wordAddress);
  if (txdata != nullptr && txlength > 0) Wire.write(txdata, (size_t)txlength);
  return (Wire.endTransmission(true) == 0) ? ATCA_SUCCESS : ATCA_COMM_FAIL;
}

// Reads exactly *rxlength bytes from the chip. A short read is drained, reported in *rxlength, and
// returned as a communication failure.
ATCA_STATUS halReceive(void* iface, uint8_t wordAddress, uint8_t* rxdata, uint16_t* rxlength) {
  (void)iface;
  (void)wordAddress;
  if (rxdata == nullptr || rxlength == nullptr || *rxlength == 0) return ATCA_BAD_PARAM;
  size_t want = *rxlength;
  size_t got = Wire.requestFrom(kAddr7, want, true);
  if (got != want) {
    while (Wire.available()) (void)Wire.read();
    *rxlength = (uint16_t)got;
    return ATCA_COMM_FAIL;
  }
  for (size_t i = 0; i < got; i++) rxdata[i] = (uint8_t)Wire.read();
  return ATCA_SUCCESS;
}

// CryptoAuthLib's wake hook: wakes the chip.
ATCA_STATUS halWake(void* iface) {
  (void)iface;
  return wake();
}

// CryptoAuthLib's idle hook: sends the idle word, which keeps the chip's volatile state.
ATCA_STATUS halIdle(void* iface) {
  (void)iface;
  return halSend(nullptr, kWordIdle, nullptr, 0);
}

// CryptoAuthLib's sleep hook: sends the sleep word.
ATCA_STATUS halSleep(void* iface) {
  (void)iface;
  return halSend(nullptr, kWordSleep, nullptr, 0);
}

// CryptoAuthLib's release hook. Nothing to free: the HAL keeps no memory.
ATCA_STATUS halRelease(void* halData) {
  (void)halData;
  return ATCA_SUCCESS;
}

}  // namespace

// The delays CryptoAuthLib calls while it waits for the chip.
extern "C" void hal_delay_us(uint32_t us) { delayMicroseconds(us); }
extern "C" void hal_delay_ms(uint32_t ms) { delay(ms); }

// Fills `cfg` with this file's callbacks; see atecc_hal.h.
void ateccHalConfig(ATCAIfaceCfg* cfg) {
  memset(cfg, 0, sizeof(*cfg));
  cfg->iface_type = ATCA_CUSTOM_IFACE;
  cfg->devtype = ATECC608;
  cfg->atcacustom.halinit = halInit;
  cfg->atcacustom.halpostinit = halPostInit;
  cfg->atcacustom.halsend = halSend;
  cfg->atcacustom.halreceive = halReceive;
  cfg->atcacustom.halwake = halWake;
  cfg->atcacustom.halidle = halIdle;
  cfg->atcacustom.halsleep = halSleep;
  cfg->atcacustom.halrelease = halRelease;
  cfg->wake_delay = 1500;
  cfg->rx_retries = 20;
}
