// Lado L o R según config.h. El ciclo es local.
// Al maestro: POST del estado cuando cambia, GET de los parámetros.

#include "config.h"
#include "ErrorCode.h"
#include "ColorApi.h"
#include <HTTPClient.h>
#include "MotorControl.h"
#include <WiFi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

struct SensorSnapshot {
  bool holguraOn = false;
  bool tensionOn = false;   // límite de tensión activo
  bool cylinderOpen = false;
};

struct FeedParams {
  float rpm = FEED_RPM;
  float pullerRpm = PULLER_RPM;
  uint16_t settleMs = HOLGURA_SETTLE_MS;
  float onSec = HOLGURA_ON_FEED_SEC;
};

struct StatusPod {
  uint8_t state = PF_RUN_IDLE;
  uint8_t fault = FAULT_NONE;
  uint8_t cylinder = 0;
  uint8_t holgura = 0;
  uint8_t tension = 0;
  // ColorApi (pokayoke)
  uint8_t colorConnected = 0;
  uint8_t colorActive = 1;
  uint16_t colorCal = 0;
  uint16_t colorDone = 0;
  uint8_t colorOp = 0;      // 1=select 2=calibrate 3=trigger
  uint8_t colorOk = 0;
  uint8_t colorGood = 0;
  uint8_t colorLastValid = 0;
  float colorR = 0, colorG = 0, colorB = 0;
  float colorClear = 0, colorTransp = 0;
  uint8_t colorRefValid = 0;
  float colorRefR = 0, colorRefG = 0, colorRefB = 0;
  float colorRefClear = 0, colorRefTransp = 0;
};

static FeedParams gFeed;
static SemaphoreHandle_t paramMux = nullptr;
static bool gFeedLock = true;
static volatile bool gCfgPollUrgent = false;
static volatile bool gClearFaultReq = false;  // pulso desde maestro / Reset HMI
static bool gForceFeed = false;  // HMI / maestro (set_force_feed)
static bool gJogBtn = false;     // Botón físico JOG - L / JOG - R
static ColorApi gColor;
static uint16_t gColorDoneSeq = 0;
static uint8_t gColorLastOp = 0;
static bool gColorLastOk = false;
static bool gColorLastGood = false;

static FeedParams paramsNow() {
  FeedParams p = gFeed;
  if (paramMux && xSemaphoreTake(paramMux, portMAX_DELAY)) {
    p = gFeed;
    xSemaphoreGive(paramMux);
  }
  return p;
}

static void clampFeed(FeedParams& p) {
  // RPM de salida; el límite de eje (3K) lo aplica MotorControl vía gearRatio.
  const float pullerOutMax = MOTOR_CTRL_RPM_MAX / PULLER_GEAR_RATIO;
  if (p.rpm < MOTOR_CTRL_RPM_MIN) p.rpm = MOTOR_CTRL_RPM_MIN;
  if (p.rpm > MOTOR_CTRL_RPM_MAX) p.rpm = MOTOR_CTRL_RPM_MAX;
  if (p.pullerRpm < MOTOR_CTRL_RPM_MIN) p.pullerRpm = MOTOR_CTRL_RPM_MIN;
  if (p.pullerRpm > pullerOutMax) p.pullerRpm = pullerOutMax;
  if (p.settleMs < HOLGURA_SETTLE_MS_MIN) p.settleMs = HOLGURA_SETTLE_MS_MIN;
  if (p.settleMs > HOLGURA_SETTLE_MS_MAX) p.settleMs = HOLGURA_SETTLE_MS_MAX;
  if (p.onSec < 0.1f) p.onSec = 0.1f;
  if (p.onSec > 120.0f) p.onSec = 120.0f;
}

// --- Motores vía MotorControl: Puller=A (loop, 10:1), Feeder=B (tarea, 1:1). ---

static MotorCtrl gPuller;
static MotorCtrl gFeeder;

