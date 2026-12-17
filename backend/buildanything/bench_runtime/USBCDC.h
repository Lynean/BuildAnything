/* ESP32 native-USB serial (TinyUSB CDC) on the bench: it is the board's own link to the laptop, so it shares Serial's port. */
#pragma once
#include "Arduino.h"

class USBCDC : public HardwareSerial {
 public:
  explicit USBCDC(uint8_t itf = 0) : HardwareSerial(0) { (void)itf; }
  void enableReboot(bool) {}
  void setRxBufferSize(size_t) {}
  void setTxTimeoutMs(uint32_t) {}
};
