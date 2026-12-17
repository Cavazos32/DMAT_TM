
#include <WiFi.h>
#include <WebServer.h>
#include <Preferences.h>
#include <esp_random.h>
#include "config.h"
#include "page.h"
#include "../ErrorCode.h"
#include "../ForceFeedLease.h"

struct SideLive {
  PfSideParams cfg;
  uint32_t lastMs = 0;
  bool seen = false;
  uint8_t fault = FAULT_NONE;
  char state[8] = "idle";
  bool cylinder = false;
  bool holgura = false;
  bool tension = false;
  ForceFeedLease forceFeed;
  ForceFeedLease autoRearm;
  bool autoStop = false;
  bool standby = false;
  bool manualStopped = false;
  bool moving = false;
  bool autoControlSupported = false;
  uint32_t forceLinkId = 0;
  uint32_t forceLinkAt = 0;
  bool clearFault = false;
  bool emptyIdle = false;
  uint8_t holguraPhase = 0;
  bool clearEmptyIdle = true;
};

static WebServer server(80);
static Preferences gPrefs;
static bool wifiUp = false;
static uint32_t wifiRetryAt = 0;
static bool gFeedLock = true;
static SideLive liveL;
static SideLive liveR;
static constexpr uint32_t PF_AUTO_REARM_LIFETIME_MS = 1200;

static bool forceLinkFresh(const SideLive& live, uint32_t now) {
  return wifiUp && live.forceLinkId && (now - live.forceLinkAt < PF_FORCE_CONFIG_GAP_MS);
}

static uint32_t remainingForceFeed(const SideLive& live, uint32_t now) {
  return forceLinkFresh(live, now) ? live.forceFeed.remaining(now) : 0;
}

static void expireForceFeed(SideLive& live, uint32_t now) {
  if (!forceLinkFresh(live, now)) {
    live.forceLinkId = 0;
    live.autoRearm.cancel();
  }
  if (!live.autoRearm.remaining(now)) live.autoRearm.cancel();
  if (!remainingForceFeed(live, now)) live.forceFeed.cancel();
}

static uint32_t newForceId(uint32_t previous) {
  uint32_t id;
  do { id = esp_random(); } while (!id || id == previous);
  return id;
}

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
  if (p.rpm < 1.0f) p.rpm = 1.0f;
  if (p.rpm > 3000.0f) p.rpm = 3000.0f;
  if (p.pullerRpm < 1.0f) p.pullerRpm = 1.0f;
  if (p.pullerRpm > 300.0f) p.pullerRpm = 300.0f;
  if (p.settleMs < 10) p.settleMs = 10;
  if (p.settleMs > 500) p.settleMs = 500;
  if (p.onSec < 0.1f) p.onSec = 0.1f;
  if (p.onSec > 120.0f) p.onSec = 120.0f;
  if (p.emptyIdleMs < 1000) p.emptyIdleMs = 1000;
  if (p.emptyIdleMs > 20000) p.emptyIdleMs = 20000;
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
  j += ",\"empty_idle_ms\":";
  j += String(c.emptyIdleMs);
  j += "}";
}

static String slaveConfigJson(SideLive& live, uint32_t now) {
  String j;
  j.reserve(380);
  j += "{";
  appendCfg(j, live.cfg);
  j += ",\"feed_lock\":";
  j += gFeedLock ? "true" : "false";
  j += ",\"auto_stop\":";
  j += live.autoStop ? "true" : "false";
  const uint32_t rearmRemaining = live.autoStop ? 0 : live.autoRearm.remaining(now);
  j += ",\"auto_rearm_id\":";
  j += String(rearmRemaining ? live.autoRearm.id : 0);
  j += ",\"auto_rearm_ms\":";
  j += String(rearmRemaining);
  j += ",\"force_feed\":";
  const uint32_t remaining = remainingForceFeed(live, now);
  j += remaining ? "true" : "false";
  j += ",\"force_feed_id\":";
  j += String(remaining ? live.forceFeed.id : 0);
  j += ",\"force_feed_ms\":";
  j += String(remaining);
  j += ",\"clear_fault\":";
  j += live.clearFault ? "true" : "false";
  if (live.clearFault) live.clearFault = false;
  j += ",\"clear_empty_idle\":";
  j += live.clearEmptyIdle ? "true" : "false";
  j += "}";
  return j;
}

static uint8_t sideReportedFault(const SideLive& s) {
  return s.fault;
}