static bool FeedMotorMoving() {
  return gFeeder.running || fabsf(gFeeder.commandedRpm) > 0.5f;
}

static bool MotorPullerMoving() {
  return gPuller.running || fabsf(gPuller.commandedRpm) > 0.5f;
}

static void FeedMotor(float rpm) {
  if (rpm <= 0.5f)
    motorBRequestStop(&gFeeder);
  else
    motorBRequestRpm(&gFeeder, rpm);
}

static void MotorPuller(float rpm) {
  motorARun(&gPuller, rpm <= 0.5f ? 0.0f : rpm);
}

static void motorsBegin() {
  gPuller.name = "Puller";
  gPuller.id = 0;
  gPuller.pinStep = PIN_PULLER_STEP;
  gPuller.pinDir = -1;
  gPuller.taskCore = -1;
  gPuller.gearRatio = PULLER_GEAR_RATIO;

  gFeeder.name = "Feeder";
  gFeeder.id = 1;
  gFeeder.pinStep = PIN_FEEDER_STEP;
  gFeeder.pinDir = -1;
  gFeeder.taskCore = 1;
  gFeeder.gearRatio = FEEDER_GEAR_RATIO;

  motorABegin(&gPuller);
  motorBBegin(&gFeeder, "feeder_task");
}

// --- SensorMonitor: lectura y filtro. No mueve nada. ---

static SensorSnapshot gSnap;
static uint32_t holgHighMs = 0;
static uint32_t holgLowMs = 0;
static bool holguraStableOn = false;
static uint32_t tensHighMs = 0;
static uint32_t tensLowMs = 0;
static bool tensionStableOn = false;
static bool sensorsReady = false;

static const SensorSnapshot& SensorMonitor(uint32_t nowMs) {
  if (!sensorsReady) {
    pinMode(PIN_CYLINDER, INPUT_PULLDOWN);
    pinMode(PIN_HOLGURA, INPUT_PULLUP);
    pinMode(PIN_TENSION, INPUT_PULLUP);
    sensorsReady = true;
  }

  static uint32_t lastMs = 0;
  uint32_t dt = lastMs ? (nowMs - lastMs) : 0;
  lastMs = nowMs;

  gSnap.cylinderOpen = digitalRead(PIN_CYLINDER) == HIGH;

  if (digitalRead(PIN_HOLGURA) == HOLGURA_ON_LEVEL) {
    holgHighMs += dt;
    holgLowMs = 0;
    if (holgHighMs >= HOLGURA_ON_STABLE_MS) holguraStableOn = true;
  } else {
    holgLowMs += dt;
    holgHighMs = 0;
    if (holgLowMs >= HOLGURA_OFF_STABLE_MS) holguraStableOn = false;
  }
  gSnap.holguraOn = holguraStableOn;

  // Misma lógica de filtro que holgura; debounce simétrico 50 ms.
  if (digitalRead(PIN_TENSION) == TENSION_ON_LEVEL) {
    tensHighMs += dt;
    tensLowMs = 0;
    if (tensHighMs >= TENSION_STABLE_MS) tensionStableOn = true;
  } else {
    tensLowMs += dt;
    tensHighMs = 0;
    if (tensLowMs >= TENSION_STABLE_MS) tensionStableOn = false;
  }
  gSnap.tensionOn = tensionStableOn;
  return gSnap;
}

// --- FeedingMode: pide FeedMotor y MotorPuller según lo que vio SensorMonitor. ---

enum FeederMode : uint8_t { FEED_NONE = 0, FEED_HOLGURA };
enum HolguraPhase : uint8_t { HOLG_IDLE = 0, HOLG_WAIT_ON, HOLG_SETTLE, HOLG_TIMED_FEED };

