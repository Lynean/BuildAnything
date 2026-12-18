/* Bench stand-in for the ESP32 Preferences (NVS) library: namespaced key-value pairs kept in memory for one run. */
#pragma once
#include <stdint.h>
#include <string.h>
#include <map>
#include <string>
#include "WString.h"

class Preferences {
 public:
  bool begin(const char* name, bool read_only = false) { space_ = name ? name : ""; read_only_ = read_only; open_ = true; return true; }
  void end() { open_ = false; }
  bool clear() { if (!writable()) return false; for (auto it = store().begin(); it != store().end();) it = it->first.rfind(space_ + "/", 0) == 0 ? store().erase(it) : ++it; return true; }
  bool remove(const char* key) { return writable() && store().erase(k(key)) > 0; }
  bool isKey(const char* key) { return store().count(k(key)) > 0; }

  size_t putUInt(const char* key, uint32_t v) { return put(key, std::to_string(v), 4); }
  size_t putInt(const char* key, int32_t v) { return put(key, std::to_string(v), 4); }
  size_t putULong(const char* key, uint32_t v) { return put(key, std::to_string(v), 4); }
  size_t putLong(const char* key, int32_t v) { return put(key, std::to_string(v), 4); }
  size_t putUChar(const char* key, uint8_t v) { return put(key, std::to_string(v), 1); }
  size_t putUShort(const char* key, uint16_t v) { return put(key, std::to_string(v), 2); }
  size_t putBool(const char* key, bool v) { return put(key, v ? "1" : "0", 1); }
  size_t putFloat(const char* key, float v) { return put(key, std::to_string(v), 4); }
  size_t putString(const char* key, const char* v) { return put(key, v ? v : "", v ? strlen(v) : 0); }
  size_t putString(const char* key, const String& v) { return putString(key, v.c_str()); }

  uint32_t getUInt(const char* key, uint32_t d = 0) { return has(key) ? (uint32_t)std::stoul(get(key)) : d; }
  int32_t getInt(const char* key, int32_t d = 0) { return has(key) ? (int32_t)std::stol(get(key)) : d; }
  uint32_t getULong(const char* key, uint32_t d = 0) { return getUInt(key, d); }
  int32_t getLong(const char* key, int32_t d = 0) { return getInt(key, d); }
  uint8_t getUChar(const char* key, uint8_t d = 0) { return has(key) ? (uint8_t)std::stoul(get(key)) : d; }
  uint16_t getUShort(const char* key, uint16_t d = 0) { return has(key) ? (uint16_t)std::stoul(get(key)) : d; }
  bool getBool(const char* key, bool d = false) { return has(key) ? get(key) == "1" : d; }
  float getFloat(const char* key, float d = 0) { return has(key) ? std::stof(get(key)) : d; }
  String getString(const char* key, const String& d = String()) { return has(key) ? String(get(key).c_str()) : d; }

 private:
  static std::map<std::string, std::string>& store() { static std::map<std::string, std::string> s; return s; }
  std::string k(const char* key) const { return space_ + "/" + (key ? key : ""); }
  bool writable() const { return open_ && !read_only_; }
  bool has(const char* key) { return open_ && store().count(k(key)); }
  std::string get(const char* key) { return store()[k(key)]; }
  size_t put(const char* key, const std::string& v, size_t n) { if (!writable()) return 0; store()[k(key)] = v; return n; }
  std::string space_;
  bool read_only_ = false, open_ = false;
};