static bool sideEffectiveIdle(const SideLive& s) {
  return !s.moving && strcmp(s.state, "idle") == 0;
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
  const uint8_t faultCode = on ? sideReportedFault(s) : (uint8_t)FAULT_NONE;
  const SystemFault fault = (SystemFault)faultCode;
  j += "\"";
  j += name;
  j += "\":{\"online\":";
  j += on ? "true" : "false";
  j += ",\"state\":\"";
  j += s.state;
  j += "\",\"standby\":false";
  j += ",\"manual_stopped\":";
  j += on && s.manualStopped ? "true" : "false";
  j += ",\"moving\":";
  j += !on || !s.autoControlSupported ? "null" : (s.moving ? "true" : "false");
  j += ",\"fault\":";
  j += String(faultCode);
  j += ",\"error\":\"";
  j += pfFaultName(fault);
  j += "\",\"sensors\":{\"cylinder\":";
  j += s.cylinder ? "true" : "false";
  j += ",\"holgura\":";
  j += s.holgura ? "true" : "false";
  j += ",\"tension\":";
  j += s.tension ? "true" : "false";
  j += "},\"empty_idle\":";
  j += on && s.emptyIdle ? "true" : "false";
  j += ",\"holgura_phase\":";
  j += String(on ? s.holguraPhase : 0);
  j += ",";
  appendCfg(j, s.cfg);
  j += ",\"force_feed\":";
  j += remainingForceFeed(s, now) ? "true" : "false";
  j += "}";
}

static void fillStatusJson(String& j, bool serialEnvelope) {
  const uint32_t now = millis();
  const bool stable = masterStable(now);
  const bool ready = stable && gFeedLock;
  j.reserve(serialEnvelope ? 1800 : 1700);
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
    && a.onSec == b.onSec && a.emptyIdleMs == b.emptyIdleMs;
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
  snprintf(key, sizeof(key), "%c_idle", side);
  dst.emptyIdleMs = (uint16_t)gPrefs.getUShort(key, dst.emptyIdleMs);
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
  snprintf(key, sizeof(key), "%c_idle", side);
  gPrefs.putUShort(key, src.emptyIdleMs);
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
  const int st = body.indexOf("\"state\":\"");
  if (st >= 0) {
    const String name = body.substring(st + 9, body.indexOf('"', st + 9));
    if (name == "idle" || name == "busy" || name == "error" || name == "standby") {
      strncpy(live->state, name == "standby" ? "idle" : name.c_str(), sizeof(live->state) - 1);
      live->state[sizeof(live->state) - 1] = 0;
    }
  }
  live->standby = false;
  live->manualStopped = false;
  live->moving = false;
  bool ignoredStandby = false;
  const bool hasStandby = jsonBool(body, "standby", ignoredStandby);
  const bool hasManualStop = jsonBool(body, "manual_stopped", live->manualStopped);
  const bool hasMoving = jsonBool(body, "moving", live->moving);
  jsonBool(body, "empty_idle", live->emptyIdle);
  float phaseN = 0;
  if (jsonNum(body, "holgura_phase", phaseN)) {
    if (phaseN < 0) phaseN = 0;
    if (phaseN > 3) phaseN = 3;
    live->holguraPhase = (uint8_t)phaseN;
  }
  live->autoControlSupported = hasStandby && hasManualStop && hasMoving;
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
  if (jsonNum(body, "empty_idle_ms", v)) { cfg.emptyIdleMs = (uint16_t)v; any = true; }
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
  const uint32_t now = millis();
  expireForceFeed(*live, now);
  uint32_t linkId = 0;
  if (server.hasArg("force_link")) {
    const String key = server.arg("force_link");
    char* end = nullptr;
    if (key.length() && key[0] >= '0' && key[0] <= '9') {
      const unsigned long value = strtoul(key.c_str(), &end, 10);
      if (end && !*end) linkId = (uint32_t)value;
    }
  }
  if (linkId != live->forceLinkId || !linkId) {
    live->forceFeed.cancel();
    live->autoRearm.cancel();
  }
  live->forceLinkId = linkId;
  live->forceLinkAt = now;
  server.send(200, "application/json", slaveConfigJson(*live, now));
}

static const char* autoTarget(const String& body) {
  const int at = body.indexOf("\"side\":\"");
  if (at < 0) return body.indexOf("\"side\":") < 0 ? "RL" : nullptr;
  const char first = body.charAt(at + 8);
  const char second = body.charAt(at + 9);
  if (first == 'L' && second == '"') return "L";
  if (first == 'R' && second == '"') return "R";
  if (first == 'R' && second == 'L' && body.charAt(at + 10) == '"') return "RL";
  return nullptr;
}

static bool canRearm(const SideLive& live, uint32_t now) {
  return sideOnline(live, now) && forceLinkFresh(live, now) && live.autoControlSupported;
}

static void requestAutoRearm(SideLive& live, uint32_t now, bool clearEmptyIdle) {
  live.autoStop = false;
  live.clearEmptyIdle = clearEmptyIdle;
  live.autoRearm.begin(newForceId(live.autoRearm.id), now, PF_AUTO_REARM_LIFETIME_MS);
}