static SystemFault fault = FAULT_NONE;
static bool feederDemand = false;
static FeederMode feederMode = FEED_NONE;
static HolguraPhase holguraPhase = HOLG_IDLE;
static uint32_t holguraSettleEndMs = 0;
static uint32_t holguraTimedEndMs = 0;
static bool holguraLastOn = false;
static bool holguraSawOn = false;
static uint32_t holguraOffSinceMs = 0;
static uint32_t holguraOffStoppedSinceMs = 0;  // OFF + feeder quieto
static bool gEmptyIdle = false;  // material agotado: idle local hasta iniciar / clear
static bool gFeedLockPrev = true;

static void resetHolguraFeedState() {
  holguraPhase = HOLG_IDLE;
  holguraSettleEndMs = 0;
  holguraTimedEndMs = 0;
  holguraLastOn = false;
  holguraSawOn = false;
  holguraOffSinceMs = 0;
}

static void holguraOnRisingEdge(uint32_t nowMs, const FeedParams& p) {
  holguraSawOn = true;
  holguraPhase = HOLG_SETTLE;
  holguraSettleEndMs = nowMs + p.settleMs;
  holguraTimedEndMs = 0;
}

static void stopFeederDemand() {
  feederDemand = false;
  feederMode = FEED_NONE;
  resetHolguraFeedState();
}

// HMI (gForceFeed) y botón físico (gJogBtn) son OR: soltar uno no corta si el otro sigue activo.
static bool forceFeedActive() {
  return gForceFeed || gJogBtn;
}

static bool feedMayRun() {
  return fault == FAULT_NONE;
}

static void applyFeedOutputs(const FeedParams& p) {
  const bool run = feederDemand && feedMayRun();
  FeedMotor(run ? p.rpm : 0.0f);
  MotorPuller(run ? p.pullerRpm : 0.0f);
}

static void enterFault(SystemFault f) {
  fault = f;
  stopFeederDemand();
  applyFeedOutputs(paramsNow());
}

// Solo limpia si la condición física ya no está activa. Si sigue mal, el fault permanece.
static void tryClearFault(const SensorSnapshot& s) {
  if (fault == FAULT_NONE) return;
  if (fault == FAULT_CYLINDER && !s.cylinderOpen) fault = FAULT_NONE;
  else if (fault == FAULT_HOLGURA && s.holguraOn) fault = FAULT_NONE;
  else if (fault == FAULT_TENSION && !s.tensionOn) fault = FAULT_NONE;
}

static void beginHolguraFeed(const SensorSnapshot& s) {
  if (gEmptyIdle || s.holguraOn) return;
  feederMode = FEED_HOLGURA;
  holguraSawOn = false;
  holguraSettleEndMs = 0;
  holguraTimedEndMs = 0;
  holguraLastOn = false;
  holguraPhase = HOLG_WAIT_ON;
  feederDemand = true;
}

static void stopHolguraFeedCycle(const SensorSnapshot& s) {
  feederDemand = false;
  feederMode = FEED_NONE;
  holguraPhase = HOLG_IDLE;
  holguraTimedEndMs = 0;
  holguraLastOn = s.holguraOn;
  holguraSawOn = false;
}

// Holgura OFF continuo con feed_lock → idle del lado (sin fault). Desbloqueado: watchdog.
static void serviceHolguraEmptyIdle(uint32_t nowMs, const SensorSnapshot& s) {
  if (!gFeedLock || gEmptyIdle || fault != FAULT_NONE || s.holguraOn || forceFeedActive()) {
    holguraOffSinceMs = 0;
    return;
  }
  if (!holguraOffSinceMs) holguraOffSinceMs = nowMs;
  if ((nowMs - holguraOffSinceMs) < HOLGURA_EMPTY_IDLE_MS) return;
  gEmptyIdle = true;
  holguraOffSinceMs = 0;
  stopFeederDemand();
}

