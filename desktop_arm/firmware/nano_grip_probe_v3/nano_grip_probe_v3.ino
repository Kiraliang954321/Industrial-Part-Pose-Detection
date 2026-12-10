// D10-only V3; first jog from observed 896us closed reference, not position feedback.
#include <Arduino.h>
#include <Servo.h>
#include <string.h>

constexpr uint8_t GRIP_PIN = 10;
constexpr uint16_t CENTER_US = 896;
constexpr uint16_t MIN_US = 866;
constexpr uint16_t MAX_US = 926;
constexpr uint16_t STEP_US = 10;
constexpr uint32_t ARM_MS = 5000;
constexpr uint32_t BURST_MS = 300;

static Servo grip;
enum class State : uint8_t { Idle, Armed, Pulsing };
static State state = State::Idle;
static uint32_t started = 0;
static uint16_t lastTarget = 0; // requested width, not measured position
static char line[32];
static uint8_t used = 0;
static bool discard = false;

static void stopOutput() {
  if (grip.attached()) grip.detach();
  digitalWrite(GRIP_PIN, LOW);
  pinMode(GRIP_PIN, OUTPUT);
  state = State::Idle;
}

static void tick() {
  const uint32_t age = millis() - started;
  if ((state == State::Armed && age >= ARM_MS) ||
      (state == State::Pulsing && age >= BURST_MS)) {
    stopOutput();
  }
}

static void error(const __FlashStringHelper* message) {
  stopOutput();
  Serial.print(F("ERR "));
  Serial.println(message);
}

static bool parsePulse(uint16_t& pulse) {
  if ((used != 9 && used != 10) || strncmp(line, "PULSE ", 6) != 0) return false;
  pulse = 0;
  for (uint8_t i = 6; i < used; ++i) {
    if (line[i] < '0' || line[i] > '9') return false;
    pulse = pulse * 10 + (line[i] - '0');
  }
  return true;
}

static void status() {
  Serial.print(F("OK STATUS "));
  switch (state) {
    case State::Idle: Serial.print(F("IDLE")); break;
    case State::Armed: Serial.print(F("ARMED")); break;
    case State::Pulsing: Serial.print(F("PULSING")); break;
  }
  Serial.print(F(" LAST_US "));
  Serial.print(lastTarget);
  Serial.print(F(" ATTACHED "));
  Serial.println(grip.attached() ? 1 : 0);
}

static void respond() {
  tick();
  line[used] = '\0';
  if (strcmp(line, "STOP") == 0) {
    stopOutput();
    Serial.println(F("OK STOP"));
  } else if (strcmp(line, "INFO") == 0) {
    Serial.println(F("OK NANO_GRIP_PROBE V3 D10 BENCH_ONLY"));
  } else if (strcmp(line, "STATUS") == 0) {
    status();
  } else if (strcmp(line, "ARM") == 0) {
    if (state != State::Idle) { error(F("BUSY")); return; }
    state = State::Armed;
    started = millis();
    Serial.println(F("OK ARM"));
  } else if (strncmp(line, "PULSE", 5) == 0) {
    uint16_t pulse;
    if (state != State::Armed) { error(F("NOT_ARMED")); return; }
    if (!parsePulse(pulse)) { error(F("BAD_PULSE")); return; }
    if (pulse < MIN_US || pulse > MAX_US ||
        (pulse - MIN_US) % STEP_US != 0) {
      error(F("RANGE")); return;
    }
    if (lastTarget == 0 && pulse != CENTER_US - STEP_US && pulse != CENTER_US + STEP_US) {
      error(F("FIRST_JOG")); return;
    }
    if (lastTarget != 0 &&
        (pulse > lastTarget + STEP_US || pulse + STEP_US < lastTarget)) {
      error(F("STEP_LIMIT")); return;
    }
    // Servo object's default pulse is 1500 us. Preload the requested width
    // before attach to prevent a previous/default-width pulse on reattach.
    grip.writeMicroseconds(pulse);
    started = millis();
    grip.attach(GRIP_PIN);
    if (!grip.attached()) { error(F("ATTACH")); return; }
    lastTarget = pulse;
    state = State::Pulsing;
    Serial.println(F("OK PULSE"));
  } else {
    error(F("UNKNOWN_COMMAND"));
  }
}

void setup() {
  stopOutput();
  Serial.begin(115200);
  Serial.println(F("READY NANO_GRIP_PROBE V3 IDLE"));
}

void loop() {
  tick();
  // Check timeout for every consumed byte, including malformed input floods.
  while (Serial.available() > 0) {
    tick();
    int b = Serial.read();
    if (b == '\r') continue;
    if (b == '\n') {
      if (discard) error(F("BAD_LINE"));
      else if (used != 0) respond();
      used = 0;
      discard = false;
    } else if (!discard) {
      if (used < sizeof(line) - 1 && b >= 32 && b <= 126) {
        line[used++] = static_cast<char>(b);
      } else {
        discard = true;
        stopOutput();
      }
    }
  }
}
