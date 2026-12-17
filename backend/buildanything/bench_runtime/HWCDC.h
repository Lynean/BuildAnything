/* ESP32 hardware USB-Serial/JTAG on the bench: the board's own link to the laptop, sharing Serial's port. */
#pragma once
#include "Arduino.h"

class HWCDC : public HardwareSerial {
 public:
  HWCDC() : HardwareSerial(0) {}
  void setRxBufferSize(size_t) {}
  void setTxTimeoutMs(uint32_t) {}
};