// Holgura OFF desbloqueado y feeder quieto → FAULT_HOLGURA
static void serviceHolguraWatchdog(uint32_t nowMs, const SensorSnapshot& s) {
  if (gFeedLock || forceFeedActive() || fault != FAULT_NONE || gEmptyIdle) {
    holguraOffStoppedSinceMs = 0;
    return;
  }
  if (s.holguraOn || FeedMotorMoving()) {
    holguraOffStoppedSinceMs = 0;
    return;
  }
  if (!holguraOffStoppedSinceMs) holguraOffStoppedSinceMs = nowMs;
  // Con demanda: espera arranque del RMT. Sin demanda: falla pronto.
  const uint32_t stopLim =
      feederDemand ? HOLGURA_STOPPED_SPINUP_MS : HOLGURA_STOPPED_FAULT_MS;
  if ((nowMs - holguraOffStoppedSinceMs) >= stopLim)
    enterFault(FAULT_HOLGURA);
}

static void serviceHolguraFeed(uint32_t nowMs, const SensorSnapshot& s, const FeedParams& p) {
  if (feederMode != FEED_HOLGURA) return;
  const bool on = s.holguraOn;
  const bool rising = on && !holguraLastOn;
  holguraLastOn = on;

  if (holguraPhase == HOLG_WAIT_ON) {
    if (rising || (on && !holguraSawOn)) {
      holguraOnRisingEdge(nowMs, p);
      feederDemand = true;  // sigue a settle sin frenar el stepper
      return;
    }
    feederDemand = !on;
    return;
  }
  if (holguraPhase == HOLG_SETTLE) {
    feederDemand = true;
    if (holguraSettleEndMs && (int32_t)(nowMs - holguraSettleEndMs) >= 0) {
      holguraPhase = HOLG_TIMED_FEED;
      holguraTimedEndMs = nowMs + (uint32_t)(p.onSec * 1000.0f);
    }
    return;
  }
  if (holguraPhase == HOLG_TIMED_FEED) {
    feederDemand = true;
    if (holguraTimedEndMs && (int32_t)(nowMs - holguraTimedEndMs) >= 0)
      stopHolguraFeedCycle(s);
    return;
  }
  holguraPhase = HOLG_WAIT_ON;
  feederDemand = !on;
}

static void FeedingMode(uint32_t nowMs) {
  const SensorSnapshot& s = SensorMonitor(nowMs);
  const FeedParams p = paramsNow();

  // JOG físico: misma ruta que force_feed de la HMI (nivel, no flanco).
  {
    static bool jogReady = false;
    static bool jogRawLast = false;
    static uint32_t jogStableAt = 0;
    if (!jogReady) {
      pinMode(PIN_JOG, INPUT_PULLUP);
      jogReady = true;
      jogRawLast = digitalRead(PIN_JOG) == JOG_ACTIVE_LEVEL;
      gJogBtn = jogRawLast;
      jogStableAt = nowMs;
    } else {
      const bool raw = digitalRead(PIN_JOG) == JOG_ACTIVE_LEVEL;
      if (raw != jogRawLast) {
        jogRawLast = raw;
        jogStableAt = nowMs;
      } else if ((uint32_t)(nowMs - jogStableAt) >= JOG_STABLE_MS) {
        gJogBtn = raw;
      }
    }
  }

  // Reset HMI: limpia fault si ya no aplica; también reintenta empty-idle.
  if (gClearFaultReq) {
    gClearFaultReq = false;
    tryClearFault(s);
    gEmptyIdle = false;
    holguraOffSinceMs = 0;
    holguraOffStoppedSinceMs = 0;
  }

  // Iniciar (feed_lock off): reintenta alimentación tras empty-idle.
  if (gFeedLockPrev && !gFeedLock) {
    gEmptyIdle = false;
    holguraOffSinceMs = 0;
    holguraOffStoppedSinceMs = 0;
  }
  gFeedLockPrev = gFeedLock;

  if (fault == FAULT_NONE && s.cylinderOpen) {
    enterFault(FAULT_CYLINDER);
  }
  // Límite de tensión: al activarse (tras debounce) falla al instante.
  if (fault == FAULT_NONE && s.tensionOn) {
    enterFault(FAULT_TENSION);
  }

  // JOG (HMI o botón).
  if (forceFeedActive()) {
    gEmptyIdle = false;
    holguraOffSinceMs = 0;
    feederDemand = true;
    FeedMotor(p.rpm);
    MotorPuller(p.pullerRpm);
    return;
  }

  if (gFeedLock) {
    stopFeederDemand();
    applyFeedOutputs(p);
    return;
  }

  if (fault == FAULT_NONE && !gEmptyIdle) {
    if (!feederDemand && !s.holguraOn)
      beginHolguraFeed(s);
    serviceHolguraFeed(nowMs, s, p);
  }

  serviceHolguraEmptyIdle(nowMs, s);
  applyFeedOutputs(p);
  serviceHolguraWatchdog(nowMs, s);
}

