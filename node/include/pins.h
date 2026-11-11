// Every pin the heimdall node uses, in one place.
// Source: the team brain's architecture/kit-pinout.md (ESP32 DevKit V1, class kit).
// Never guess a pin: if one is missing there, ask giuseppi before adding it here.
#ifndef PINS_H
#define PINS_H

// I2C bus shared by the BMP280 (0x76), MPU-6050 (0x68) and ATECC608A (0x60).
#define PIN_I2C_SDA 21  // I2C data line (D21)
#define PIN_I2C_SCL 22  // I2C clock line (D22)

// SSD1306 128x64 OLED on SPI (used from order of work step 5).
#define PIN_OLED_SCK 18   // SPI clock (D18)
#define PIN_OLED_MOSI 23  // SPI data out to the screen (D23)
#define PIN_OLED_CS 5     // OLED chip select (D5)
#define PIN_OLED_DC 16    // OLED data or command select (D16)
#define PIN_OLED_RES 17   // OLED reset (D17)

// Single-color LEDs, each behind a 220 ohm resistor (used from step 5).
#define PIN_LED_ORANGE 2  // orange LED (D2); the kit sheet calls it red
#define PIN_LED_BLUE 4    // blue LED (D4); the kit sheet calls it yellow
#define PIN_LED_GREEN 15  // green LED (D15)

// Arm button to ground, read with INPUT_PULLUP: LOW means pressed.
#define PIN_ARM_BUTTON 32  // button 1 (D32), arms and disarms the tamper alarm

// Passive buzzer, driven with tone().
#define PIN_BUZZER 27  // buzzer (D27)

#endif
