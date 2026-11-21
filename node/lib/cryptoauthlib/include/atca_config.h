// Heimdall's CryptoAuthLib build config (not an upstream file): the calib command layer for the
// ATECC608A only, reached through the custom Arduino Wire HAL in lib/atecc_hal. No mbedtls, no
// certificates, no Trust Anchor code. ATCA_NO_POLL stays off, so the library polls the chip.
#ifndef ATCA_CONFIG_H
#define ATCA_CONFIG_H
#include <stdlib.h>
#define ATCA_HAL_CUSTOM
#define ATCA_MAX_HAL_CACHE 1
#define ATCA_PLATFORM_MALLOC malloc
#define ATCA_PLATFORM_FREE free
#define ATCA_ATECC608_SUPPORT
#define ATCA_ATECC608A_SUPPORT
#define ATCA_USE_ATCAB_FUNCTIONS
#define ATCACERT_COMPCERT_EN 0
#define ATCACERT_FULLSTOREDCERT_EN 0
#define ATCACERT_INTEGRATION_EN 0
#define CALIB_DELETE_EN 0
#define MULTIPART_BUF_EN 0
#define ATCA_PREPROCESSOR_WARNING 0
#define ATCA_CHECK_PARAMS_EN 1
#define ATCA_POST_DELAY_MSEC 25
// The delays come from lib/atecc_hal.
#define atca_delay_ms hal_delay_ms
#define atca_delay_us hal_delay_us
#endif