// --- HTTP hacia el maestro. No corre en el lazo de alimentación. ---

static StatusPod gStatus;
static bool statusDirty = true;
static SemaphoreHandle_t statusMux = nullptr;
static bool wifiUp = false;
static uint32_t wifiRetryAt = 0;

static uint16_t colorCalMask() {
  uint16_t mask = 0;
  for (int id = 1; id <= ColorApi::NUM_COLORES; id++) {
    if (gColor.estaCalibrado(id)) mask |= (uint16_t)(1u << (id - 1));
  }
  return mask;
}

static void markStatusDirty() {
  if (!statusMux) return;
  if (xSemaphoreTake(statusMux, portMAX_DELAY)) {
    statusDirty = true;
    xSemaphoreGive(statusMux);
  }
}

// color_op: 1=select 2=calibrate 3=trigger.
// Calibrar bloquea ~8–10 s (20×400 ms como sensorcolor 2); trigger ~0.3 s.
static void runColorRequest(uint16_t seq, uint8_t op, uint8_t id) {
  if (!seq || seq == gColorDoneSeq || op < 1 || op > 3) return;
  bool ok = false;
  bool good = false;
  if (op == 1) {
    ok = gColor.seleccionar(id);
  } else if (op == 2) {
    ok = gColor.calibrar(id);
  } else {
    if (!gColor.sensorConectado()) gColor.mantener();
    if (!gColor.estaCalibrado(id) || !gColor.sensorConectado()) {
      ok = false;
      good = false;
    } else {
      good = gColor.trigger(id);
      ok = true;
    }
  }
  gColorDoneSeq = seq;
  gColorLastOp = op;
  gColorLastOk = ok;
  gColorLastGood = good;
  publishStatus();
}

