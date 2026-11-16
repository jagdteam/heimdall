// One-time provisioning for node-01's ATECC608A (HMDL-29). Not part of the node firmware.
//
// Nothing permanent happens at boot. The program prints the chip's state and waits for commands typed
// at the serial monitor (115200 baud, send a newline). The two permanent commands must include the
// chip's serial number, and LOCK DATA also the start of the public key, so a stray line or a reset
// can never trigger them. Each command re-reads the chip and refuses unless the state is exactly
// what that step expects.
//
//   STATUS                       print the chip's state again
//   LOCK CONFIG <serial>         PERMANENT: lock the config zone with the reviewed CRC
//   GENKEY <serial>              make a new private key in slot 0 (replaces any key there)
//   PUBKEY                       print slot 0's public key (hex and PEM)
//   SIGN TEST                    sign a test body with slot 0, verify it on the ESP32, print the JWS
//   LOCK DATA <serial> <8 hex>   PERMANENT: lock the data zone; <8 hex> = the first 8 hex digits
//                                of the public key that GENKEY or PUBKEY printed. Refused unless a
//                                SIGN TEST with that key in this boot verified (or the chip refused
//                                to sign, which it may do before the data lock)
//
// The config bytes are never written: the reviewed layout is the chip's factory configuration
// (node/README.md, "ATECC608A slot layout"). There is no command to lock slot 0 by itself; that
// stays off until the end of the class.
#include <Arduino.h>
#include <Wire.h>

#include "atecc_hal.h"
#include "commands.h"
#include "pins.h"

namespace {

ATCAIfaceCfg cfg;
bool ready = false;
char line[96];
size_t lineLen = 0;
bool discarding = false;

}  // namespace

// Starts the serial monitor and the chip, checks the chip answers, and prints its state. Nothing
// permanent happens here.
void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("HMDL-29 ATECC608A provisioning. Lock commands are PERMANENT.");
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  ateccHalConfig(&cfg);
  ATCA_STATUS status = atcab_init(&cfg);
  if (status != ATCA_SUCCESS) {
    Serial.printf("ERROR: atcab_init failed (status %d); nothing will run\n", (int)status);
    return;
  }
  // atcab_init does not talk to the chip, so read its serial number to find out whether it answers.
  uint8_t serial[9];
  status = atcab_read_serial_number(serial);
  if (status != ATCA_SUCCESS) {
    Serial.printf("ERROR: ATECC608A not answering at 0x60 (status %d); nothing will run\n", (int)status);
    return;
  }
  ready = true;
  provision::printStatus();
}

// Collects typed characters into a line and runs it on Enter. A line that is too long or has a
// non-printable byte is thrown away whole, so no part of it can run as a command.
void loop() {
  if (!ready) return;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      line[lineLen] = '\0';
      if (discarding) {
        Serial.println("UNKNOWN: line too long or not plain text, ignored");
      } else if (lineLen > 0) {
        Serial.printf("> %s\n", line);
        provision::handle(line);
      }
      lineLen = 0;
      discarding = false;
    } else if (discarding) {
      // drop the rest of a too-long or garbled line, so no part of it can run as a command
    } else if (c < 0x20 || c > 0x7E) {
      discarding = true;  // a NUL or any non-printable byte spoils the whole line
      lineLen = 0;
    } else if (lineLen < sizeof(line) - 1) {
      line[lineLen++] = c;
    } else {
      discarding = true;
      lineLen = 0;
    }
  }
}
