// Maestro: guarda y reparte parámetros (NVS).
// Edición solo desde HMI (serial set_config). Persisten hasta el próximo Guardar.
// Cada lado hace POST /api/status y GET /api/config de sus parámetros.

#include <WiFi.h>
#include <WebServer.h>
#include <Preferences.h>
#include "config.h"
#include "page.h"
#include "../ErrorCode.h"

struct SideLive {
  PfSideParams cfg;
  uint32_t lastMs = 0;
  bool seen = false;
  uint8_t fault = FAULT_NONE;
  char state[8] = "idle";
  bool cylinder = false;
  bool holgura = false;
  bool tension = false;
  bool forceFeed = false;
  bool clearFault = false;  // pulso one-shot hacia el lado (Reset HMI)
  // ColorApi: pedido pendiente hasta que el lado reporte done==seq.
  uint16_t colorSeq = 0;
  uint8_t colorOp = 0;   // 1=select 2=calibrate 3=trigger
  uint8_t colorId = 1;
  bool colorConnected = false;
  uint8_t colorActive = 1;
  uint16_t colorCal = 0;
  uint16_t colorDone = 0;
  uint8_t colorLastOp = 0;
  bool colorOk = false;
  bool colorGood = false;
  bool colorLastValid = false;
  float colorR = 0, colorG = 0, colorB = 0;
  float colorClear = 0, colorTransp = 0;
  bool colorRefValid = false;
  float colorRefR = 0, colorRefG = 0, colorRefB = 0;
  float colorRefClear = 0, colorRefTransp = 0;
};

static WebServer server(80);
static Preferences gPrefs;
static bool wifiUp = false;
static uint32_t wifiRetryAt = 0;
static bool gFeedLock = true;
static SideLive liveL;
static SideLive liveR;

static SideLive* sideLive(char side) {
  if (side == 'L' || side == 'l') return &liveL;
  if (side == 'R' || side == 'r') return &liveR;
  return nullptr;
}

static void wifiStart() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.setHostname(OTA_HOSTNAME);
  if (!WiFi.config(PF_MASTER_STA_IP, PF_MASTER_STA_GW, PF_MASTER_STA_MASK, PF_MASTER_STA_GW))
    Serial.println("[MASTER] WiFi.config() fallo");
  WiFi.begin(PF_MASTER_WIFI_SSID, PF_MASTER_WIFI_PASS);
  wifiRetryAt = millis() + 10000;
}

static void wifiPoll() {
  const wl_status_t st = WiFi.status();
  const bool up = st == WL_CONNECTED;
  if (up != wifiUp) {
    wifiUp = up;
    if (up)
      Serial.printf("[MASTER] WiFi On %s\n", WiFi.localIP().toString().c_str());
    else
      Serial.println("[MASTER] WiFi Off");
  }
  if (up) return;
  if ((int32_t)(millis() - wifiRetryAt) < 0) return;
  wifiRetryAt = millis() + 10000;
  if (st == WL_IDLE_STATUS) return;
  WiFi.disconnect();
  WiFi.begin(PF_MASTER_WIFI_SSID, PF_MASTER_WIFI_PASS);
}

static void clampSide(PfSideParams& p) {
  // RPM de salida. Puller 10:1 → techo salida 300 (eje 3000).
  if (p.rpm < 1.0f) p.rpm = 1.0f;
  if (p.rpm > 3000.0f) p.rpm = 3000.0f;
  if (p.pullerRpm < 1.0f) p.pullerRpm = 1.0f;
  if (p.pullerRpm > 300.0f) p.pullerRpm = 300.0f;
  if (p.settleMs < 10) p.settleMs = 10;
  if (p.settleMs > 500) p.settleMs = 500;
  if (p.onSec < 0.1f) p.onSec = 0.1f;
  if (p.onSec > 120.0f) p.onSec = 120.0f;
}

static bool jsonNum(const String& j, const char* key, float& out) {
  const String needle = String("\"") + key + "\":";
  const int i = j.indexOf(needle);
  if (i < 0) return false;
  out = j.substring(i + needle.length()).toFloat();
  return true;
}

