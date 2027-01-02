/*
  Parking barrier controller: ESP32 + relay (or servo) + optional RC522 RFID reader.

  * Asks the parking server about once a second whether to lift the barrier
    (plate camera saw an allowed vehicle, or a guard pressed "Open" in the console).
  * Sends RFID card numbers to the server; the server counts the vehicle in / out and
    answers whether to open.
  * Fails safe: if the server cannot be reached the barrier stays DOWN (use the barrier's
    own key / push button for emergencies, as before).

  Setup
  -----
  1. Console: Setup -> Gates & RFID -> Add gate. Copy its "Poll" and "RFID" links.
  2. Fill in WIFI_SSID, WIFI_PASSWORD, POLL_URL, RFID_URL below (server network address, not localhost).
  3. Arduino IDE: Boards Manager -> "esp32" (Espressif). Libraries: "MFRC522" (GithubCommunity),
     "ArduinoJson" (Benoit Blanchon), and "ESP32Servo" only if you use a servo.
  4. Board "ESP32 Dev Module" -> Upload. Serial monitor at 115200 shows what happens.

  Wiring
  ------
  Relay module (dry contact wired to the barrier controller's "open" input, like its push button):
     IN -> GPIO 26, VCC -> 5V (or 3.3V, see the module), GND -> GND
  Or a servo (model barrier): signal -> GPIO 27, power from a separate 5 V supply, GND joined.
  RC522 RFID (3.3 V only!):
     SDA(SS) -> GPIO 5, SCK -> GPIO 18, MOSI -> GPIO 23, MISO -> GPIO 19, RST -> GPIO 22,
     3.3V -> 3.3V, GND -> GND
  Green LED (optional) -> GPIO 25 via 220 ohm; red LED -> GPIO 33 via 220 ohm.

  Not compiled or tested on hardware by us: check pins and the relay's active level for your boards.
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <SPI.h>
#include <MFRC522.h>

// ------------------------------------------------------------------ settings
const char *WIFI_SSID = "your-wifi";
const char *WIFI_PASSWORD = "your-wifi-password";
const char *POLL_URL = "http://192.168.1.20:8000/api/gate/PUT-YOUR-TOKEN-HERE/poll";
const char *RFID_URL = "http://192.168.1.20:8000/api/gate/PUT-YOUR-TOKEN-HERE/rfid";

#define USE_RFID true
#define USE_SERVO false           // true: servo barrier on GPIO 27; false: relay on GPIO 26
#define RELAY_PIN 26
#define RELAY_ACTIVE_LEVEL HIGH   // many relay boards switch on LOW: change to LOW if yours does
#define SERVO_PIN 27
#define SERVO_DOWN_DEG 0
#define SERVO_UP_DEG 90
#define LED_OK 25
#define LED_NO 33
#define RC522_SS 5
#define RC522_RST 22
const unsigned long POLL_MS = 1000;
const unsigned long RELAY_PULSE_MS = 800;   // relay: a short press on the barrier's "open" input
// ----------------------------------------------------------------------------

#if USE_SERVO
#include <ESP32Servo.h>
Servo barrier;
#endif
MFRC522 rfid(RC522_SS, RC522_RST);

unsigned long lastPoll = 0;
unsigned long closeAt = 0;   // servo: when to lower the barrier again
String lastTag;
unsigned long lastTagAt = 0;

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 10000) delay(200);
  Serial.println(WiFi.status() == WL_CONNECTED ? "Wi-Fi connected" : "Wi-Fi not connected");
}

void flash(int pin, int ms) {
  digitalWrite(pin, HIGH);
  delay(ms);
  digitalWrite(pin, LOW);
}

void openBarrier(unsigned long pulseMs) {
  digitalWrite(LED_OK, HIGH);
#if USE_SERVO
  barrier.write(SERVO_UP_DEG);
  closeAt = millis() + pulseMs;            // the server says how long to keep it up
#else
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LEVEL);
  delay(RELAY_PULSE_MS);                   // the barrier's own controller closes it after the car passes
  digitalWrite(RELAY_PIN, !RELAY_ACTIVE_LEVEL);
  digitalWrite(LED_OK, LOW);
#endif
}

// GET the poll link: {"open": true, "pulse_ms": 5000, "reason": "..."}
void pollServer() {
  connectWifi();
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.setTimeout(3000);
  if (!http.begin(POLL_URL)) return;
  int code = http.GET();
  if (code == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, http.getString()) && doc["open"].as<bool>()) {
      Serial.printf("OPEN: %s\n", doc["reason"].as<const char *>());
      openBarrier(doc["pulse_ms"] | 5000);
    }
  } else {
    Serial.printf("Poll answered HTTP %d\n", code);  // 404: wrong link, gate switched off, or a new link was made
  }
  http.end();
}

// POST {"tag": "04A31F9C"} to the RFID link; the answer says whether to open.
void sendCard(const String &tag) {
  connectWifi();
  if (WiFi.status() != WL_CONNECTED) { flash(LED_NO, 600); return; }
  HTTPClient http;
  http.setTimeout(4000);
  if (!http.begin(RFID_URL)) return;
  http.addHeader("Content-Type", "application/json");
  int code = http.POST("{\"tag\":\"" + tag + "\"}");
  if (code == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, http.getString())) {
      Serial.printf("Card %s: %s\n", tag.c_str(), doc["message"].as<const char *>());
      if (doc["open"].as<bool>()) openBarrier(doc["pulse_ms"] | 5000);
      else flash(LED_NO, 800);
    }
  } else {
    Serial.printf("RFID answered HTTP %d\n", code);
    flash(LED_NO, 800);
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_OK, OUTPUT);
  pinMode(LED_NO, OUTPUT);
#if USE_SERVO
  barrier.attach(SERVO_PIN);
  barrier.write(SERVO_DOWN_DEG);
#else
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, !RELAY_ACTIVE_LEVEL);
#endif
#if USE_RFID
  SPI.begin();
  rfid.PCD_Init();
#endif
  connectWifi();
}

void loop() {
#if USE_SERVO
  if (closeAt && millis() > closeAt) {
    barrier.write(SERVO_DOWN_DEG);
    digitalWrite(LED_OK, LOW);
    closeAt = 0;
  }
#endif
  if (millis() - lastPoll >= POLL_MS) {
    lastPoll = millis();
    pollServer();
  }
#if USE_RFID
  if (rfid.PICC_IsNewCardPresent() && rfid.PICC_ReadCardSerial()) {
    String tag;
    for (byte i = 0; i < rfid.uid.size; i++) {
      if (rfid.uid.uidByte[i] < 0x10) tag += "0";
      tag += String(rfid.uid.uidByte[i], HEX);
    }
    tag.toUpperCase();
    rfid.PICC_HaltA();
    // the same card held in front of the reader: send it once every 5 seconds at most
    if (tag != lastTag || millis() - lastTagAt > 5000) {
      lastTag = tag;
      lastTagAt = millis();
      sendCard(tag);
    }
  }
#endif
}
