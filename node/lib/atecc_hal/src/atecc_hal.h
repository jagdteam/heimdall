// CryptoAuthLib HAL for the ATECC608A on Arduino Wire (I2C D21/D22, 100 kHz, address 0x60).
// The caller runs Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL) before atcab_init(), and the chip shares the
// bus with the BMP280 and the MPU-6050.
#ifndef ATECC_HAL_H
#define ATECC_HAL_H

extern "C" {
#include "cryptoauthlib.h"
}

// Fills `cfg` for atcab_init(): ATECC608 on the custom interface, with this file's callbacks.
void ateccHalConfig(ATCAIfaceCfg* cfg);

#endif