static bool jsonBool(const String& j, const char* key, bool& out) {
  const String needle = String("\"") + key + "\":";
  const int i = j.indexOf(needle);
  if (i < 0) return false;
  const int at = i + needle.length();
  if (j.startsWith("true", at)) { out = true; return true; }
  if (j.startsWith("false", at)) { out = false; return true; }
  return false;
}

static bool jsonSide(const String& j, char& side) {
  const int i = j.indexOf("\"side\":\"");
  if (i < 0) return false;
  const char c = j.charAt(i + 8);
  if (c == 'L' || c == 'l') { side = 'L'; return true; }
  if (c == 'R' || c == 'r') { side = 'R'; return true; }
  return false;
}

static void appendFloat(String& j, float v, uint8_t dec) {
  char b[20];
  snprintf(b, sizeof(b), dec == 2 ? "%.2f" : "%.1f", v);
  j += b;
}

static void appendCfg(String& j, const PfSideParams& c) {
  j += "\"cfg\":{\"rpm\":";
  appendFloat(j, c.rpm, 1);
  j += ",\"puller_rpm\":";
  appendFloat(j, c.pullerRpm, 1);
  j += ",\"settle_ms\":";
  j += String(c.settleMs);
  j += ",\"on_s\":";
  appendFloat(j, c.onSec, 2);
  j += "}";
}

static String slaveConfigJson(SideLive& live) {
  String j;
  j.reserve(340);
  j += "{";
  appendCfg(j, live.cfg);
  j += ",\"feed_lock\":";
  j += gFeedLock ? "true" : "false";
  j += ",\"force_feed\":";
  j += live.forceFeed ? "true" : "false";
  j += ",\"clear_fault\":";
  j += live.clearFault ? "true" : "false";
  // One-shot: se entrega en este GET y se apaga.
  if (live.clearFault) live.clearFault = false;
  // Color: reenviar hasta ack (done == seq).
  if (live.colorOp != 0 && live.colorDone != live.colorSeq) {
    j += ",\"color_seq\":";
    j += String(live.colorSeq);
    j += ",\"color_op\":";
    j += String(live.colorOp);
    j += ",\"color_id\":";
    j += String(live.colorId);
  }
  j += "}";
  return j;
}

static uint8_t sideReportedFault(const SideLive& s) {
  return s.fault;
}

static bool sideEffectiveIdle(const SideLive& s) {
  return strcmp(s.state, "idle") == 0;
}

static bool masterStable(uint32_t now) {
  if (!sideOnline(liveL, now) || !sideOnline(liveR, now)) return false;
  if (sideReportedFault(liveL) != FAULT_NONE || sideReportedFault(liveR) != FAULT_NONE) return false;
  if (!sideEffectiveIdle(liveL) || !sideEffectiveIdle(liveR)) return false;
  return true;
}

static void emitPfFault(char side, uint8_t fault) {
  Serial.print(F("{\"op\":\"pf_fault\",\"side\":\""));
  Serial.print(side);
  Serial.print(F("\",\"fault\":"));
  Serial.print(fault);
  Serial.println(F("}"));
}

static bool sideOnline(const SideLive& s, uint32_t now) {
  return s.seen && (uint32_t)(now - s.lastMs) < 4000;
}