static void replySetFeedLockSerial(const String& body) {
  bool locked = true, rearm = false, clearEmptyIdle = true;
  if (!jsonBool(body, "locked", locked) ||
      (body.indexOf("\"rearm\":") >= 0 && !jsonBool(body, "rearm", rearm))) {
    Serial.println(F("{\"op\":\"set_feed_lock\",\"ok\":false}"));
    return;
  }
  if (body.indexOf("\"clear_empty_idle\":") >= 0)
    jsonBool(body, "clear_empty_idle", clearEmptyIdle);
  const char* target = rearm ? autoTarget(body) : "RL";
  const uint32_t now = millis();
  if (rearm && (!target || (strchr(target, 'L') && !canRearm(liveL, now)) ||
                (strchr(target, 'R') && !canRearm(liveR, now)))) {
    gFeedLock = true;
    Serial.println(F("{\"op\":\"set_feed_lock\",\"ok\":false,\"locked\":true}"));
    return;
  }
  gFeedLock = locked;
  if (rearm) {
    if (strchr(target, 'L')) requestAutoRearm(liveL, now, clearEmptyIdle);
    if (strchr(target, 'R')) requestAutoRearm(liveR, now, clearEmptyIdle);
  } else if (locked) {
    liveL.autoRearm.cancel();
    liveR.autoRearm.cancel();
  }
  Serial.print(F("{\"op\":\"set_feed_lock\",\"ok\":true,\"locked\":"));
  Serial.print(gFeedLock ? "true" : "false");
  if (rearm) {
    Serial.print(F(",\"rearm\":true,\"side\":\""));
    Serial.print(target);
    Serial.print(F("\""));
  }
  Serial.println(F("}"));
}

static void latchAutoStop(SideLive& live) {
  live.autoStop = true;
  live.autoRearm.cancel();
  live.forceFeed.cancel();
}

static void replyStopFeedSerial(const String& body) {
  const char* target = autoTarget(body);
  if (!target) {
    Serial.println(F("{\"op\":\"stop_feed\",\"ok\":false}"));
    return;
  }
  if (strchr(target, 'L')) latchAutoStop(liveL);
  if (strchr(target, 'R')) latchAutoStop(liveR);
  if (strcmp(target, "RL") == 0) gFeedLock = true;
  Serial.print(F("{\"op\":\"stop_feed\",\"ok\":true,\"side\":\""));
  Serial.print(target);
  Serial.println(F("\"}"));
}

static void printForceReply(const char* op, bool ok, char side, bool on) {
  Serial.print(F("{\"op\":\""));
  Serial.print(op);
  Serial.print(ok ? F("\",\"ok\":true") : F("\",\"ok\":false"));
  if (ok) {
    Serial.print(F(",\"side\":\""));
    Serial.print(side);
    Serial.print(F("\",\"on\":"));
    Serial.print(on ? "true" : "false");
  }
  Serial.println(F("}"));
}

static void replySetForceSerial(const String& body, bool leased) {
  const char* op = leased ? "set_force_feed_lease" : "set_force_feed";
  char side = 0;
  if (!jsonSide(body, side)) {
    printForceReply(op, false, 0, false);
    return;
  }
  SideLive* live = sideLive(side);
  if (!live) {
    printForceReply(op, false, 0, false);
    return;
  }
  bool on = false;
  if (!jsonBool(body, "on", on) || (on && !leased)) {
    printForceReply(op, false, 0, false);
    return;
  }
  bool renew = false;
  jsonBool(body, "renew", renew);
  const uint32_t now = millis();
  expireForceFeed(*live, now);
  if (!on) {
    live->forceFeed.cancel();
  } else if (live->autoStop || !sideOnline(*live, now) || !forceLinkFresh(*live, now) ||
             (renew && !remainingForceFeed(*live, now))) {
    live->forceFeed.cancel();
    printForceReply(op, false, 0, false);
    return;
  } else {
    const uint32_t id = renew ? live->forceFeed.id : newForceId(live->forceFeed.id);
    live->forceFeed.begin(id, now, PF_FORCE_MASTER_MS);
  }
  printForceReply(op, true, side, on);
}

static void replyClearFaultSerial() {
  liveL.clearFault = true;
  liveR.clearFault = true;
  Serial.println(F("{\"op\":\"clear_fault\",\"ok\":true}"));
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
  if (strstr(line, "\"op\":\"stop_feed\"")) {
    replyStopFeedSerial(String(line));
    return;
  }
  if (strstr(line, "\"op\":\"set_force_feed\"")) {
    replySetForceSerial(String(line), false);
    return;
  }
  if (strstr(line, "\"op\":\"set_force_feed_lease\"")) {
    replySetForceSerial(String(line), true);
    return;
  }
  if (strstr(line, "\"op\":\"clear_fault\"")) {
    replyClearFaultSerial();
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
  wifiPoll();
  const uint32_t now = millis();
  expireForceFeed(liveL, now);
  expireForceFeed(liveR, now);
  pollSerial();
  server.handleClient();
  delay(2);
}
