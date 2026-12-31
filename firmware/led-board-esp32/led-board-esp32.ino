/*
  Parking LED board: ESP32 + P10 (32x16, single colour) LED panels.

  Reads the board's text feed from the parking server over Wi-Fi every 10 seconds
  and scrolls each line ("FREE 23", "ROW A 12", "ROW B FULL" ...) across the panels.

  Setup
  -----
  1. In the parking console: Setup -> LED Displays -> Add display. Copy the "Text" link.
  2. Fill in WIFI_SSID, WIFI_PASSWORD and FEED_URL below, and PANELS_ACROSS / PANELS_DOWN.
  3. Arduino IDE: Boards Manager -> install "esp32" by Espressif.
     Library Manager / ZIP: install "DMD32" (github.com/Qudor-Engineer/DMD32).
  4. Board: "ESP32 Dev Module". Upload.

  Wiring (DMD32 default pins, check DMD32.h of your library version):
     P10 HUB12   ESP32
     nOE         GPIO 22
     A           GPIO 19
     B           GPIO 21
     CLK         GPIO 18
     SCLK (LAT)  GPIO 2
     R (DATA)    GPIO 23
     GND         GND
  Power the panels from their own 5 V supply (about 2 A per panel at full brightness),
  with its GND joined to the ESP32 GND. Do not power panels from the ESP32.

  If the server cannot be reached, the board keeps showing the last numbers for 2 minutes,
  then shows "PARKING" and "--" so drivers are never shown old counts as if they were current.
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <DMD32.h>
#include "fonts/Arial_black_16.h"

// ------------------------------------------------------------------ settings
const char *WIFI_SSID = "your-wifi";
const char *WIFI_PASSWORD = "your-wifi-password";
// The "Text" link from LED Displays, with the server's network address (not localhost), e.g.
// http://192.168.1.20:8000/api/display/AbCdEf123.txt
const char *FEED_URL = "http://192.168.1.20:8000/api/display/PUT-YOUR-TOKEN-HERE.txt";

#define PANELS_ACROSS 2          // P10 panels side by side
#define PANELS_DOWN 1            // rows of panels
const unsigned long POLL_MS = 10000;      // how often to read the feed
const unsigned long STALE_MS = 120000;    // after this without data, stop showing numbers
const unsigned int SCROLL_STEP_MS = 30;   // lower = faster scrolling
const int MAX_LINES = 12;
// ----------------------------------------------------------------------------

DMD dmd(PANELS_ACROSS, PANELS_DOWN);
hw_timer_t *timer = NULL;

String lines[MAX_LINES];
int lineCount = 0;
int current = 0;
unsigned long lastPoll = 0;
unsigned long lastGood = 0;
bool everGood = false;

void IRAM_ATTR triggerScan() { dmd.scanDisplayBySPI(); }

void startScanTimer() {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  timer = timerBegin(1000000);              // 1 MHz tick
  timerAttachInterrupt(timer, &triggerScan);
  timerAlarm(timer, 300, true, 0);          // every 300 us
#else
  uint8_t cpuClock = ESP.getCpuFreqMHz();
  timer = timerBegin(0, cpuClock, true);    // 1 MHz tick
  timerAttachInterrupt(timer, &triggerScan, true);
  timerAlarmWrite(timer, 300, true);
  timerAlarmEnable(timer);
#endif
}

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 15000) delay(250);
}

// Read the feed; on success replace the lines. Returns true when new data arrived.
bool poll() {
  connectWifi();
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setTimeout(5000);
  if (!http.begin(FEED_URL)) return false;
  int code = http.GET();
  if (code != 200) {
    Serial.printf("Feed answered HTTP %d\n", code);  // 404: wrong link, display turned off, or a new link was made
    http.end();
    return false;
  }
  String body = http.getString();
  http.end();
  int n = 0, start = 0;
  while (start < (int)body.length() && n < MAX_LINES) {
    int end = body.indexOf('\n', start);
    if (end < 0) end = body.length();
    String l = body.substring(start, end);
    l.trim();
    if (l.length()) lines[n++] = l;
    start = end + 1;
  }
  if (n == 0) return false;
  lineCount = n;
  if (current >= lineCount) current = 0;
  return true;
}

// Scroll one line across the board (blocks until it has passed).
void scrollLine(const String &text) {
  dmd.clearScreen(true);
  dmd.drawMarquee(text.c_str(), text.length(), (32 * PANELS_ACROSS) - 1, 0);
  unsigned long t = millis();
  bool done = false;
  while (!done) {
    if (millis() - t >= SCROLL_STEP_MS) {
      done = dmd.stepMarquee(-1, 0);
      t = millis();
    }
    yield();
  }
}

void setup() {
  Serial.begin(115200);
  startScanTimer();
  dmd.selectFont(Arial_Black_16);
  dmd.clearScreen(true);
  dmd.drawString(0, 0, "WAIT", 4, GRAPHICS_NORMAL);
  connectWifi();
  if (poll()) { lastGood = millis(); everGood = true; }
  lastPoll = millis();
}

void loop() {
  if (millis() - lastPoll >= POLL_MS) {
    if (poll()) { lastGood = millis(); everGood = true; }
    lastPoll = millis();
  }
  bool stale = !everGood || millis() - lastGood > STALE_MS;
  if (stale) {
    scrollLine("PARKING  --");
    return;
  }
  scrollLine(lines[current]);
  current = (current + 1) % lineCount;
}
