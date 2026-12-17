/* ESP32 USB device stack on the bench: starting it always succeeds; the link itself is Serial's port. */
#pragma once
#include "Arduino.h"

class ESPUSB {
 public:
  bool begin() { return true; }
  void productName(const char*) {}
  void manufacturerName(const char*) {}
  void VID(uint16_t) {}
  void PID(uint16_t) {}
  operator bool() const { return true; }
};
static ESPUSB USB;
