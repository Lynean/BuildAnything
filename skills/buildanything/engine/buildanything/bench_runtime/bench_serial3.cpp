/* Linked from an archive only when the firmware does not define Serial3 itself (HardwareSerial Serial3(rx, tx);). */
#include "Arduino.h"
HardwareSerial Serial3(3);
