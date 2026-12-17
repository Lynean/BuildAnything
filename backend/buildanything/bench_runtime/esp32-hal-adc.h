/* ESP32 ADC extras on the bench: millivolt reads come from the fakes' simulated voltages; attenuation settings are accepted. */
#pragma once
#include "Arduino.h"

typedef enum { ADC_0db, ADC_2_5db, ADC_6db, ADC_11db, ADC_ATTENDB_MAX } adc_attenuation_t;
inline void analogSetAttenuation(adc_attenuation_t) {}
inline void analogSetPinAttenuation(uint8_t, adc_attenuation_t) {}
inline void analogSetWidth(uint8_t bits) { analogReadResolution(bits); }
extern "C" uint32_t analogReadMilliVolts(uint8_t pin);
