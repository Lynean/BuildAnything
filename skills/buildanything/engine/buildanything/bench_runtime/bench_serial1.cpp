/* Linked from an archive only when the firmware does not define Serial1 itself (HardwareSerial Serial1(rx, tx);). */
#include "Arduino.h"
HardwareSerial Serial1(1);