static void appendSide(String& j, const char* name, const SideLive& s, uint32_t now) {
  const bool on = sideOnline(s, now);
  const uint8_t faultCode = sideReportedFault(s);
  const SystemFault fault = (SystemFault)faultCode;
  j += "\"";
  j += name;
  j += "\":{\"online\":";
  j += on ? "true" : "false";
  j += ",\"state\":\"";
  j += s.state;
  j += "\",\"fault\":";
  j += String(faultCode);
  j += ",\"error\":\"";
  j += pfFaultName(fault);
  j += "\",\"sensors\":{\"cylinder\":";
  j += s.cylinder ? "true" : "false";
  j += ",\"holgura\":";
  j += s.holgura ? "true" : "false";
  j += ",\"tension\":";
  j += s.tension ? "true" : "false";
  j += "},\"color\":{\"connected\":";
  j += s.colorConnected ? "true" : "false";
  j += ",\"active\":";
  j += String(s.colorActive);
  j += ",\"cal\":";
  j += String(s.colorCal);
  j += ",\"done\":";
  j += String(s.colorDone);
  j += ",\"op\":";
  j += String(s.colorLastOp);
  j += ",\"ok\":";
  j += s.colorOk ? "true" : "false";
  j += ",\"good\":";
  j += s.colorGood ? "true" : "false";
  j += ",\"last\":";
  j += s.colorLastValid ? "true" : "false";
  j += ",\"r\":";
  appendFloat(j, s.colorR, 1);
  j += ",\"g\":";
  appendFloat(j, s.colorG, 1);
  j += ",\"b\":";
  appendFloat(j, s.colorB, 1);
  j += ",\"clear\":";
  appendFloat(j, s.colorClear, 1);
  j += ",\"transp\":";
  appendFloat(j, s.colorTransp, 1);
  j += ",\"ref\":";
  j += s.colorRefValid ? "true" : "false";
  j += ",\"ref_r\":";
  appendFloat(j, s.colorRefR, 1);
  j += ",\"ref_g\":";
  appendFloat(j, s.colorRefG, 1);
  j += ",\"ref_b\":";
  appendFloat(j, s.colorRefB, 1);
  j += ",\"ref_clear\":";
  appendFloat(j, s.colorRefClear, 1);
  j += ",\"ref_transp\":";
  appendFloat(j, s.colorRefTransp, 1);
  j += "},";
  appendCfg(j, s.cfg);
  j += ",\"force_feed\":";
  j += s.forceFeed ? "true" : "false";
  j += "}";
}

static void fillStatusJson(String& j, bool serialEnvelope) {
  const uint32_t now = millis();
  const bool stable = masterStable(now);
  const bool ready = stable && gFeedLock;
  j.reserve(serialEnvelope ? 1600 : 1500);
  if (serialEnvelope) {
    j += "{\"op\":\"status\",\"mcu\":\"prefeeder\",";
    j += "\"feed_lock\":";
    j += gFeedLock ? "true" : "false";
    j += ",\"stable\":";
    j += stable ? "true" : "false";
    j += ",\"ready\":";
    j += ready ? "true" : "false";
    j += ",";
  } else {
    j += "{\"feed_lock\":";
    j += gFeedLock ? "true" : "false";
    j += ",\"stable\":";
    j += stable ? "true" : "false";
    j += ",\"ready\":";
    j += ready ? "true" : "false";
    j += ",";
  }
  appendSide(j, "L", liveL, now);
  j += ",";
  appendSide(j, "R", liveR, now);
  j += "}";
}

static void sendStatus() {
  String j;
  fillStatusJson(j, false);
  server.send(200, "application/json", j);
}

static bool cfgSame(const PfSideParams& a, const PfSideParams& b) {
  return a.rpm == b.rpm && a.pullerRpm == b.pullerRpm && a.settleMs == b.settleMs
    && a.onSec == b.onSec;
}

static void cfgLoadNvsSide(char side, PfSideParams& dst) {
  char key[12];
  snprintf(key, sizeof(key), "%c_rpm", side);
  dst.rpm = gPrefs.getFloat(key, dst.rpm);
  snprintf(key, sizeof(key), "%c_puller", side);
  dst.pullerRpm = gPrefs.getFloat(key, dst.pullerRpm);
  snprintf(key, sizeof(key), "%c_settle", side);
  dst.settleMs = (uint16_t)gPrefs.getUShort(key, dst.settleMs);
  snprintf(key, sizeof(key), "%c_on", side);
  dst.onSec = gPrefs.getFloat(key, dst.onSec);
}

static void cfgSaveNvsSide(char side, const PfSideParams& src) {
  char key[12];
  snprintf(key, sizeof(key), "%c_rpm", side);
  gPrefs.putFloat(key, src.rpm);
  snprintf(key, sizeof(key), "%c_puller", side);
  gPrefs.putFloat(key, src.pullerRpm);
  snprintf(key, sizeof(key), "%c_settle", side);
  gPrefs.putUShort(key, src.settleMs);
  snprintf(key, sizeof(key), "%c_on", side);
  gPrefs.putFloat(key, src.onSec);
}

