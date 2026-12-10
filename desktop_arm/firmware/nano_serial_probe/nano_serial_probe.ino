// Arduino Nano serial bring-up only. No Servo library, pin writes, or actuator commands.
// Keep external servo power disconnected during bring-up.
#include <Arduino.h>
#include <string.h>

static char line[48];
static uint8_t used = 0;
static bool discard = false;

static void respond() {
  line[used] = '\0';
  if (strcmp(line, "INFO") == 0) {
    Serial.println(F("OK NANO_SERIAL_PROBE V1 NO_MOTION"));
  } else if (strncmp(line, "PING ", 5) == 0 && used > 5) {
    bool valid = true;
    for (uint8_t i = 5; i < used; ++i) {
      const char c = line[i];
      if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
        valid = false;
      }
    }
    if (valid) {
      Serial.print(F("PONG "));
      Serial.println(line + 5);
    } else {
      Serial.println(F("ERR BAD_NONCE"));
    }
  } else {
    Serial.println(F("ERR UNKNOWN_COMMAND"));
  }
}

void setup() {
  Serial.begin(115200);
  Serial.println(F("READY NANO_SERIAL_PROBE V1 NO_MOTION"));
}

void loop() {
  while (Serial.available() > 0) {
    const int b = Serial.read();
    if (b == '\r') continue;
    if (b == '\n') {
      if (discard) {
        Serial.println(F("ERR LINE_TOO_LONG"));
      } else if (used > 0) {
        respond();
      }
      used = 0;
      discard = false;
    } else if (!discard) {
      if (used < sizeof(line) - 1 && b >= 32 && b <= 126) {
        line[used++] = static_cast<char>(b);
      } else {
        discard = true;
      }
    }
  }
}