static void publishStatus() {
  StatusPod n;
  n.fault = (uint8_t)fault;
  n.state = (uint8_t)pfResolveState(fault, feederDemand);
  n.cylinder = gSnap.cylinderOpen;
  n.holgura = gSnap.holguraOn;
  n.tension = gSnap.tensionOn;
  n.colorConnected = gColor.sensorConectado() ? 1 : 0;
  n.colorActive = (uint8_t)gColor.colorActivo();
  n.colorCal = colorCalMask();
  n.colorDone = gColorDoneSeq;
  n.colorOp = gColorLastOp;
  n.colorOk = gColorLastOk ? 1 : 0;
  n.colorGood = gColorLastGood ? 1 : 0;
  n.colorLastValid = gColor.lastValid() ? 1 : 0;
  n.colorR = gColor.lastR();
  n.colorG = gColor.lastG();
  n.colorB = gColor.lastB();
  n.colorClear = gColor.lastClear();
  n.colorTransp = gColor.lastTransp();
  {
    float rr = 0, rg = 0, rb = 0, rc = 0, rt = 0;
    if (gColor.perfil(gColor.colorActivo(), rr, rg, rb, rc, rt)) {
      n.colorRefValid = 1;
      n.colorRefR = rr;
      n.colorRefG = rg;
      n.colorRefB = rb;
      n.colorRefClear = rc;
      n.colorRefTransp = rt;
    }
  }
  if (!statusMux) return;
  if (xSemaphoreTake(statusMux, portMAX_DELAY)) {
    if (n.state != gStatus.state || n.fault != gStatus.fault || n.cylinder != gStatus.cylinder
        || n.holgura != gStatus.holgura || n.tension != gStatus.tension
        || n.colorConnected != gStatus.colorConnected || n.colorActive != gStatus.colorActive
        || n.colorCal != gStatus.colorCal || n.colorDone != gStatus.colorDone
        || n.colorOp != gStatus.colorOp || n.colorOk != gStatus.colorOk
        || n.colorGood != gStatus.colorGood
        || n.colorLastValid != gStatus.colorLastValid
        || n.colorR != gStatus.colorR || n.colorG != gStatus.colorG || n.colorB != gStatus.colorB
        || n.colorClear != gStatus.colorClear || n.colorTransp != gStatus.colorTransp
        || n.colorRefValid != gStatus.colorRefValid
        || n.colorRefR != gStatus.colorRefR || n.colorRefG != gStatus.colorRefG
        || n.colorRefB != gStatus.colorRefB || n.colorRefClear != gStatus.colorRefClear
        || n.colorRefTransp != gStatus.colorRefTransp) {
      gStatus = n;
      statusDirty = true;
    }
    xSemaphoreGive(statusMux);
  }
}

static void wifiStart() {
  const IPAddress ip(PF_STA_IP_0, PF_STA_IP_1, PF_STA_IP_2, PF_STA_IP_3);
  const IPAddress gw(STA_GW_0, STA_GW_1, STA_GW_2, STA_GW_3);
  const IPAddress mask(STA_MASK_0, STA_MASK_1, STA_MASK_2, STA_MASK_3);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.setHostname(PF_HOSTNAME);
  if (!WiFi.config(ip, gw, mask, gw))
    Serial.println("[PF] WiFi.config() fallo");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  wifiRetryAt = millis() + 10000;
}