static void cfgLoadNvs() {
  liveL.cfg = PF_PARAMS_L;
  liveR.cfg = PF_PARAMS_R;
  if (!gPrefs.begin("pfmaster", true)) return;
  cfgLoadNvsSide('L', liveL.cfg);
  cfgLoadNvsSide('R', liveR.cfg);
  gPrefs.end();
  clampSide(liveL.cfg);
  clampSide(liveR.cfg);
}

static void cfgSaveNvs(char side, const PfSideParams& cfg) {
  if (side != 'L' && side != 'R') return;
  if (!gPrefs.begin("pfmaster", false)) return;
  cfgSaveNvsSide(side, cfg);
  gPrefs.end();
}

static bool applyCfgToSide(SideLive* live, char side, PfSideParams& cfg, bool& changed) {
  if (!live) return false;
  clampSide(cfg);
  changed = !cfgSame(live->cfg, cfg);
  if (changed) {
    live->cfg = cfg;
    cfgSaveNvs(side, live->cfg);
  }
  return true;
}

static void handleStatusPost() {
  if (!server.hasArg("plain")) {
    server.send(400, "text/plain", "json");
    return;
  }
  const String body = server.arg("plain");
  char side = 0;
  if (!jsonSide(body, side)) {
    server.send(400, "text/plain", "side");
    return;
  }
  SideLive* live = sideLive(side);
  if (!live) {
    server.send(404, "text/plain", "side");
    return;
  }
  const uint8_t prevReported = sideReportedFault(*live);
  float faultN = 0;
  if (jsonNum(body, "fault", faultN)) live->fault = (uint8_t)faultN;
  bool bit = false;
  const int si = body.indexOf("\"sensors\":");
  if (si >= 0) {
    const String sen = body.substring(si);
    if (jsonBool(sen, "cylinder", bit)) live->cylinder = bit;
    if (jsonBool(sen, "holgura", bit)) live->holgura = bit;
    if (jsonBool(sen, "tension", bit)) live->tension = bit;
  } else {
    if (jsonBool(body, "cylinder", bit)) live->cylinder = bit;
    if (jsonBool(body, "holgura", bit)) live->holgura = bit;
    if (jsonBool(body, "tension", bit)) live->tension = bit;
  }
  const int ci = body.indexOf("\"color\":");
  if (ci >= 0) {
    const String col = body.substring(ci);
    if (jsonBool(col, "connected", bit)) live->colorConnected = bit;
    float n = 0;
    if (jsonNum(col, "active", n)) live->colorActive = (uint8_t)n;
    if (jsonNum(col, "cal", n)) live->colorCal = (uint16_t)n;
    if (jsonNum(col, "done", n)) live->colorDone = (uint16_t)n;
    if (jsonNum(col, "op", n)) live->colorLastOp = (uint8_t)n;
    if (jsonBool(col, "ok", bit)) live->colorOk = bit;
    if (jsonBool(col, "good", bit)) live->colorGood = bit;
    if (jsonBool(col, "last", bit)) live->colorLastValid = bit;
    if (jsonNum(col, "r", n)) live->colorR = n;
    if (jsonNum(col, "g", n)) live->colorG = n;
    if (jsonNum(col, "b", n)) live->colorB = n;
    if (jsonNum(col, "clear", n)) live->colorClear = n;
    if (jsonNum(col, "transp", n)) live->colorTransp = n;
    if (jsonBool(col, "ref", bit)) live->colorRefValid = bit;
    if (jsonNum(col, "ref_r", n)) live->colorRefR = n;
    if (jsonNum(col, "ref_g", n)) live->colorRefG = n;
    if (jsonNum(col, "ref_b", n)) live->colorRefB = n;
    if (jsonNum(col, "ref_clear", n)) live->colorRefClear = n;
    if (jsonNum(col, "ref_transp", n)) live->colorRefTransp = n;
    if (live->colorOp != 0 && live->colorDone == live->colorSeq) live->colorOp = 0;
  }
  const int st = body.indexOf("\"state\":\"");
  if (st >= 0) {
    const String name = body.substring(st + 9, body.indexOf('"', st + 9));
    if (name == "idle" || name == "busy" || name == "error") {
      strncpy(live->state, name.c_str(), sizeof(live->state) - 1);
      live->state[sizeof(live->state) - 1] = 0;
    }
  }
  if (live->fault != FAULT_NONE) strncpy(live->state, "error", sizeof(live->state));
  live->lastMs = millis();
  live->seen = true;
  const uint8_t reported = sideReportedFault(*live);
  if (reported != prevReported) emitPfFault(side, reported);
  server.send(200, "text/plain", "ok");
}

