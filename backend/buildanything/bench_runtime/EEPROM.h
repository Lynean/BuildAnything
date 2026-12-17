/* Bench stand-in for the Arduino EEPROM library (AVR, and the ESP32/STM32 emulations): bytes kept in memory for one run. */
#pragma once
#include <stdint.h>
#include <string.h>
#include <stddef.h>

#ifndef BENCH_EEPROM_SIZE
#define BENCH_EEPROM_SIZE 4096
#endif

class EEPROMClass {
 public:
  EEPROMClass() { memset(bytes_, 0xFF, sizeof(bytes_)); }
  bool begin(size_t size = BENCH_EEPROM_SIZE) { size_ = size < BENCH_EEPROM_SIZE ? size : BENCH_EEPROM_SIZE; return true; }
  uint8_t read(int addr) const { return in(addr) ? bytes_[addr] : 0xFF; }
  void write(int addr, uint8_t value) { if (in(addr)) bytes_[addr] = value; }
  void update(int addr, uint8_t value) { write(addr, value); }
  bool commit() { return true; }
  void end() {}
  uint16_t length() const { return (uint16_t)size_; }
  uint8_t& operator[](int addr) { static uint8_t junk; return in(addr) ? bytes_[addr] : junk; }
  template <typename T> T& get(int addr, T& out) const { if (in(addr) && in(addr + (int)sizeof(T) - 1)) memcpy(&out, bytes_ + addr, sizeof(T)); return out; }
  template <typename T> const T& put(int addr, const T& value) { if (in(addr) && in(addr + (int)sizeof(T) - 1)) memcpy(bytes_ + addr, &value, sizeof(T)); return value; }

 private:
  bool in(int addr) const { return addr >= 0 && (size_t)addr < size_; }
  uint8_t bytes_[BENCH_EEPROM_SIZE];
  size_t size_ = 1024;  // an ATmega328P's EEPROM; begin(size) sets it on ESP32
};

static EEPROMClass EEPROM;
