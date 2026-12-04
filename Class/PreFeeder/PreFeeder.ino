// Lado L o R según config.h. El ciclo es local.
// Al maestro: POST del estado cuando cambia, GET de los parámetros.

#include "config.h"
#include "ErrorCode.h"
#include "ForceFeedLease.h"
#include <HTTPClient.h>
#include "MotorControl.h"
#include <WiFi.h>
#include <esp_random.h>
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
  bool manualStopped = false;
  bool moving = false;
};

static FeedParams gFeed;
static SemaphoreHandle_t paramMux = nullptr;
struct AutoFeedCommands {
  bool locked = true;
  bool stop = false;
  bool rearm = false;
};
static AutoFeedCommands gAutoCommands;
static portMUX_TYPE gAutoCommandsMux = portMUX_INITIALIZER_UNLOCKED;
static uint32_t gLastAutoRearmId = 0;  // Solo tarea de red.
static volatile bool gCfgPollUrgent = false;
static volatile bool gClearFaultReq = false;  // pulso desde maestro / Reset HMI
static ForceFeedLease gForceFeed;  // HMI / maestro (set_force_feed)
static portMUX_TYPE gForceFeedMux = portMUX_INITIALIZER_UNLOCKED;
static uint32_t gForceLinkId = 0;  // Solo netTask; cambia si se interrumpe la comunicación.
static bool gJogBtn = false;     // Botón físico JOG - L / JOG - R

static bool remoteForceFeedActive() {
  portENTER_CRITICAL(&gForceFeedMux);
  const bool active = gForceFeed.remaining(millis()) != 0;
  if (!active) gForceFeed.cancel();
  portEXIT_CRITICAL(&gForceFeedMux);
  return active;
}

static void cancelRemoteForceFeed() {
  portENTER_CRITICAL(&gForceFeedMux);
  gForceFeed.cancel();
  portEXIT_CRITICAL(&gForceFeedMux);
}

static void invalidateForceFeedLink() {
  cancelRemoteForceFeed();
  portENTER_CRITICAL(&gAutoCommandsMux);
  gAutoCommands.rearm = false;
  portEXIT_CRITICAL(&gAutoCommandsMux);
  gForceLinkId = 0;
}

static AutoFeedCommands takeAutoCommands() {
  portENTER_CRITICAL(&gAutoCommandsMux);
  const AutoFeedCommands snapshot = gAutoCommands;
  gAutoCommands.stop = false;
  gAutoCommands.rearm = false;
  portEXIT_CRITICAL(&gAutoCommandsMux);
  return snapshot;
}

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

