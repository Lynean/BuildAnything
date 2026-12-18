/* ESP32 high-resolution timer on the bench: the bench's simulated microsecond clock. */
#pragma once
#include <stdint.h>
#include "Arduino.h"

inline int64_t esp_timer_get_time(void) { return (int64_t)micros(); }