static bool readCfg(const String& body, PfSideParams& cfg) {
  float v = 0;
  bool any = false;
  if (jsonNum(body, "rpm", v)) { cfg.rpm = v; any = true; }
  if (jsonNum(body, "puller_rpm", v)) { cfg.pullerRpm = v; any = true; }
  if (jsonNum(body, "settle_ms", v)) { cfg.settleMs = (uint16_t)v; any = true; }
  if (jsonNum(body, "on_s", v)) { cfg.onSec = v; any = true; }
  if (any) clampSide(cfg);
  return any;
}

static void handleConfigGet() {
  if (!server.hasArg("side")) {
    server.send(400, "text/plain", "side");
    return;
  }
  SideLive* live = sideLive(server.arg("side").charAt(0));
  if (!live) {
    server.send(404, "text/plain", "side");
    return;
  }
  server.send(200, "application/json", slaveConfigJson(*live));
}

static void replySetFeedLockSerial(const String& body) {
  bool locked = gFeedLock;
  if (jsonBool(body, "locked", locked)) gFeedLock = locked;
  Serial.print(F("{\"op\":\"set_feed_lock\",\"ok\":true,\"locked\":"));
  Serial.print(gFeedLock ? "true" : "false");
  Serial.println(F("}"));
}

static void replySetForceSerial(const String& body) {
  char side = 0;
  if (!jsonSide(body, side)) {
    Serial.println(F("{\"op\":\"set_force_feed\",\"ok\":false}"));
    return;
  }
  SideLive* live = sideLive(side);
  if (!live) {
    Serial.println(F("{\"op\":\"set_force_feed\",\"ok\":false}"));
    return;
  }
  bool on = false;
  if (!jsonBool(body, "on", on)) {
    Serial.println(F("{\"op\":\"set_force_feed\",\"ok\":false}"));
    return;
  }
  live->forceFeed = on;
  Serial.print(F("{\"op\":\"set_force_feed\",\"ok\":true,\"side\":\""));
  Serial.print(side);
  Serial.print(F("\",\"on\":"));
  Serial.print(on ? "true" : "false");
  Serial.println(F("}"));
}

static void replyClearFaultSerial() {
  liveL.clearFault = true;
  liveR.clearFault = true;
  Serial.println(F("{\"op\":\"clear_fault\",\"ok\":true}"));
}

static uint8_t parseColorAction(const String& body) {
  if (body.indexOf("\"action\":\"select\"") >= 0) return 1;
  if (body.indexOf("\"action\":\"calibrate\"") >= 0) return 2;
  if (body.indexOf("\"action\":\"trigger\"") >= 0) return 3;
  return 0;
}

static void replyColorCmdSerial(const String& body) {
  char side = 0;
  if (!jsonSide(body, side)) {
    Serial.println(F("{\"op\":\"color_cmd\",\"ok\":false,\"error\":\"side\"}"));
    return;
  }
  SideLive* live = sideLive(side);
  if (!live) {
    Serial.println(F("{\"op\":\"color_cmd\",\"ok\":false,\"error\":\"side\"}"));
    return;
  }
  const uint8_t op = parseColorAction(body);
  if (!op) {
    Serial.println(F("{\"op\":\"color_cmd\",\"ok\":false,\"error\":\"action\"}"));
    return;
  }
  float idN = 1;
  jsonNum(body, "id", idN);
  uint8_t id = (uint8_t)idN;
  if (id < 1 || id > 10) {
    Serial.println(F("{\"op\":\"color_cmd\",\"ok\":false,\"error\":\"id\"}"));
    return;
  }
  live->colorSeq = (uint16_t)(live->colorSeq + 1);
  if (live->colorSeq == 0) live->colorSeq = 1;
  live->colorOp = op;
  live->colorId = id;
  Serial.print(F("{\"op\":\"color_cmd\",\"ok\":true,\"side\":\""));
  Serial.print(side);
  Serial.print(F("\",\"action\":\""));
  Serial.print(op == 1 ? "select" : (op == 2 ? "calibrate" : "trigger"));
  Serial.print(F("\",\"id\":"));
  Serial.print(id);
  Serial.print(F(",\"seq\":"));
  Serial.print(live->colorSeq);
  Serial.println(F("}"));
}

