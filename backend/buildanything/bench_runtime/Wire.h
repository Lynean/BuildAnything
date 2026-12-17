#pragma once
#include "Arduino.h"

class TwoWire : public Stream {
 public:
  TwoWire(int bus = 0) : bus_(bus) {}
  void begin();
  void begin(uint8_t own_address) { (void)own_address; begin(); }
  // ESP32 core: these return bool (true: the bus is ready); AVR and STM32 code that ignores the result is unaffected
  bool begin(int sda, int scl, uint32_t hz = 100000) { (void)sda; (void)scl; begin(); setClock(hz ? hz : 100000); return true; }
  bool begin(uint8_t own_address, int sda, int scl, uint32_t hz) { (void)own_address; return begin(sda, scl, hz); }
  bool end() { return true; }
  bool setClock(uint32_t hz) { hz_ = hz; return true; }
  uint32_t getClock() { return hz_; }
  bool setPins(int, int) { return true; }
  void setTimeOut(uint16_t ms) { timeout_ms_ = ms; }
  uint16_t getTimeOut() { return timeout_ms_; }
  void setSDA(uint32_t) {}
  void setSCL(uint32_t) {}
  void beginTransmission(uint8_t address);
  void beginTransmission(int address) { beginTransmission((uint8_t)address); }
  uint8_t endTransmission(bool stop = true);
  uint8_t requestFrom(uint8_t address, size_t quantity, bool stop = true);
  uint8_t requestFrom(int address, int quantity) { return requestFrom((uint8_t)address, (size_t)quantity, true); }
  uint8_t requestFrom(int address, int quantity, int stop) { return requestFrom((uint8_t)address, (size_t)quantity, stop != 0); }
  size_t write(uint8_t byte) override;
  size_t write(const uint8_t* data, size_t length) override;
  using Print::write;
  int available() override;
  int read() override;
  int peek() override;
  void flush() override {}
  void setWireTimeout(uint32_t, bool = false) {}
  void onReceive(void (*)(int)) {}
  void onRequest(void (*)(void)) {}
 private:
  int bus_;
  uint32_t hz_ = 100000;
  uint16_t timeout_ms_ = 50;
  uint8_t address_ = 0;
  uint8_t tx_[256];
  size_t tx_len_ = 0;
  bool transmitting_ = false;
  uint8_t rx_[256];
  size_t rx_len_ = 0, rx_pos_ = 0;
};
extern TwoWire Wire;
extern TwoWire Wire1;