static void wifiPoll() {
  const wl_status_t st = WiFi.status();
  const bool up = st == WL_CONNECTED;
  if (up != wifiUp) {
    wifiUp = up;
    if (statusMux && xSemaphoreTake(statusMux, portMAX_DELAY)) {
      statusDirty = true;
      xSemaphoreGive(statusMux);
    }
    if (up)
      Serial.printf("[PF] WiFi On %s\n", WiFi.localIP().toString().c_str());
    else
      Serial.println("[PF] WiFi Off");
  }
  if (up) return;
  if ((int32_t)(millis() - wifiRetryAt) < 0) return;
  wifiRetryAt = millis() + 10000;
  if (st == WL_IDLE_STATUS) return;
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

static bool jsonNum(const String& j, const char* key, float& out) {
  const String needle = String("\"") + key + "\":";
  const int i = j.indexOf(needle);
  if (i < 0) return false;
  out = j.substring(i + needle.length()).toFloat();
  return true;
}

static bool jsonBoolCfg(const String& j, const char* key, bool& out) {
  const String needle = String("\"") + key + "\":";
  const int i = j.indexOf(needle);
  if (i < 0) return false;
  const int at = i + needle.length();
  if (j.startsWith("true", at)) {
    out = true;
    return true;
  }
  if (j.startsWith("false", at)) {
    out = false;
    return true;
  }
  return false;
}

static String cfgJsonSlice(const String& body) {
  const int i = body.indexOf("\"cfg\":");
  if (i < 0) return body;
  const int start = body.indexOf('{', i);
  if (start < 0) return body;
  int depth = 0;
  for (int k = start; k < (int)body.length(); k++) {
    const char c = body.charAt(k);
    if (c == '{') depth++;
    else if (c == '}') {
      depth--;
      if (depth == 0) return body.substring(start, k + 1);
    }
  }
  return body;
}

static void applyConfigJson(const String& body) {
  const String cfg = cfgJsonSlice(body);
  FeedParams next = paramsNow();
  float v = 0;
  if (jsonNum(cfg, "rpm", v)) next.rpm = v;
  if (jsonNum(cfg, "puller_rpm", v)) next.pullerRpm = v;
  if (jsonNum(cfg, "settle_ms", v)) next.settleMs = (uint16_t)v;
  if (jsonNum(cfg, "on_s", v)) next.onSec = v;
  bool bit = false;
  if (jsonBoolCfg(body, "feed_lock", bit)) gFeedLock = bit;
  if (jsonBoolCfg(body, "force_feed", bit)) {
    if (bit != gForceFeed) gCfgPollUrgent = true;
    gForceFeed = bit;
  }
  if (jsonBoolCfg(body, "clear_fault", bit) && bit) {
    gClearFaultReq = true;
    gCfgPollUrgent = true;
  }
  float colorSeqN = 0, colorOpN = 0, colorIdN = 0;
  if (jsonNum(body, "color_seq", colorSeqN) && jsonNum(body, "color_op", colorOpN)) {
    uint8_t cid = 1;
    if (jsonNum(body, "color_id", colorIdN)) cid = (uint8_t)colorIdN;
    runColorRequest((uint16_t)colorSeqN, (uint8_t)colorOpN, cid);
  }
  clampFeed(next);
  if (!paramMux) return;
  if (xSemaphoreTake(paramMux, portMAX_DELAY)) {
    const bool changed = next.rpm != gFeed.rpm || next.pullerRpm != gFeed.pullerRpm
      || next.settleMs != gFeed.settleMs || next.onSec != gFeed.onSec;
    gFeed = next;
    xSemaphoreGive(paramMux);
    if (changed)
      Serial.printf("[PF] config rpm %.1f puller %.1f settle %u on %.2f\n",
                    next.rpm, next.pullerRpm, next.settleMs, next.onSec);
  }
}

static bool httpPostStatus(const StatusPod& pod) {
  const PfRunState state = (PfRunState)pod.state;
  String body;
  body.reserve(520);
  body += "{\"side\":\"";
  body += PF_SIDE_TAG;
  body += "\",\"state\":\"";
  body += pfStateName(state);
  body += "\",\"fault\":";
  body += String(pod.fault);
  body += ",\"sensors\":{\"cylinder\":";
  body += pod.cylinder ? "true" : "false";
  body += ",\"holgura\":";
  body += pod.holgura ? "true" : "false";
  body += ",\"tension\":";
  body += pod.tension ? "true" : "false";
  body += "},\"color\":{\"connected\":";
  body += pod.colorConnected ? "true" : "false";
  body += ",\"active\":";
  body += String(pod.colorActive);
  body += ",\"cal\":";
  body += String(pod.colorCal);
  body += ",\"done\":";
  body += String(pod.colorDone);
  body += ",\"op\":";
  body += String(pod.colorOp);
  body += ",\"ok\":";
  body += pod.colorOk ? "true" : "false";
  body += ",\"good\":";
  body += pod.colorGood ? "true" : "false";
  body += ",\"last\":";
  body += pod.colorLastValid ? "true" : "false";
  body += ",\"r\":";
  body += String(pod.colorR, 1);
  body += ",\"g\":";
  body += String(pod.colorG, 1);
  body += ",\"b\":";
  body += String(pod.colorB, 1);
  body += ",\"clear\":";
  body += String(pod.colorClear, 1);
  body += ",\"transp\":";
  body += String(pod.colorTransp, 1);
  body += ",\"ref\":";
  body += pod.colorRefValid ? "true" : "false";
  body += ",\"ref_r\":";
  body += String(pod.colorRefR, 1);
  body += ",\"ref_g\":";
  body += String(pod.colorRefG, 1);
  body += ",\"ref_b\":";
  body += String(pod.colorRefB, 1);
  body += ",\"ref_clear\":";
  body += String(pod.colorRefClear, 1);
  body += ",\"ref_transp\":";
  body += String(pod.colorRefTransp, 1);
  body += "}}";

  HTTPClient http;
  http.setConnectTimeout(600);
  http.setTimeout(800);
  const String url = String("http://") + PF_MASTER_HOST + PF_HTTP_STATUS;
  if (!http.begin(url)) return false;
  http.addHeader("Content-Type", "application/json");
  const int code = http.POST(body);
  http.end();
  return code == 200;
}

static bool httpGetConfig() {
  HTTPClient http;
  http.setConnectTimeout(600);
  http.setTimeout(800);
  const String url = String("http://") + PF_MASTER_HOST + PF_HTTP_CONFIG + "?side=" + PF_SIDE_TAG;
  if (!http.begin(url)) return false;
  const int code = http.GET();
  String body;
  if (code == 200) body = http.getString();
  http.end();
  if (code != 200) return false;
  applyConfigJson(body);
  return true;
}

static void netTask(void*) {
  uint32_t nextCfgMs = 0;
  uint32_t nextKeepMs = 0;
  uint32_t nextTryMs = 0;
  for (;;) {
    wifiPoll();
    if (WiFi.status() == WL_CONNECTED) {
      const uint32_t now = millis();
      StatusPod pod;
      bool send = false;
      if (statusMux && xSemaphoreTake(statusMux, portMAX_DELAY)) {
        pod = gStatus;
        const bool due = statusDirty || (int32_t)(now - nextKeepMs) >= 0;
        if (due && (int32_t)(now - nextTryMs) >= 0) {
          statusDirty = false;
          send = true;
        }
        xSemaphoreGive(statusMux);
      }
      if (send) {
        if (httpPostStatus(pod)) {
          nextKeepMs = now + 1500;
          nextTryMs = now;
        } else {
          nextTryMs = now + 500;
          if (statusMux && xSemaphoreTake(statusMux, portMAX_DELAY)) {
            statusDirty = true;
            xSemaphoreGive(statusMux);
          }
        }
      }
      const bool quickCfg = gForceFeed || gCfgPollUrgent;
      if (gCfgPollUrgent) gCfgPollUrgent = false;
      if (quickCfg || (int32_t)(now - nextCfgMs) >= 0) {
        nextCfgMs = now + (quickCfg ? 40u : 80u);
        httpGetConfig();
      }
      gColor.mantener();
    }
    vTaskDelay(pdMS_TO_TICKS(40));
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.printf(
      "\nPF %s -> %s | JOG GPIO %u | Tension GPIO %u | Color SDA%u SCL%u LED%u\n",
      PF_SIDE_TAG, PF_MASTER_HOST, (unsigned)PIN_JOG, (unsigned)PIN_TENSION,
      (unsigned)PIN_COLOR_SDA, (unsigned)PIN_COLOR_SCL, (unsigned)PIN_COLOR_LED);
  clampFeed(gFeed);
  motorsBegin();
  if (!gColor.begin(PIN_COLOR_SDA, PIN_COLOR_SCL, PIN_COLOR_LED, COLOR_LED_ACTIVE_LOW))
    Serial.println("[PF] ColorApi: sensor no detectado al arranque");
  else
    Serial.println("[PF] ColorApi listo");
  paramMux = xSemaphoreCreateMutex();
  statusMux = xSemaphoreCreateMutex();
  wifiStart();
  xTaskCreatePinnedToCore(netTask, "pfnet", 8192, nullptr, 1, nullptr, 0);
}

void loop() {
  FeedingMode(millis());
  publishStatus();
  delay(2);
}