// --- Serial hacia el orquestador (JSON por línea, como Motion/PLC/Andon) ---

static char gSerialLine[768];
static size_t gSerialLineLen = 0;

static void printSerialStatus() {
  String j;
  fillStatusJson(j, true);
  Serial.println(j);
}

static void handleSetConfigSerial(const String& body) {
  char side = 0;
  if (!jsonSide(body, side) && body.indexOf("\"side\":") < 0) {
    Serial.println(F("{\"op\":\"set_config\",\"ok\":false}"));
    return;
  }
  SideLive* live = sideLive(side);
  if (!live) {
    Serial.println(F("{\"op\":\"set_config\",\"ok\":false}"));
    return;
  }
  PfSideParams next = live->cfg;
  if (!readCfg(body, next)) {
    Serial.print(F("{\"op\":\"set_config\",\"ok\":true,\"side\":\""));
    Serial.print(side);
    Serial.println(F("\",\"changed\":false}"));
    return;
  }
  bool changed = false;
  applyCfgToSide(live, side, next, changed);
  if (changed)
    Serial.printf("[MASTER] config %c rpm %.1f (serial/nvs)\n", side, live->cfg.rpm);
  Serial.print(F("{\"op\":\"set_config\",\"ok\":true,\"side\":\""));
  Serial.print(side);
  Serial.print(F("\",\"changed\":"));
  Serial.print(changed ? "true" : "false");
  Serial.println(F("}"));
}

static void handleSerialLine(char* line) {
  while (*line == ' ' || *line == '\t') line++;
  if (*line == '\0') return;

  if (strstr(line, "\"op\":\"status\"")) {
    printSerialStatus();
    return;
  }
  if (strstr(line, "\"op\":\"set_config\"")) {
    handleSetConfigSerial(String(line));
    return;
  }
  if (strstr(line, "\"op\":\"ping\"")) {
    Serial.println(F("{\"op\":\"pong\",\"mcu\":\"prefeeder\"}"));
    return;
  }
  if (strstr(line, "\"op\":\"set_feed_lock\"")) {
    replySetFeedLockSerial(String(line));
    return;
  }
  if (strstr(line, "\"op\":\"set_force_feed\"")) {
    replySetForceSerial(String(line));
    return;
  }
  if (strstr(line, "\"op\":\"clear_fault\"")) {
    replyClearFaultSerial();
    return;
  }
  if (strstr(line, "\"op\":\"color_cmd\"")) {
    replyColorCmdSerial(String(line));
    return;
  }

  Serial.println(F("{\"op\":\"error\",\"msg\":\"unknown_command\"}"));
}

static void pollSerial() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      gSerialLine[gSerialLineLen] = '\0';
      handleSerialLine(gSerialLine);
      gSerialLineLen = 0;
      continue;
    }
    if (gSerialLineLen + 1 < sizeof(gSerialLine)) {
      gSerialLine[gSerialLineLen++] = c;
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println(F("{\"op\":\"boot\",\"mcu\":\"prefeeder\"}"));
  Serial.println("[MASTER] PreFeeder Master boot");
  cfgLoadNvs();
  Serial.printf("[MASTER] cfg L rpm %.1f puller %.1f | R rpm %.1f puller %.1f\n",
                liveL.cfg.rpm, liveL.cfg.pullerRpm, liveR.cfg.rpm, liveR.cfg.pullerRpm);
  wifiStart();
  server.on("/", HTTP_GET, []() {
    server.send(200, "text/plain", "prefeeder-master");
  });
  server.on(PF_HTTP_STATUS, HTTP_GET, sendStatus);
  server.on(PF_HTTP_STATUS, HTTP_POST, handleStatusPost);
  server.on(PF_HTTP_CONFIG, HTTP_GET, handleConfigGet);
  server.on("/ping", HTTP_GET, []() { server.send(200, "text/plain", "pong"); });
  server.begin();
}

void loop() {
  pollSerial();
  server.handleClient();
  wifiPoll();
  delay(2);
}
