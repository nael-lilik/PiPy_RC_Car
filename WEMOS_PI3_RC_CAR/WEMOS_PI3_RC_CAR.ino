#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESPAsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <LittleFS.h>
#include <ArduinoJson.h>
#include <SoftwareSerial.h>

// ===== WiFi AP config =====
const char* ssid = "ESP-RC";
const char* password = "12345678";

AsyncWebServer server(80);
AsyncWebSocket ws("/ws");

// D1..D8 (change if your wiring differs)
uint8_t pinList[8] = {D1, D2, D3, D4, D5, D6, D7, D8};

bool modePWM[8] = {true, true, true, true, false, false, false, false};
int16_t chValue[8] = {0,0,0,0,0,0,0,0};

// ===== UART + Bluetooth (HC-05/HC-06) config =====
SoftwareSerial btSerial(D7, D8); // RX, TX (ubah sesuai pin ESP8266)

void applyChannel(uint8_t ch, uint16_t value) {
  if (ch >= 8) return;
  chValue[ch] = value;
  if (modePWM[ch]) {
    analogWrite(pinList[ch], value);
  } else {
    // Relay mode: threshold at mid
    digitalWrite(pinList[ch], value >= 512 ? HIGH : LOW);
  }

  // Cetak semua channel untuk Serial Plotter
  for (int i = 0; i < 8; i++) {
    Serial.print(chValue[i]);
    if (i < 7) Serial.print(' ');
  }
  Serial.println();
}

void broadcastState() {
  StaticJsonDocument<256> doc;
  doc["t"] = "state";
  JsonArray v = doc.createNestedArray("values");
  for (int i = 0; i < 8; i++) v.add(chValue[i]);
  String out;
  serializeJson(doc, out);

  ws.textAll(out);    // kirim ke WebSocket
  Serial.println(out); // kirim ke UART
  btSerial.println(out); // kirim ke Bluetooth
}

void sendHello(AsyncWebSocketClient* client) {
  StaticJsonDocument<256> doc;
  doc["t"] = "hello";
  JsonArray m = doc.createNestedArray("modes");
  for (int i = 0; i < 8; i++) m.add(modePWM[i]);
  JsonArray v = doc.createNestedArray("values");
  for (int i = 0; i < 8; i++) v.add(chValue[i]);
  String out;
  serializeJson(doc, out);
  client->text(out);
}

void handleControl(int ch, int val) {
  if (ch >= 0 && ch < 8) {
    val = constrain(val, 0, 1023);
    applyChannel((uint8_t)ch, (uint16_t)val);
    broadcastState();
  }
}

void handleMessageJson(const char* json) {
  StaticJsonDocument<256> doc;
  DeserializationError err = deserializeJson(doc, json);
  if (err) return;

  const char* t = doc["t"] | "";
  if (strcmp(t, "control") == 0) {
    int ch = doc["ch"] | -1;
    int val = doc["val"] | 0;
    handleControl(ch, val);
  } else if (strcmp(t, "mode") == 0) {
    int ch = doc["ch"] | -1;
    bool m = doc["mode"] | false;
    if (ch >= 0 && ch < 8) {
      modePWM[ch] = m;
      applyChannel((uint8_t)ch, 0);
      StaticJsonDocument<128> resp;
      resp["t"] = "modes";
      JsonArray arr = resp.createNestedArray("m");
      for (int i = 0; i < 8; i++) arr.add(modePWM[i]);
      String out; serializeJson(resp, out);
      ws.textAll(out);
      Serial.println(out);
      btSerial.println(out);
    }
  }
}

void handleMessage(void *arg, uint8_t *data, size_t len) {
  AwsFrameInfo *info = (AwsFrameInfo*)arg;
  if (!(info->final && info->index == 0 && info->len == len && info->opcode == WS_TEXT)) return;
  data[len] = 0;
  handleMessageJson((char*)data);
}

void onEvent(AsyncWebSocket *server, AsyncWebSocketClient *client, AwsEventType type,
             void *arg, uint8_t *data, size_t len) {
  switch (type) {
    case WS_EVT_CONNECT:
      sendHello(client);
      break;
    case WS_EVT_DATA:
      handleMessage(arg, data, len);
      break;
    default:
      break;
  }
}

void setup() {
  Serial.begin(115200);
  btSerial.begin(9600); // Bluetooth baudrate (ubah sesuai modul)

  Serial.println("\n[BOOT] ESP RC Controller starting...");

  // Configure pins
  for (int i = 0; i < 8; i++) {
    pinMode(pinList[i], OUTPUT);
    analogWrite(pinList[i], 0);
    digitalWrite(pinList[i], LOW);
  }

  if (!LittleFS.begin()) {
    Serial.println("[FS] LittleFS mount failed!");
  } else {
    Serial.println("[FS] LittleFS mounted.");
  }

  WiFi.softAP(ssid, password);

  server.serveStatic("/", LittleFS, "/").setDefaultFile("index.html");
  ws.onEvent(onEvent);
  server.addHandler(&ws);
  server.begin();
  Serial.println("[HTTP] Server started at http://192.168.4.1");
}

void loop() {
  if (Serial.available()) {
    String input = Serial.readStringUntil('\n');
    handleMessageJson(input.c_str());
  }
  if (btSerial.available()) {
    String input = btSerial.readStringUntil('\n');
    handleMessageJson(input.c_str());
  }
}