static bool feedOutputMoving() {
  // Velocidad actual del generador de pasos, no solo demanda de giro.
  return fabsf(motorCurrentOutputRpm(&gFeeder)) > 0.01f ||
         fabsf(motorCurrentOutputRpm(&gPuller)) > 0.01f;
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
static bool sensorsReady = false;
// Tensión: ISR mide ancho del HIGH; el loop solo acepta si >= TENSION_MIN_PULSE_US.
static volatile uint32_t gTensionRiseUs = 0;
static volatile bool gTensionHighPending = false;
static volatile bool gTensionPulseReady = false;
static volatile uint32_t gTensionPulseUs = 0;
static portMUX_TYPE gTensionMux = portMUX_INITIALIZER_UNLOCKED;

static void IRAM_ATTR onTensionChange() {
  const bool high = digitalRead(PIN_TENSION) == TENSION_ON_LEVEL;
  const uint32_t nowUs = micros();
  portENTER_CRITICAL_ISR(&gTensionMux);
  if (high) {
    gTensionRiseUs = nowUs;
    gTensionHighPending = true;
  } else if (gTensionHighPending) {
    gTensionPulseUs = nowUs - gTensionRiseUs;
    gTensionPulseReady = true;
    gTensionHighPending = false;
  }
  portEXIT_CRITICAL_ISR(&gTensionMux);
}

static void clearTensionPulseState() {
  portENTER_CRITICAL(&gTensionMux);
  gTensionHighPending = false;
  gTensionPulseReady = false;
  gTensionPulseUs = 0;
  portEXIT_CRITICAL(&gTensionMux);
}

// true = pulso (o HIGH sostenido) lo bastante largo para FAULT_TENSION.
static bool takeTensionPulseConfirmed() {
  bool ready = false;
  uint32_t widthUs = 0;
  bool highPending = false;
  uint32_t riseUs = 0;
  portENTER_CRITICAL(&gTensionMux);
  if (gTensionPulseReady) {
    ready = true;
    widthUs = gTensionPulseUs;
    gTensionPulseReady = false;
    gTensionPulseUs = 0;
  }
  highPending = gTensionHighPending;
  riseUs = gTensionRiseUs;
  portEXIT_CRITICAL(&gTensionMux);

  if (ready && widthUs >= TENSION_MIN_PULSE_US) return true;

  // HIGH sostenido sin flanco de bajada todavía.
  if (highPending) {
    const uint32_t heldUs = micros() - riseUs;
    if (heldUs >= TENSION_MIN_PULSE_US) {
      portENTER_CRITICAL(&gTensionMux);
      gTensionHighPending = false;
      gTensionPulseReady = false;
      portEXIT_CRITICAL(&gTensionMux);
      return true;
    }
  }
  return false;
}

static const SensorSnapshot& SensorMonitor(uint32_t nowMs) {
  if (!sensorsReady) {
    pinMode(PIN_CYLINDER, INPUT_PULLDOWN);
    pinMode(PIN_HOLGURA, INPUT_PULLUP);
    pinMode(PIN_TENSION, INPUT_PULLUP);
    attachInterrupt(digitalPinToInterrupt(PIN_TENSION), onTensionChange, CHANGE);
    // Entrada ya activa al arrancar: no hay flanco; arrancar medición de ancho.
    if (digitalRead(PIN_TENSION) == TENSION_ON_LEVEL) {
      portENTER_CRITICAL(&gTensionMux);
      gTensionRiseUs = micros();
      gTensionHighPending = true;
      portEXIT_CRITICAL(&gTensionMux);
    }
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

  // Nivel físico actual (clear / status). Activación por pulso filtrado en el loop.
  gSnap.tensionOn = digitalRead(PIN_TENSION) == TENSION_ON_LEVEL;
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
static bool holguraOffMoving = false;
static uint32_t holguraOffStoppedSinceMs = 0;  // OFF + feeder quieto
static bool gEmptyIdle = false;  // material agotado: idle enclavado hasta rearm explícito
static bool gManualStopped = false;

// Vacío (8 s girando sin holgura) o paro manual: idle, sin reiniciar feed hasta rearm.
static bool feedIdleLatched() {
  return gEmptyIdle || gManualStopped;
}

static void resetHolguraEmptyTimer() {
  holguraOffMoving = false;
  holguraOffSinceMs = 0;
}

static void resetHolguraFeedState() {
  holguraPhase = HOLG_IDLE;
  holguraSettleEndMs = 0;
  holguraTimedEndMs = 0;
  holguraLastOn = false;
  holguraSawOn = false;
  resetHolguraEmptyTimer();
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
  else if (fault == FAULT_TENSION && !s.tensionOn) {
    fault = FAULT_NONE;
    clearTensionPulseState();
  }
}

static void beginHolguraFeed(const SensorSnapshot& s) {
  if (feedIdleLatched() || s.holguraOn) return;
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

// Solo motor girando + holgura OFF en automático: tras 8 s → idle enclavado.
static void serviceHolguraEmptyIdle(uint32_t nowMs, const SensorSnapshot& s) {
  if (s.holguraOn || !feederDemand || !feedOutputMoving()) {
    resetHolguraEmptyTimer();
    return;
  }
  if (!holguraOffMoving) {
    holguraOffMoving = true;
    holguraOffSinceMs = nowMs;
  }
  if ((nowMs - holguraOffSinceMs) < HOLGURA_EMPTY_IDLE_MS) return;
  gEmptyIdle = true;
  stopFeederDemand();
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

  // Cilindro = interlock de nivel: cerrado → suelta fault sin esperar Reset HMI.
  // Holgura/tensión siguen enclavadas hasta clear_fault (Reset).
  if (fault == FAULT_CYLINDER && !s.cylinderOpen)
    fault = FAULT_NONE;

  // Reset HMI solo limpia la falla física; idle enclavado (vacío/paro) requiere Rearm.
  // tryClearFault mira el nivel del pin, no el flanco latcheado.
  if (gClearFaultReq) {
    gClearFaultReq = false;
    tryClearFault(s);
    holguraOffStoppedSinceMs = 0;
  }

  const AutoFeedCommands automatic = takeAutoCommands();
  if (automatic.stop) {
    gManualStopped = true;
    cancelRemoteForceFeed();
  } else if (automatic.rearm) {
    gEmptyIdle = false;
    gManualStopped = false;
    resetHolguraEmptyTimer();
    holguraOffStoppedSinceMs = 0;
  }

  if (fault == FAULT_NONE && s.cylinderOpen) {
    enterFault(FAULT_CYLINDER);
  }
  // Pulso de tensión confirmado por ancho mínimo (ISR); el nivel solo no dispara.
  if (fault == FAULT_NONE && takeTensionPulseConfirmed()) {
    clearTensionPulseState();
    enterFault(FAULT_TENSION);
  }

  // JOG (HMI o botón).
  static bool wasRemoteForceFeed = false;
  const bool remote = remoteForceFeedActive();
  if (remote || gJogBtn) {
    wasRemoteForceFeed = remote;
    resetHolguraEmptyTimer();
    holguraOffStoppedSinceMs = 0;
    feederDemand = true;
    FeedMotor(p.rpm);
    MotorPuller(p.pullerRpm);
    return;
  }
  if (wasRemoteForceFeed) {
    // No heredar la demanda de la HMI al vencer su concesión o recibir OFF.
    wasRemoteForceFeed = false;
    stopFeederDemand();
    holguraOffStoppedSinceMs = 0;
    applyFeedOutputs(p);
    return;
  }

  if (automatic.locked || feedIdleLatched() || fault != FAULT_NONE) {
    stopFeederDemand();
    holguraOffStoppedSinceMs = 0;
    applyFeedOutputs(p);
    return;
  }

  if (!feederDemand && !s.holguraOn)
    beginHolguraFeed(s);
  serviceHolguraFeed(nowMs, s, p);

  serviceHolguraEmptyIdle(nowMs, s);
  applyFeedOutputs(p);
  // Holgura OFF: no FAULT. Vacío → idle enclavado; error solo por tensión.
}

// --- HTTP hacia el maestro. No corre en el lazo de alimentación. ---

static StatusPod gStatus;
static bool statusDirty = true;
static SemaphoreHandle_t statusMux = nullptr;
static bool wifiUp = false;
static uint32_t wifiRetryAt = 0;

static void markStatusDirty() {
  if (!statusMux) return;
  if (xSemaphoreTake(statusMux, portMAX_DELAY)) {
    statusDirty = true;
    xSemaphoreGive(statusMux);
  }
}

static void publishStatus() {
  StatusPod n;
  n.fault = (uint8_t)fault;
  n.manualStopped = gManualStopped;
  n.moving = gJogBtn || feederDemand || FeedMotorMoving() || feedOutputMoving();
  n.state = (uint8_t)pfResolveState(fault, feederDemand);
  n.cylinder = gSnap.cylinderOpen;
  n.holgura = gSnap.holguraOn;
  n.tension = gSnap.tensionOn;
  if (!statusMux) return;
  if (xSemaphoreTake(statusMux, portMAX_DELAY)) {
    if (n.state != gStatus.state || n.fault != gStatus.fault || n.cylinder != gStatus.cylinder
        || n.holgura != gStatus.holgura || n.tension != gStatus.tension
        || n.manualStopped != gStatus.manualStopped
        || n.moving != gStatus.moving) {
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

static uint32_t configUInt(const String& body, const char* key) {
  const String needle = String("\"") + key + "\":";
  const int at = body.indexOf(needle);
  if (at < 0) return 0;
  const char* start = body.c_str() + at + needle.length();
  if (*start < '0' || *start > '9') return 0;
  return (uint32_t)strtoul(start, nullptr, 10);
}

static void applyConfigJson(const String& body, uint32_t requestedAt) {
  const String cfg = cfgJsonSlice(body);
  FeedParams next = paramsNow();
  float v = 0;
  if (jsonNum(cfg, "rpm", v)) next.rpm = v;
  if (jsonNum(cfg, "puller_rpm", v)) next.pullerRpm = v;
  if (jsonNum(cfg, "settle_ms", v)) next.settleMs = (uint16_t)v;
  if (jsonNum(cfg, "on_s", v)) next.onSec = v;
  bool locked = true, stop = false, bit = false;
  const bool hasLock = jsonBoolCfg(body, "feed_lock", locked);
  jsonBoolCfg(body, "auto_stop", stop);
  const uint32_t rearmId = configUInt(body, "auto_rearm_id");
  const uint32_t rearmMs = configUInt(body, "auto_rearm_ms");
  const uint32_t now = millis();
  const uint32_t age = now - requestedAt;
  portENTER_CRITICAL(&gAutoCommandsMux);
  if (hasLock) gAutoCommands.locked = locked;
  if (stop) {
    gAutoCommands.stop = true;
    gAutoCommands.rearm = false;
  } else if (hasLock && rearmId && rearmId != gLastAutoRearmId && age < rearmMs &&
             age < PF_FORCE_CONFIG_GAP_MS) {
    gLastAutoRearmId = rearmId;
    if (!gAutoCommands.stop) gAutoCommands.rearm = true;
  }
  portEXIT_CRITICAL(&gAutoCommandsMux);
  const bool remote = !stop && jsonBoolCfg(body, "force_feed", bit) && bit;
  const uint32_t forceId = remote ? configUInt(body, "force_feed_id") : 0;
  const uint32_t forceMs = remote ? configUInt(body, "force_feed_ms") : 0;
  portENTER_CRITICAL(&gForceFeedMux);
  const bool wasActive = gForceFeed.remaining(now) != 0;
  const bool active = gForceFeed.receive(forceId, forceMs, requestedAt, now);
  portEXIT_CRITICAL(&gForceFeedMux);
  if (active != wasActive) {
    gCfgPollUrgent = true;
  }
  if (jsonBoolCfg(body, "clear_fault", bit) && bit) {
    gClearFaultReq = true;
    gCfgPollUrgent = true;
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
  body.reserve(220);
  body += "{\"side\":\"";
  body += PF_SIDE_TAG;
  body += "\",\"state\":\"";
  body += pfStateName(state);
  // Compat protocolo maestro: campo presente, siempre false (no hay modo standby).
  body += "\",\"standby\":false";
  body += ",\"manual_stopped\":";
  body += pod.manualStopped ? "true" : "false";
  body += ",\"moving\":";
  body += pod.moving ? "true" : "false";
  body += ",\"fault\":";
  body += String(pod.fault);
  body += ",\"sensors\":{\"cylinder\":";
  body += pod.cylinder ? "true" : "false";
  body += ",\"holgura\":";
  body += pod.holgura ? "true" : "false";
  body += ",\"tension\":";
  body += pod.tension ? "true" : "false";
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
  while (!gForceLinkId) gForceLinkId = esp_random();
  const String url = String("http://") + PF_MASTER_HOST + PF_HTTP_CONFIG + "?side=" + PF_SIDE_TAG
                   + "&force_link=" + String(gForceLinkId);
  const uint32_t requestedAt = millis();
  if (!http.begin(url)) return false;
  const int code = http.GET();
  String body;
  if (code == 200) body = http.getString();
  http.end();
  if (code != 200) return false;
  const bool timely = millis() - requestedAt < PF_FORCE_CONFIG_GAP_MS;
  applyConfigJson(body, requestedAt);
  return timely;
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
      const bool quickCfg = remoteForceFeedActive() || gCfgPollUrgent;
      if (gCfgPollUrgent) gCfgPollUrgent = false;
      if (quickCfg || (int32_t)(now - nextCfgMs) >= 0) {
        nextCfgMs = now + (quickCfg ? 40u : 80u);
        if (!httpGetConfig()) invalidateForceFeedLink();
      }
    } else {
      invalidateForceFeedLink();
    }
    vTaskDelay(pdMS_TO_TICKS(40));
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.printf(
      "\nPF %s -> %s | JOG GPIO %u | Tension GPIO %u\n",
      PF_SIDE_TAG, PF_MASTER_HOST, (unsigned)PIN_JOG, (unsigned)PIN_TENSION);
  clampFeed(gFeed);
  motorsBegin();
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
