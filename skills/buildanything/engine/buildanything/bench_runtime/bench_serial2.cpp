/* Linked from an archive only when the firmware does not define Serial2 itself (HardwareSerial Serial2(rx, tx);). */
#include "Arduino.h"
HardwareSerial Serial2(2);
