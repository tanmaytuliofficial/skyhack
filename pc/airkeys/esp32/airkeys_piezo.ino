// AirKeys Phase 3 — ESP32 Piezo Table-Tap Sensor Firmware
// Wiring: Piezo disc (+) -> GPIO 34 (with 1M Ohm pull-down resistor to GND + optional 3.3V Zener clamp!)
//         Piezo disc (-) -> GND
//
// Serial protocol (115200 baud, newline-terminated):
//   ESP32 -> PC:
//     READY,<threshold>,<debounce_ms>
//     TAP,<esp_millis>,<peak_adc>
//     CAL_DONE,<noise_max>,<new_threshold>
//     STATUS,<threshold>,<debounce_ms>,<last_noise>
//     PONG,<esp_millis>
//   PC -> ESP32:
//     CAL          (2s ambient vibration sampling -> sets threshold = max(250, noise_max * 2.5))
//     TH=<val>     (manually set ADC threshold 80..3800)
//     DB=<ms>      (set debounce window 20..500 ms)
//     STATUS / PING

#include <Arduino.h>

const int PIEZO_PIN = 34;          // ADC1_CH6 (input-only, safe with WiFi/BT)
const int LED_PIN   = 2;           // Onboard LED flashes briefly on detected tap

int g_threshold     = 420;         // 12-bit ADC (0..4095)
unsigned long g_debounce_ms = 80;  // Minimum gap between two taps
unsigned long g_last_tap_ms = 0;
int g_last_noise_max = 0;

void handleCalibration() {
  unsigned long t0 = millis();
  int noise_max = 0;
  while (millis() - t0 < 2000) {
    int v = analogRead(PIEZO_PIN);
    if (v > noise_max) noise_max = v;
    delay(2);
  }
  g_last_noise_max = noise_max;
  int suggested = (int)(noise_max * 2.5f) + 60;
  if (suggested < 250) suggested = 250;
  if (suggested > 3600) suggested = 3600;
  g_threshold = suggested;
  Serial.printf("CAL_DONE,%d,%d\n", noise_max, g_threshold);
}

void processSerialLine(String line) {
  line.trim();
  if (line.equalsIgnoreCase("PING")) {
    Serial.printf("PONG,%lu\n", millis());
  } else if (line.equalsIgnoreCase("CAL")) {
    handleCalibration();
  } else if (line.equalsIgnoreCase("STATUS")) {
    Serial.printf("STATUS,%d,%lu,%d\n", g_threshold, g_debounce_ms, g_last_noise_max);
  } else if (line.startsWith("TH=") || line.startsWith("th=")) {
    int v = line.substring(3).toInt();
    if (v >= 80 && v <= 3800) {
      g_threshold = v;
      Serial.printf("STATUS,%d,%lu,%d\n", g_threshold, g_debounce_ms, g_last_noise_max);
    }
  } else if (line.startsWith("DB=") || line.startsWith("db=")) {
    long db = line.substring(3).toInt();
    if (db >= 20 && db <= 500) {
      g_debounce_ms = (unsigned long)db;
      Serial.printf("STATUS,%d,%lu,%d\n", g_threshold, g_debounce_ms, g_last_noise_max);
    }
  }
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db); // Full ~0..3.3V range
  Serial.begin(115200);
  delay(200);
  Serial.printf("READY,%d,%lu\n", g_threshold, g_debounce_ms);
}

void loop() {
  // Handle incoming serial calibration/config commands
  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    processSerialLine(cmd);
  }

  unsigned long now = millis();
  int val = analogRead(PIEZO_PIN);

  if (val >= g_threshold && (now - g_last_tap_ms) >= g_debounce_ms) {
    // Capture peak over 6 ms ring-down window for accurate tap intensity
    int peak = val;
    unsigned long tap_ts = now;
    unsigned long end_w = now + 6;
    while (millis() < end_w) {
      int s = analogRead(PIEZO_PIN);
      if (s > peak) peak = s;
      delayMicroseconds(250);
    }
    g_last_tap_ms = millis();
    digitalWrite(LED_PIN, HIGH);
    Serial.printf("TAP,%lu,%d\n", tap_ts, peak);
    delay(2);
    digitalWrite(LED_PIN, LOW);
  }
}
