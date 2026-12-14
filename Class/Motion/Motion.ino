#include <Arduino.h>
#include <Preferences.h>
#include <math.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "Parameters.h"
#include "Encoder.h"

struct MotionRuntime {
  bool feederReady[MOTION_SIDE_COUNT];
  bool feederServoOn[MOTION_SIDE_COUNT];
  bool lmguideServoOn;
  bool lmguideHomed;
};

#include "ServoFeeder.h"
#include "ServoLMGuide.h"

static MotionTune gTune;
static MotionData gData;
static MotionRuntime gRt;
static Preferences gPrefs;
static EncoderPCNT gEncoders;

static uint32_t gLastEncoderPollMs = 0;
static bool gFeedStageBusy = false;
static bool gFeedTickable = false;   // begin terminó; tick puede avanzar
static bool gFeedAsync = false;      // solape: reply al completar tick (no bloquea LM)
static bool gReleasePartBusy = false;
static bool gInFeedTick = false;     // evita reentrada feedStageTick vía feederPoll
static uint32_t gFeedBeginMs = 0;    // watchdog absoluto del feed (async/solape)
static uint8_t gSerialPollDepth = 0; // pollSerial anidado (SDO/CAN → feederPoll)
static char gDeferredSerialLine[512];
static bool gDeferredSerialPending = false;
static volatile bool gLmAbortRequested = false;
static volatile bool gFeedAbortRequested = false;

enum FeedStageError {
  FEED_STAGE_OK = 0,
  FEED_STAGE_ERR_BUSY,
  FEED_STAGE_ERR_NO_TARGET,
  FEED_STAGE_ERR_FEEDER,
  FEED_STAGE_ERR_LASER_R,
  FEED_STAGE_ERR_LASER_L,
  FEED_STAGE_ERR_LOST_R,
  FEED_STAGE_ERR_LOST_L,
  FEED_STAGE_ERR_SAFETY,
  FEED_STAGE_ERR_STOP,
  FEED_STAGE_ERR_MATERIAL_R,
  FEED_STAGE_ERR_MATERIAL_L,
  FEED_STAGE_ERR_MATERIAL_RL,
};

enum FeedStageSideWarn : uint8_t {
  FEED_WARN_NONE = 0,
  FEED_WARN_MATERIAL = 1,
};

struct FeedStageSideResult {
  bool laserOn;
  FeedStageSideWarn warn;
};

struct FeedStageResult {
  FeedStageError error;
  FeedStageSideResult side[MOTION_SIDE_COUNT];
};
struct FeedStageRequest {
  bool useR;
  bool useL;
  bool ignoreLaser;
  bool ignoreMaterial;  // purga: material puede seguir ausente
  bool waitNewEdge;     // solape tras corte: ON heredado no cuenta
  uint32_t laserTimeoutMs;
};

static FeedStageResult gLastFeedStage = {};

// ── Utilidades JSON plano (Serial) ──────────────────────────────────────────

static bool jsonFindKey(const char* json, const char* key, const char** valOut) {
  char needle[48];
  snprintf(needle, sizeof(needle), "\"%s\"", key);
  const char* p = strstr(json, needle);
  if (!p) return false;
  p = strchr(p + strlen(needle), ':');
  if (!p) return false;
  p++;
  while (*p == ' ' || *p == '\t') p++;
  *valOut = p;
  return true;
}

static float jsonReadFloat(const char* json, const char* key, float defVal) {
  const char* p = nullptr;
  if (!jsonFindKey(json, key, &p)) return defVal;
  return strtof(p, nullptr);
}

static long jsonReadLong(const char* json, const char* key, long defVal) {
  const char* p = nullptr;
  if (!jsonFindKey(json, key, &p)) return defVal;
  return strtol(p, nullptr, 10);
}

static bool jsonReadBool(const char* json, const char* key, bool defVal) {
  const char* p = nullptr;
  if (!jsonFindKey(json, key, &p)) return defVal;
  if (strncmp(p, "true", 4) == 0 || *p == '1') return true;
  if (strncmp(p, "false", 5) == 0 || *p == '0') return false;
  return defVal;
}

/* "cut" → PR1; cualquier otro / ausente → travel (PR2). */
static LmMoveProfile jsonReadLmProfile(const char* json, LmMoveProfile defVal) {
  const char* p = nullptr;
  if (!jsonFindKey(json, "profile", &p)) return defVal;
  while (*p == ' ' || *p == '"') p++;
  if (strncmp(p, "cut", 3) == 0) return LM_PROFILE_CUT;
  if (strncmp(p, "travel", 6) == 0) return LM_PROFILE_TRAVEL;
  return defVal;
}

static void runtimeInit(MotionRuntime* rt) {
  memset(rt, 0, sizeof(MotionRuntime));
}

static void dataLoadNvs() {
  motionDataSetDefaults(&gData);
  if (!gPrefs.begin("motion", true)) return;
  gData.targetLengthMm = gPrefs.getFloat("tgt_mm", gData.targetLengthMm);
  gData.toleranceMm = gPrefs.getFloat("tol_mm", gData.toleranceMm);
  gData.measureCompMm = gPrefs.getFloat("comp_mm", gData.measureCompMm);
  String model = gPrefs.getString("model", "");
  model.toCharArray(gData.modeloId, sizeof(gData.modeloId));
  gPrefs.end();
}

static void dataSaveNvs() {
  if (!gPrefs.begin("motion", false)) return;
  gPrefs.putFloat("tgt_mm", gData.targetLengthMm);
  gPrefs.putFloat("tol_mm", gData.toleranceMm);
  gPrefs.putFloat("comp_mm", gData.measureCompMm);
  gPrefs.putString("model", gData.modeloId);
  gPrefs.end();
}

static void pollSerial();
static void motionYieldMs(uint32_t ms);
static void canRxService();
static bool safetyIsActive();

// ── FeedStage (Bloque 1 — alimentación; encoder solo dual-speed T0) ──────────

static void initLasersHw() {
  pinMode(LASER_PIN_R, INPUT_PULLUP);
  pinMode(LASER_PIN_L, INPUT_PULLUP);
  pinMode(JOINT_PIN_R, INPUT_PULLUP);
  pinMode(JOINT_PIN_L, INPUT_PULLUP);
  pinMode(MATERIAL_PIN_R, INPUT_PULLUP);
  pinMode(MATERIAL_PIN_L, INPUT_PULLUP);
  pinMode(SAFETY_PIN, INPUT_PULLUP);
}

static bool safetyIsActive() {
  return digitalRead(SAFETY_PIN) == HIGH;
}

static bool laserIsOn(MotionSide side) {
  int pin = (side == MOTION_SIDE_R) ? LASER_PIN_R : LASER_PIN_L;
  int level = digitalRead(pin);
  if (LASER_ACTIVE_HIGH) return level == HIGH;
  return level == LOW;
}

static volatile bool gMaterialOn[MOTION_SIDE_COUNT] = {false, false};  // ON = presente
static volatile bool gMaterialGoneEvent[MOTION_SIDE_COUNT] = {false, false};  // latch ON→OFF
static uint32_t gMaterialEdgeMs[MOTION_SIDE_COUNT] = {0, 0};
static bool gMaterialInited = false;

// Avisos Serial diferidos (la tarea FreeRTOS no escribe Serial).
static volatile bool gNotifyMaterialOff[MOTION_SIDE_COUNT] = {false, false};
static TaskHandle_t gSensorTaskHandle = nullptr;

static bool materialRawOn(MotionSide side) {
  if (!PARAM_MATERIAL_SENSOR_ENABLE) return true;  // sin sensor: siempre presente
  int pin = (side == MOTION_SIDE_R) ? MATERIAL_PIN_R : MATERIAL_PIN_L;
  int level = digitalRead(pin);
  if (MATERIAL_ACTIVE_HIGH) return level == HIGH;
  return level == LOW;
}

static void printSensorEventJson(MotionSide side, const char* kind, bool active) {
  Serial.print(F("{\"op\":\"sensor_event\",\"side\":\""));
  Serial.print(side == MOTION_SIDE_R ? "R" : "L");
  Serial.print(F("\",\"kind\":\""));
  Serial.print(kind);
  Serial.print(F("\",\"active\":"));
  Serial.print(active ? "true" : "false");
  Serial.println(F("}"));
}

static void materialPoll(uint32_t nowMs) {
  if (!gMaterialInited) {
    for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
      gMaterialOn[i] = materialRawOn((MotionSide)i);
      gMaterialEdgeMs[i] = 0;
      gMaterialGoneEvent[i] = false;
    }
    gMaterialInited = true;
  }

  if (!PARAM_MATERIAL_SENSOR_ENABLE) {
    gMaterialOn[MOTION_SIDE_R] = true;
    gMaterialOn[MOTION_SIDE_L] = true;
    return;
  }

  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    bool raw = materialRawOn((MotionSide)i);
    if (raw == gMaterialOn[i]) {
      gMaterialEdgeMs[i] = 0;
      continue;
    }
    uint32_t needMs =
        raw ? PARAM_MATERIAL_DEBOUNCE_ON_MS : PARAM_MATERIAL_DEBOUNCE_OFF_MS;
    if (gMaterialEdgeMs[i] == 0) {
      gMaterialEdgeMs[i] = nowMs;
    } else if ((nowMs - gMaterialEdgeMs[i]) >= needMs) {
      bool wasOn = gMaterialOn[i];
      gMaterialOn[i] = raw;
      gMaterialEdgeMs[i] = 0;
      if (wasOn && !raw) {
        gMaterialGoneEvent[i] = true;
        gNotifyMaterialOff[i] = true;
      } else if (!wasOn && raw) {
        // Material de vuelta: un flanco viejo no debe seguir como “terminado”.
        gMaterialGoneEvent[i] = false;
      }
    }
  }
}

static void sensorEventsService() {
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    if (gNotifyMaterialOff[i]) {
      gNotifyMaterialOff[i] = false;
      printSensorEventJson((MotionSide)i, "material", false);
    }
  }
}

static void sensorTask(void* /*arg*/) {
  const TickType_t period = pdMS_TO_TICKS(PARAM_SENSOR_TASK_PERIOD_MS);
  TickType_t last = xTaskGetTickCount();
  for (;;) {
    materialPoll(millis());
    vTaskDelayUntil(&last, period);
  }
}

static void sensorTaskStart() {
  if (gSensorTaskHandle) return;
  xTaskCreatePinnedToCore(
      sensorTask,
      "sensors",
      PARAM_SENSOR_TASK_STACK,
      nullptr,
      PARAM_SENSOR_TASK_PRIO,
      &gSensorTaskHandle,
      0);
}

static bool materialIsOn(MotionSide side) {
  return gMaterialOn[side];
}

static void sensorEventsClear(bool clearR, bool clearL) {
  if (clearR) {
    gMaterialGoneEvent[MOTION_SIDE_R] = false;
    gNotifyMaterialOff[MOTION_SIDE_R] = false;
  }
  if (clearL) {
    gMaterialGoneEvent[MOTION_SIDE_L] = false;
    gNotifyMaterialOff[MOTION_SIDE_L] = false;
  }
}

static void motionPollEncoders() {
  gEncoders.update();
}

static const char* feedStageErrorName(FeedStageError err) {
  switch (err) {
    case FEED_STAGE_OK:
      return "ok";
    case FEED_STAGE_ERR_BUSY:
      return "busy";
    case FEED_STAGE_ERR_NO_TARGET:
      return "no_target";
    case FEED_STAGE_ERR_FEEDER:
      return "feeder_not_ready";
    case FEED_STAGE_ERR_LASER_R:
      return "laser_timeout_r";
    case FEED_STAGE_ERR_LASER_L:
      return "laser_timeout_l";
    case FEED_STAGE_ERR_LOST_R:
      return "laser_lost_r";
    case FEED_STAGE_ERR_LOST_L:
      return "laser_lost_l";
    case FEED_STAGE_ERR_SAFETY:
      return "safety";
    case FEED_STAGE_ERR_STOP:
      return "stopped";
    case FEED_STAGE_ERR_MATERIAL_R:
      return "material_r";
    case FEED_STAGE_ERR_MATERIAL_L:
      return "material_l";
    case FEED_STAGE_ERR_MATERIAL_RL:
      return "material_rl";
    default:
      return "unknown";
  }
}

static FeedStageError feedStageWarnToError(FeedStageSideWarn wR, FeedStageSideWarn wL,
                                          bool useR, bool useL) {
  bool r = useR && wR != FEED_WARN_NONE;
  bool l = useL && wL != FEED_WARN_NONE;
  if (r && l) return FEED_STAGE_ERR_MATERIAL_RL;
  if (r) return FEED_STAGE_ERR_MATERIAL_R;
  if (l) return FEED_STAGE_ERR_MATERIAL_L;
  return FEED_STAGE_OK;
}

/* Estado del FeedStage en curso (bloqueante o solape async con release_part). */
static FeedStageRequest gFeedReq;
static FeedStageResult gFeedOut;
static bool gFeedSideStopped[MOTION_SIDE_COUNT];
static bool gFeedSideValidated[MOTION_SIDE_COUNT];
static bool gFeedRunR = false;
static bool gFeedRunL = false;
/* Alimentación normal: ON al arrancar = ya en posición (no mueve ese lado).
 * waitNewEdge (solape): ON heredado no cuenta; V1 arranca igual; stop solo tras OFF→ON.
 * rawCount: referencia de movimiento V1→V2 (no afectada por setZero de medición). */
static bool gFeedLaserEdgeArmed[MOTION_SIDE_COUNT] = {true, true};
static FeedStageError gFeedFail = FEED_STAGE_OK;
static uint32_t gFeedT0 = 0;  // primer TX V1 (timeout láser / skew)
static uint32_t gFeedSideTxMs[MOTION_SIDE_COUNT] = {0, 0};  // TX V1 por lado
static uint32_t gFeedSideT0[MOTION_SIDE_COUNT] = {0, 0};  // inicio de movimiento real (V1→V2)
static bool gFeedSideStarted[MOTION_SIDE_COUNT] = {false, false};
static bool gFeedV1Confirmed[MOTION_SIDE_COUNT] = {false, false};
static int64_t gFeedMotionRefRaw[MOTION_SIDE_COUNT] = {0, 0};
static bool gFeedStartLPending = false;  // L espera skew tras V1 de R
static uint32_t gFeedStartLAt = 0;
static FeedStageSideWarn gFeedSideWarn[MOTION_SIDE_COUNT] = {
    FEED_WARN_NONE, FEED_WARN_NONE};
/* Latch del perfil PV del feed en curso (set_tune no altera el movimiento actual). */
static bool gFeedDualSpeed = false;
static uint32_t gFeedSpeedSwitchMs[MOTION_SIDE_COUNT] = {0, 0};  // independiente R/L
static uint32_t gFeedLaserDebounceMs = 0;  // ON continuo antes de paro
static uint32_t gFeedLaserOnSince[MOTION_SIDE_COUNT] = {0, 0};  // 0 = sin ventana
static uint32_t gFeedVel1Pps[MOTION_SIDE_COUNT] = {0, 0};
static uint32_t gFeedVel2Pps[MOTION_SIDE_COUNT] = {0, 0};
static bool gFeedSpeed2Sent[MOTION_SIDE_COUNT] = {false, false};
/* Re-StartPv si V1 no genera movimiento (solape/CAN); una vez por lado. */
static bool gFeedMotionKickDone[MOTION_SIDE_COUNT] = {false, false};
static const uint32_t FEED_MOTION_KICK_MS = 250u;
/* Diagnóstico compacto por lado (una línea al cerrar). */
struct FeedSideDiag {
  uint32_t tRecv;
  uint32_t tPrepDone;
  bool servoWasOn;
  bool didEnable;
  uint32_t tV1Tx;
  uint32_t tV1Ack;
  int64_t encRef;
  int64_t encStop;
  bool encStopOk;
  int32_t servoRef;
  int32_t servoStop;
  bool servoRefOk;
  bool servoStopOk;
  uint32_t tMotion;
  uint32_t tV2Tx;
  uint32_t tLaserOff;
  uint32_t tLaserOn;
  uint32_t tickGapMax;
  bool retried;
  bool v2ByTime;
};
static FeedSideDiag gFeedDiag[MOTION_SIDE_COUNT] = {};
static uint32_t gFeedLastTickMs = 0;
/* Confirmaciones SDO de 0x60FF en curso (no bloquean arranque L ni V2). */
static CanSdoPending gFeedVelSdo[MOTION_SIDE_COUNT] = {};
static uint32_t gFeedVelSdoDeadline[MOTION_SIDE_COUNT] = {0, 0};
static uint8_t gFeedVelSdoAttempts[MOTION_SIDE_COUNT] = {0, 0};
static uint8_t gFeedVelSdoPhase[MOTION_SIDE_COUNT] = {0, 0};  // 1=V1, 2=V2
static int32_t gFeedVelSdoCmd[MOTION_SIDE_COUNT] = {0, 0};
static uint32_t gFeedVelSdoTTx[MOTION_SIDE_COUNT] = {0, 0};

/* Durante feed async no tirar ACK SDO: canServiceRxDrain los descarta y el
 * solape se queda sin V2/timeout (release_part / loop). */
static void canRxService() {
  if (gFeedStageBusy && gFeedTickable) {
    feederVelPendService(gFeedVelSdo, MOTION_SIDE_COUNT);
  } else {
    canServiceRxDrain();
  }
}

static bool feedStageHealthyDone(MotionSide side) {
  if (side == MOTION_SIDE_R && !gFeedReq.useR) return false;
  if (side == MOTION_SIDE_L && !gFeedReq.useL) return false;
  // Warn de material es informativo: si el láser llegó, el lado cuenta como hecho.
  return gFeedSideValidated[side] && gFeedOut.side[side].laserOn;
}

static void feedVelSdoClear(MotionSide side) {
  int i = (int)side;
  gFeedVelSdo[i] = {};
  gFeedVelSdoDeadline[i] = 0;
  gFeedVelSdoAttempts[i] = 0;
  gFeedVelSdoPhase[i] = 0;
  gFeedVelSdoCmd[i] = 0;
  gFeedVelSdoTTx[i] = 0;
}

static int64_t feedEncoderRaw(MotionSide side) {
  return (side == MOTION_SIDE_R) ? gEncoders.right().rawCount : gEncoders.left().rawCount;
}

/* 0x6064 posición actual del servo CAN. Timeout corto: no alargar el paro por láser. */
static bool feedReadServoPos(MotionSide side, int32_t* out) {
  return canReadSdoI32(feederNode(side), SERVO_OD_POSITION_ACTUAL, 0, out, 80);
}

static const uint8_t FEED_LASER_LOG_MAX = 12;

struct FeedLaserLog {
  int rawStart;
  bool onStart;
  int rawStop;
  bool onStop;
  int rawAfter;
  bool onAfter;
  bool stopped;
  bool encOk;
  int64_t encRef;
  int64_t encStop;
  bool servoOk;
  int32_t servoRef;
  int32_t servoStop;
  uint32_t stopMs;
  uint8_t n;
  uint8_t dropped;
  uint16_t dt[FEED_LASER_LOG_MAX];
  int raw[FEED_LASER_LOG_MAX];
  bool on[FEED_LASER_LOG_MAX];
  bool lastOn;
  bool seen;
};

static FeedLaserLog gFeedLaserLog[MOTION_SIDE_COUNT] = {};
static bool gFeedLaserLogActive = false;

static int laserRawLevel(MotionSide side) {
  int pin = (side == MOTION_SIDE_R) ? LASER_PIN_R : LASER_PIN_L;
  return digitalRead(pin);
}

static bool laserLevelOn(int level) {
  if (LASER_ACTIVE_HIGH) return level == HIGH;
  return level == LOW;
}

static void feedLaserLogReset() {
  memset(gFeedLaserLog, 0, sizeof(gFeedLaserLog));
  gFeedLaserLogActive = true;
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    gFeedLaserLog[i].rawStart = -1;
    gFeedLaserLog[i].rawStop = -1;
    gFeedLaserLog[i].rawAfter = -1;
  }
}

static void feedLaserLogSample(MotionSide side, bool start) {
  if (!gFeedLaserLogActive) return;
  int i = (int)side;
  int raw = laserRawLevel(side);
  bool on = laserLevelOn(raw);
  FeedLaserLog& lg = gFeedLaserLog[i];
  if (start || !lg.seen) {
    lg.rawStart = raw;
    lg.onStart = on;
    lg.lastOn = on;
    lg.seen = true;
    return;
  }
  if (on == lg.lastOn) return;
  lg.lastOn = on;
  if (lg.n >= FEED_LASER_LOG_MAX) {
    if (lg.dropped < 255) lg.dropped++;
    return;
  }
  uint32_t dt = millis() - gFeedBeginMs;
  lg.dt[lg.n] = (dt > 65535u) ? 65535u : (uint16_t)dt;
  lg.raw[lg.n] = raw;
  lg.on[lg.n] = on;
  lg.n++;
}

static void feedLaserLogStop(MotionSide side) {
  if (!gFeedLaserLogActive) return;
  int i = (int)side;
  FeedLaserLog& lg = gFeedLaserLog[i];
  lg.rawStop = laserRawLevel(side);
  lg.onStop = laserLevelOn(lg.rawStop);
  lg.stopped = true;
  lg.stopMs = millis() - gFeedBeginMs;
  gEncoders.update();
  lg.encRef = gFeedMotionRefRaw[i];
  lg.encStop = feedEncoderRaw(side);
  lg.encOk = true;
  gFeedDiag[i].encStop = lg.encStop;
  gFeedDiag[i].encStopOk = true;
  int32_t servoPos = 0;
  if (feedReadServoPos(side, &servoPos)) {
    gFeedDiag[i].servoStop = servoPos;
    gFeedDiag[i].servoStopOk = true;
    if (gFeedDiag[i].servoRefOk) {
      lg.servoRef = gFeedDiag[i].servoRef;
      lg.servoStop = servoPos;
      lg.servoOk = true;
    }
  }
}

static void feedLaserLogAfter(MotionSide side) {
  if (!gFeedLaserLogActive) return;
  int i = (int)side;
  FeedLaserLog& lg = gFeedLaserLog[i];
  lg.rawAfter = laserRawLevel(side);
  lg.onAfter = laserLevelOn(lg.rawAfter);
}

static void feedLaserLogPrintSide(MotionSide side, int rawEnd) {
  int i = (int)side;
  const FeedLaserLog& lg = gFeedLaserLog[i];
  bool onEnd = laserLevelOn(rawEnd);
  Serial.print(F("{\"op\":\"laser_log\",\"side\":\""));
  Serial.print(side == MOTION_SIDE_R ? 'R' : 'L');
  Serial.print(F("\",\"edge\":"));
  Serial.print(gFeedReq.waitNewEdge ? "true" : "false");
  Serial.print(F(",\"start_raw\":"));
  Serial.print(lg.rawStart);
  Serial.print(F(",\"start_on\":"));
  Serial.print(lg.onStart ? "true" : "false");
  Serial.print(F(",\"stop_raw\":"));
  Serial.print(lg.rawStop);
  Serial.print(F(",\"stop_on\":"));
  Serial.print(lg.stopped ? (lg.onStop ? "true" : "false") : "null");
  Serial.print(F(",\"after_raw\":"));
  Serial.print(lg.rawAfter);
  Serial.print(F(",\"after_on\":"));
  Serial.print(lg.stopped ? (lg.onAfter ? "true" : "false") : "null");
  Serial.print(F(",\"end_raw\":"));
  Serial.print(rawEnd);
  Serial.print(F(",\"end_on\":"));
  Serial.print(onEnd ? "true" : "false");
  Serial.print(F(",\"mark\":"));
  Serial.print(gFeedOut.side[i].laserOn ? "true" : "false");
  Serial.print(F(",\"stop_ms\":"));
  Serial.print(lg.stopped ? lg.stopMs : 0u);
  Serial.print(F(",\"enc_ref\":"));
  Serial.print((long)(lg.encOk ? lg.encRef : gFeedDiag[i].encRef));
  Serial.print(F(",\"enc_stop\":"));
  if (lg.encOk) Serial.print((long)lg.encStop);
  else Serial.print(F("null"));
  Serial.print(F(",\"enc_delta\":"));
  if (lg.encOk) Serial.print((long)(lg.encStop - lg.encRef));
  else Serial.print(F("null"));
  Serial.print(F(",\"servo_ref\":"));
  if (lg.servoOk || gFeedDiag[i].servoRefOk) {
    Serial.print((long)(lg.servoOk ? lg.servoRef : gFeedDiag[i].servoRef));
  } else {
    Serial.print(F("null"));
  }
  Serial.print(F(",\"servo_stop\":"));
  if (lg.servoOk || gFeedDiag[i].servoStopOk) {
    Serial.print((long)(lg.servoOk ? lg.servoStop : gFeedDiag[i].servoStop));
  } else {
    Serial.print(F("null"));
  }
  Serial.print(F(",\"servo_delta\":"));
  if (lg.servoOk) Serial.print((long)(lg.servoStop - lg.servoRef));
  else if (gFeedDiag[i].servoRefOk && gFeedDiag[i].servoStopOk)
    Serial.print((long)(gFeedDiag[i].servoStop - gFeedDiag[i].servoRef));
  else
    Serial.print(F("null"));
  Serial.print(F(",\"chg\":["));
  for (uint8_t k = 0; k < lg.n; k++) {
    if (k) Serial.print(',');
    Serial.print('[');
    Serial.print(lg.dt[k]);
    Serial.print(',');
    Serial.print(lg.raw[k]);
    Serial.print(',');
    Serial.print(lg.on[k] ? 1 : 0);
    Serial.print(']');
  }
  Serial.print(F("],\"drop\":"));
  Serial.print(lg.dropped);
  Serial.println(F("}"));
}

static void feedDiagPrintSide(MotionSide side) {
  int i = (int)side;
  const FeedSideDiag& d = gFeedDiag[i];
  Serial.print(F("{\"op\":\"feed_diag\",\"side\":\""));
  Serial.print(side == MOTION_SIDE_R ? 'R' : 'L');
  Serial.print(F("\",\"servo_was_on\":"));
  Serial.print(d.servoWasOn ? "true" : "false");
  Serial.print(F(",\"did_enable\":"));
  Serial.print(d.didEnable ? "true" : "false");
  Serial.print(F(",\"prep_ms\":"));
  Serial.print(d.tPrepDone && d.tRecv ? (d.tPrepDone - d.tRecv) : 0u);
  Serial.print(F(",\"v1_tx\":"));
  Serial.print(d.tV1Tx);
  Serial.print(F(",\"v1_ack\":"));
  Serial.print(d.tV1Ack);
  Serial.print(F(",\"enc_ref\":"));
  Serial.print((long)d.encRef);
  Serial.print(F(",\"enc_stop\":"));
  if (d.encStopOk) Serial.print((long)d.encStop);
  else Serial.print(F("null"));
  Serial.print(F(",\"enc_delta\":"));
  if (d.encStopOk) Serial.print((long)(d.encStop - d.encRef));
  else Serial.print(F("null"));
  Serial.print(F(",\"servo_ref\":"));
  if (d.servoRefOk) Serial.print((long)d.servoRef);
  else Serial.print(F("null"));
  Serial.print(F(",\"servo_stop\":"));
  if (d.servoStopOk) Serial.print((long)d.servoStop);
  else Serial.print(F("null"));
  Serial.print(F(",\"servo_delta\":"));
  if (d.servoRefOk && d.servoStopOk) Serial.print((long)(d.servoStop - d.servoRef));
  else Serial.print(F("null"));
  Serial.print(F(",\"t_motion\":"));
  Serial.print(d.tMotion);
  Serial.print(F(",\"v1_hold_ms\":"));
  Serial.print(d.tMotion && d.tV2Tx && !d.v2ByTime && (int32_t)(d.tV2Tx - d.tMotion) >= 0 ? (d.tV2Tx - d.tMotion) : 0u);
  Serial.print(F(",\"v2_tx\":"));
  Serial.print(d.tV2Tx);
  Serial.print(F(",\"retry\":"));
  Serial.print(d.retried ? "true" : "false");
  Serial.print(F(",\"v2_by_time\":"));
  Serial.print(d.v2ByTime ? "true" : "false");
  Serial.print(F(",\"v2_pps\":"));
  Serial.print(gFeedVel2Pps[i]);
  Serial.print(F(",\"laser_off\":"));
  Serial.print(d.tLaserOff);
  Serial.print(F(",\"laser_on\":"));
  Serial.print(d.tLaserOn);
  Serial.print(F(",\"tick_gap_max\":"));
  Serial.print(d.tickGapMax);
  Serial.println(F("}"));
}

static void feedVelSdoArm(MotionSide side, int32_t cmd, uint8_t phase, uint32_t tTx) {
  int i = (int)side;
  gFeedVelSdo[i] = {feederNode(side), SERVO_OD_TARGET_VELOCITY, 0, true, false, false};
  gFeedVelSdoDeadline[i] = tTx + FEEDER_SDO_CONFIRM_MS;
  gFeedVelSdoAttempts[i] = 1;
  gFeedVelSdoPhase[i] = phase;
  gFeedVelSdoCmd[i] = cmd;
  gFeedVelSdoTTx[i] = tTx;
}

/* Emite 0x60FF (PDO 1-frame o SDO). PDO: confirmado al TX; SDO: ack async.
 * phase 1 (V1): permite arrancar un lado aún marcado stopped (skew L).
 * phase 2 (V2): no escribe si ese lado ya paró. */
static bool feedVelFire(MotionSide side, int32_t cmd, uint8_t phase, uint32_t* tTxOut) {
  int i = (int)side;
  if (phase == 2 && gFeedSideStopped[i]) return false;
  uint32_t tTx = 0;
  if (!feederSetPvVelocityTx(side, cmd, &tTx)) return false;
  if (tTxOut) *tTxOut = tTx;
  if (feederPvUsesPdo(side)) {
    feedVelSdoClear(side);
    if (phase == 1) {
      gFeedV1Confirmed[i] = true;
      if (!gFeedDiag[i].tV1Ack) gFeedDiag[i].tV1Ack = tTx;
    }
    return true;
  }
  feedVelSdoArm(side, cmd, phase, tTx);
  return true;
}

static void feedVelSdoService() {
  feederVelPendService(gFeedVelSdo, MOTION_SIDE_COUNT);
  uint32_t nowMs = millis();
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    if (!gFeedVelSdo[i].active) continue;
    MotionSide side = (MotionSide)i;
    if (gFeedSideStopped[i]) {
      feedVelSdoClear(side);  // no rearmar velocidad tras paro
      continue;
    }
    if (gFeedVelSdo[i].done) {
      bool ok = gFeedVelSdo[i].ok;
      if (ok) {
        if (gFeedVelSdoPhase[i] == 1) {
          gFeedV1Confirmed[i] = true;
          if (!gFeedDiag[i].tV1Ack) gFeedDiag[i].tV1Ack = nowMs;
        }
        gFeedVelSdo[i].active = false;
        continue;
      }
      if (gFeedVelSdoAttempts[i] < 2) {
        uint32_t tTx = 0;
        if (feederSetPvVelocityTx(side, gFeedVelSdoCmd[i], &tTx)) {
          uint8_t ph = gFeedVelSdoPhase[i];
          int32_t cmd = gFeedVelSdoCmd[i];
          feedVelSdoArm(side, cmd, ph, tTx);
          gFeedVelSdoAttempts[i] = 2;
          continue;
        }
      }
      gFeedVelSdo[i].active = false;
      gFeedFail = FEED_STAGE_ERR_FEEDER;
      feederStopAll();
      continue;
    }
    if (nowMs < gFeedVelSdoDeadline[i]) continue;
    if (gFeedVelSdoAttempts[i] < 2) {
      uint32_t tTx = 0;
      if (feederSetPvVelocityTx(side, gFeedVelSdoCmd[i], &tTx)) {
        gFeedVelSdo[i].done = false;
        gFeedVelSdo[i].ok = false;
        gFeedVelSdoDeadline[i] = tTx + FEEDER_SDO_CONFIRM_MS;
        gFeedVelSdoAttempts[i] = 2;
        gFeedVelSdoTTx[i] = tTx;  // reintento: no reinicia gFeedSideT0
        continue;
      }
    }
    gFeedVelSdo[i].active = false;
    gFeedFail = FEED_STAGE_ERR_FEEDER;
    feederStopAll();
  }
}

static FeedStageRequest feedStageDefaultRequest() {
  FeedStageRequest req;
  req.useR = true;
  req.useL = true;
  req.ignoreLaser = false;
  req.ignoreMaterial = false;
  req.waitNewEdge = false;
  req.laserTimeoutMs = PARAM_FEED_STAGE_LASER_TIMEOUT_MS;
  return req;
}

static void printFeedStageResultJson(const FeedStageResult& r);

/* Un solo reintento inmediato, sin reiniciar el timeout ni volver a V1. */
static bool feedStageResumeSide(MotionSide side) {
  int i = (int)side;
  int32_t cmd = feederSignedVelocityPps(side, gFeedVel2Pps[i]);
  uint32_t tx = millis();
  if (!feederStartPv(side, cmd)) return false;
  gFeedDiag[i].retried = true;
  if (!gFeedSpeed2Sent[i]) gFeedDiag[i].tV2Tx = tx;
  gFeedSpeed2Sent[i] = true;
  gFeedSideStopped[i] = false;
  gFeedLaserOnSince[i] = 0;
  if (side == MOTION_SIDE_R) gFeedRunR = true;
  else gFeedRunL = true;
  gFeedOut.side[i].laserOn = false;
  gFeedSideValidated[i] = false;
  return true;
}

/* Paro por láser (begin o tick). false = fallo de paro (gFeedFail seteado). */
static bool feedStageStopForLaser(MotionSide side) {
  int i = (int)side;
  if (gFeedSideStopped[i]) return true;
  gFeedLaserOnSince[i] = 0;
  feedLaserLogStop(side);
  // Recoger confirms SDO pendientes (fallback) antes del paro.
  feederVelPendService(gFeedVelSdo, MOTION_SIDE_COUNT);
  feedVelSdoClear(side);
  gFeedSideStopped[i] = true;
  bool stopOk = feederStop(side);  /* PDO: 1 frame 60FF=0 */
  if (!stopOk) {
    gFeedFail = FEED_STAGE_ERR_FEEDER;
    return false;
  }
  feedLaserLogAfter(side);
  // La marca solo vale si el láser de ese lado sigue ON al terminar la parada.
  if (!laserIsOn(side)) {
    if (gLmAbortRequested || gFeedAbortRequested || safetyIsActive()) {
      gFeedFail = safetyIsActive() ? FEED_STAGE_ERR_SAFETY : FEED_STAGE_ERR_STOP;
      return false;
    }
    if (gFeedDiag[i].retried || !gFeedVel2Pps[i] || gFeedVel2Pps[i] >= gFeedVel1Pps[i] ||
        millis() - gFeedT0 >= gFeedReq.laserTimeoutMs) {
      gFeedFail = side == MOTION_SIDE_R ? FEED_STAGE_ERR_LOST_R : FEED_STAGE_ERR_LOST_L;
      return false;
    }
    if (side == MOTION_SIDE_R) gFeedRunR = false;
    else gFeedRunL = false;
    if (!feedStageResumeSide(side)) {
      gFeedFail = FEED_STAGE_ERR_FEEDER;
      return false;
    }
    return true;
  }
  gFeedOut.side[i].laserOn = true;
  gFeedSideValidated[i] = true;
  if (side == MOTION_SIDE_R) gFeedRunR = false;
  else gFeedRunL = false;
  return true;
}

/** Latch de warn de material: no detiene el feeder; el lazo de láser intenta completar. */
static void feedStageWarnSide(MotionSide side, FeedStageSideWarn warn) {
  int i = (int)side;
  if (gFeedSideWarn[i] != FEED_WARN_NONE) return;
  gFeedSideWarn[i] = warn;
  gFeedOut.side[i].warn = warn;
}

static void feedStageFinish() {
  gFeedTickable = false;
  gFeedStartLPending = false;
  feedVelSdoClear(MOTION_SIDE_R);
  feedVelSdoClear(MOTION_SIDE_L);
  if (!feederStopAll() && gFeedFail == FEED_STAGE_OK) gFeedFail = FEED_STAGE_ERR_FEEDER;
  // Muestreo solo para log; no invalidar un lado ya validado si el láser cae
  // mientras espera al otro.
  const int rawEnd[] = {laserRawLevel(MOTION_SIDE_R), laserRawLevel(MOTION_SIDE_L)};
  if (gFeedFail == FEED_STAGE_OK && (gLmAbortRequested || gFeedAbortRequested))
    gFeedFail = FEED_STAGE_ERR_STOP;
  if (gFeedFail == FEED_STAGE_OK && safetyIsActive()) gFeedFail = FEED_STAGE_ERR_SAFETY;
  if (gFeedFail != FEED_STAGE_OK) gFeedOut.error = gFeedFail;
  gLastFeedStage = gFeedOut;
  gFeedStageBusy = false;
  if (gFeedLaserLogActive) {
    if (gFeedReq.useR) feedLaserLogPrintSide(MOTION_SIDE_R, rawEnd[MOTION_SIDE_R]);
    if (gFeedReq.useL) feedLaserLogPrintSide(MOTION_SIDE_L, rawEnd[MOTION_SIDE_L]);
    gFeedLaserLogActive = false;
  }
  if (gFeedReq.useR) feedDiagPrintSide(MOTION_SIDE_R);
  if (gFeedReq.useL) feedDiagPrintSide(MOTION_SIDE_L);
}

static bool feedStageStartSideNow(MotionSide side);

/* true = arrancó (tickable). false = error inmediato en gFeedOut. */
static bool feedStageBegin(FeedStageRequest req) {
  gFeedOut = {};
  gFeedAbortRequested = false;
  gLmAbortRequested = false;
  if (gFeedStageBusy) {
    gFeedOut.error = FEED_STAGE_ERR_BUSY;
    return false;
  }
  feedLaserLogReset();
  if ((req.useR && !gRt.feederReady[MOTION_SIDE_R]) ||
      (req.useL && !gRt.feederReady[MOTION_SIDE_L])) {
    gFeedOut.error = FEED_STAGE_ERR_FEEDER;
    return false;
  }
  if (safetyIsActive()) {
    gFeedOut.error = FEED_STAGE_ERR_SAFETY;
    return false;
  }

  gFeedStageBusy = true;
  gFeedTickable = false;
  gFeedReq = req;
  gFeedFail = FEED_STAGE_OK;
  gFeedSideWarn[MOTION_SIDE_R] = FEED_WARN_NONE;
  gFeedSideWarn[MOTION_SIDE_L] = FEED_WARN_NONE;
  gFeedBeginMs = millis();
  gFeedT0 = 0;
  gFeedSideTxMs[MOTION_SIDE_R] = 0;
  gFeedSideTxMs[MOTION_SIDE_L] = 0;
  gFeedSideT0[MOTION_SIDE_R] = 0;
  gFeedSideT0[MOTION_SIDE_L] = 0;
  gFeedSideStarted[MOTION_SIDE_R] = false;
  gFeedSideStarted[MOTION_SIDE_L] = false;
  gFeedV1Confirmed[MOTION_SIDE_R] = false;
  gFeedV1Confirmed[MOTION_SIDE_L] = false;
  gFeedMotionRefRaw[MOTION_SIDE_R] = 0;
  gFeedMotionRefRaw[MOTION_SIDE_L] = 0;
  gFeedStartLPending = false;
  gFeedStartLAt = 0;
  gFeedLastTickMs = 0;
  memset(gFeedDiag, 0, sizeof(gFeedDiag));
  gFeedDiag[MOTION_SIDE_R].tRecv = gFeedBeginMs;
  gFeedDiag[MOTION_SIDE_L].tRecv = gFeedBeginMs;
  feedVelSdoClear(MOTION_SIDE_R);
  feedVelSdoClear(MOTION_SIDE_L);
  gFeedMotionKickDone[MOTION_SIDE_R] = false;
  gFeedMotionKickDone[MOTION_SIDE_L] = false;
  gFeedDualSpeed = gTune.dualSpeedEnable;
  gFeedLaserDebounceMs = gTune.laserDebounceMs;
  if (gFeedLaserDebounceMs > PARAM_FEED_LASER_DEBOUNCE_MS_MAX)
    gFeedLaserDebounceMs = PARAM_FEED_LASER_DEBOUNCE_MS_MAX;
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    gFeedSpeedSwitchMs[i] = gTune.feeder[i].speedSwitchMs;
    gFeedLaserOnSince[i] = 0;
    gFeedVel1Pps[i] = gTune.feeder[i].profileVelocityPps;
    gFeedVel2Pps[i] = gTune.feeder[i].secondaryVelocityPps;
    if (gFeedVel2Pps[i] > gFeedVel1Pps[i]) gFeedVel2Pps[i] = gFeedVel1Pps[i];
    // dual OFF: sin cambio V1→V2 (evita arrastre a 5 rpm con latch viejo).
    if (!gFeedDualSpeed) {
      gFeedVel2Pps[i] = gFeedVel1Pps[i];
      gFeedSpeedSwitchMs[i] = 0;
    }
    gFeedSpeed2Sent[i] = false;
  }

  // Alimentación normal: láser ya ON = material en posición. Ese lado no se mueve.
  // Solape (waitNewEdge): ON heredado no detiene; V1 arranca igual; stop tras OFF→ON.
  bool positioned[MOTION_SIDE_COUNT] = {false, false};
  if (!req.ignoreLaser && !req.waitNewEdge) {
    if (req.useR) positioned[MOTION_SIDE_R] = laserIsOn(MOTION_SIDE_R);
    if (req.useL) positioned[MOTION_SIDE_L] = laserIsOn(MOTION_SIDE_L);
  }
  if (req.useR) feedLaserLogSample(MOTION_SIDE_R, true);
  if (req.useL) feedLaserLogSample(MOTION_SIDE_L, true);
  // waitNewEdge + láser ON: no armado (falta OFF). No retrasa V1.
  gFeedLaserEdgeArmed[MOTION_SIDE_R] =
      !req.useR || req.ignoreLaser || !req.waitNewEdge || !laserIsOn(MOTION_SIDE_R);
  gFeedLaserEdgeArmed[MOTION_SIDE_L] =
      !req.useL || req.ignoreLaser || !req.waitNewEdge || !laserIsOn(MOTION_SIDE_L);

  gFeedRunR = req.useR && !positioned[MOTION_SIDE_R];
  gFeedRunL = req.useL && !positioned[MOTION_SIDE_L];
  gFeedSideStopped[MOTION_SIDE_R] = !gFeedRunR;
  gFeedSideStopped[MOTION_SIDE_L] = !gFeedRunL;
  gFeedSideValidated[MOTION_SIDE_R] = !req.useR;
  gFeedSideValidated[MOTION_SIDE_L] = !req.useL;

  // No heredar latches viejos si el material ya está presente al arrancar.
  if (req.useR && materialIsOn(MOTION_SIDE_R)) {
    gMaterialGoneEvent[MOTION_SIDE_R] = false;
  }
  if (req.useL && materialIsOn(MOTION_SIDE_L)) {
    gMaterialGoneEvent[MOTION_SIDE_L] = false;
  }

  if (!req.ignoreMaterial && req.useR && !materialIsOn(MOTION_SIDE_R)) {
    gMaterialGoneEvent[MOTION_SIDE_R] = true;
    feedStageWarnSide(MOTION_SIDE_R, FEED_WARN_MATERIAL);
  }
  if (!req.ignoreMaterial && req.useL && !materialIsOn(MOTION_SIDE_L)) {
    gMaterialGoneEvent[MOTION_SIDE_L] = true;
    feedStageWarnSide(MOTION_SIDE_L, FEED_WARN_MATERIAL);
  }
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    if (!positioned[i]) continue;
    gFeedOut.side[i].laserOn = true;
    gFeedSideValidated[i] = true;
    // Sin movimiento: deltas en cero para el log (mismo formato que paro por láser).
    MotionSide side = (MotionSide)i;
    gEncoders.update();
    int64_t raw = feedEncoderRaw(side);
    gFeedLaserLog[i].encRef = raw;
    gFeedLaserLog[i].encStop = raw;
    gFeedLaserLog[i].encOk = true;
    gFeedDiag[i].encRef = raw;
    gFeedDiag[i].encStop = raw;
    gFeedDiag[i].encStopOk = true;
    int32_t servoPos = 0;
    if (feedReadServoPos(side, &servoPos)) {
      gFeedLaserLog[i].servoRef = servoPos;
      gFeedLaserLog[i].servoStop = servoPos;
      gFeedLaserLog[i].servoOk = true;
      gFeedDiag[i].servoRef = servoPos;
      gFeedDiag[i].servoStop = servoPos;
      gFeedDiag[i].servoRefOk = true;
      gFeedDiag[i].servoStopOk = true;
    }
  }
  if (gFeedFail == FEED_STAGE_OK && gFeedRunR) {
    gFeedDiag[MOTION_SIDE_R].servoWasOn = feederServoIsOn(MOTION_SIDE_R);
    gFeedDiag[MOTION_SIDE_R].didEnable = !gFeedDiag[MOTION_SIDE_R].servoWasOn;
    if (!feederEnsureServoOn(MOTION_SIDE_R)) gFeedFail = FEED_STAGE_ERR_FEEDER;
  }
  if (gFeedFail == FEED_STAGE_OK && gFeedRunL) {
    gFeedDiag[MOTION_SIDE_L].servoWasOn = feederServoIsOn(MOTION_SIDE_L);
    gFeedDiag[MOTION_SIDE_L].didEnable = !gFeedDiag[MOTION_SIDE_L].servoWasOn;
    if (!feederEnsureServoOn(MOTION_SIDE_L)) gFeedFail = FEED_STAGE_ERR_FEEDER;
  }
  if (gFeedFail == FEED_STAGE_OK && gFeedRunR) {
    if (!feederPreparePv(MOTION_SIDE_R)) gFeedFail = FEED_STAGE_ERR_FEEDER;
  }
  if (gFeedFail == FEED_STAGE_OK && gFeedRunL) {
    if (!feederPreparePv(MOTION_SIDE_L)) gFeedFail = FEED_STAGE_ERR_FEEDER;
  }
  gFeedDiag[MOTION_SIDE_R].tPrepDone = millis();
  gFeedDiag[MOTION_SIDE_L].tPrepDone = gFeedDiag[MOTION_SIDE_R].tPrepDone;
  // Misma lógica normal/paralelo: V1 al arrancar (PDO/SDO 60FF; sin Halt).
  // Warn de material no impide intentar llegar al láser.
  const bool fireR = gFeedRunR;
  const bool fireL = gFeedRunL;
  if (gFeedFail == FEED_STAGE_OK && (fireR || fireL)) {
    if (gLmAbortRequested || gFeedAbortRequested) {
      gFeedFail = FEED_STAGE_ERR_STOP;
    } else if (fireR && fireL) {
      if (!feedStageStartSideNow(MOTION_SIDE_R)) {
        gFeedFail = FEED_STAGE_ERR_FEEDER;
        feederStopAll();
      } else {
        gFeedSideStopped[MOTION_SIDE_L] = true;  // L aún no alimenta
        gFeedSideStarted[MOTION_SIDE_L] = false;
        gFeedStartLPending = true;
        gFeedStartLAt = gFeedSideTxMs[MOTION_SIDE_R] + PARAM_FEED_DUAL_START_SKEW_MS;
      }
    } else if (fireR) {
      if (!feedStageStartSideNow(MOTION_SIDE_R)) {
        gFeedFail = FEED_STAGE_ERR_FEEDER;
        feederStopAll();
      }
    } else {
      if (!feedStageStartSideNow(MOTION_SIDE_L)) {
        gFeedFail = FEED_STAGE_ERR_FEEDER;
        feederStopAll();
      }
    }
  }

  if (gFeedFail != FEED_STAGE_OK) {
    feedStageFinish();
    return false;
  }

  // Ambos lados ya cerrados (láser al inicio/probe y/o warn): cerrar ya.
  if (gFeedSideValidated[MOTION_SIDE_R] && gFeedSideValidated[MOTION_SIDE_L]) {
    bool anyHealthy = feedStageHealthyDone(MOTION_SIDE_R) || feedStageHealthyDone(MOTION_SIDE_L);
    if (!anyHealthy) {
      gFeedFail = feedStageWarnToError(
          gFeedSideWarn[MOTION_SIDE_R], gFeedSideWarn[MOTION_SIDE_L], req.useR, req.useL);
      if (gFeedFail == FEED_STAGE_OK) gFeedFail = FEED_STAGE_ERR_FEEDER;
    } else {
      gFeedOut.error = FEED_STAGE_OK;
    }
    feedStageFinish();
    return false;  // terminó en begin; caller usa gLastFeedStage / gFeedOut
  }

  gFeedTickable = true;
  return true;
}

static bool feedStageStartSideNow(MotionSide side) {
  int i = (int)side;
  // Referencia de movimiento justo antes de V1 (rawCount; setZero de medición no la pisa).
  gEncoders.update();
  gFeedMotionRefRaw[i] = feedEncoderRaw(side);
  gFeedDiag[i].encRef = gFeedMotionRefRaw[i];
  {
    int32_t servoPos = 0;
    if (feedReadServoPos(side, &servoPos)) {
      gFeedDiag[i].servoRef = servoPos;
      gFeedDiag[i].servoRefOk = true;
    }
  }
  gFeedV1Confirmed[i] = false;
  gFeedSideT0[i] = 0;
  gFeedSpeed2Sent[i] = false;

  int32_t cmd = feederSignedVelocityPps(side, gFeedVel1Pps[i]);
  uint32_t tTx = 0;
  gFeedSideStopped[i] = false;
  // Una consigna V1 (PDO preferente).
  if (!feederSetPvVelocityTx(side, cmd, &tTx)) {
    gFeedSideStopped[i] = true;
    return false;
  }
  if (feederPvUsesPdo(side)) {
    feedVelSdoClear(side);
  } else {
    feedVelSdoArm(side, cmd, 1, tTx);
  }
  gFeedV1Confirmed[i] = feederPvUsesPdo(side);  /* SDO: confirm en feedVelSdoService */
  if (gFeedV1Confirmed[i]) gFeedDiag[i].tV1Ack = tTx;
  gFeedSideStarted[i] = true;
  gFeedSideTxMs[i] = tTx;
  gFeedDiag[i].tV1Tx = tTx;
  if (!gFeedT0) gFeedT0 = tTx;
  if (side == MOTION_SIDE_L) gFeedStartLPending = false;
  return true;
}

/* Reafirma V1 + nueva ref encoder. Solape edge: al ver OFF, o si V1 no movió el eje. */
static bool feedStageKickPv(MotionSide side, bool markRetry) {
  int i = (int)side;
  if (gFeedSideStopped[i]) return true;
  gEncoders.update();
  gFeedMotionRefRaw[i] = feedEncoderRaw(side);
  gFeedDiag[i].encRef = gFeedMotionRefRaw[i];
  {
    int32_t servoPos = 0;
    if (feedReadServoPos(side, &servoPos)) {
      gFeedDiag[i].servoRef = servoPos;
      gFeedDiag[i].servoRefOk = true;
    }
  }
  gFeedSideT0[i] = 0;
  gFeedDiag[i].tMotion = 0;
  gFeedSpeed2Sent[i] = false;
  int32_t cmd = feederSignedVelocityPps(side, gFeedVel1Pps[i]);
  if (!feederStartPv(side, cmd)) return false;
  uint32_t now = millis();
  gFeedV1Confirmed[i] = true;
  gFeedSideStarted[i] = true;
  gFeedDiag[i].tV1Tx = now;
  gFeedDiag[i].tV1Ack = now;
  // No reinicia sideTx: el timeout láser sigue desde el primer TX.
  if (markRetry) gFeedDiag[i].retried = true;
  return true;
}

static bool feedStageStartLNow() {
  return feedStageStartSideNow(MOTION_SIDE_L);
}

/* T0 V1→V2: tras V1 confirmado, ≥8 counts vs referencia previa al TX. */
static void feedStageArmMotionT0(uint32_t nowMs) {
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    if (!gFeedSideStarted[i] || gFeedSideStopped[i] || gFeedSideT0[i]) continue;
    if (!gFeedV1Confirmed[i]) continue;
    MotionSide side = (MotionSide)i;
    int64_t raw = feedEncoderRaw(side);
    int64_t d = raw - gFeedMotionRefRaw[i];
    if (d < 0) d = -d;
    if (d < (int64_t)PARAM_FEED_MOTION_START_COUNTS) continue;
    gFeedSideT0[i] = nowMs;
    gFeedDiag[i].tMotion = nowMs;
  }
}

/* Un paso del lazo láser. true = sigue; false = terminó (gLastFeedStage listo). */
static bool feedStageTick() {
  if (!gFeedStageBusy || !gFeedTickable) return false;
  if (gInFeedTick) return true;
  gInFeedTick = true;

  uint32_t nowMs = millis();
  if (gFeedLastTickMs) {
    uint32_t gap = nowMs - gFeedLastTickMs;
    if (gap > gFeedDiag[MOTION_SIDE_R].tickGapMax)
      gFeedDiag[MOTION_SIDE_R].tickGapMax = gap;
    if (gap > gFeedDiag[MOTION_SIDE_L].tickGapMax)
      gFeedDiag[MOTION_SIDE_L].tickGapMax = gap;
  }
  gFeedLastTickMs = nowMs;
  motionPollEncoders();
  feedVelSdoService();

  if (gFeedFail != FEED_STAGE_OK) {
    feedStageFinish();
    gInFeedTick = false;
    return false;
  }

  if (gLmAbortRequested || gFeedAbortRequested) {
    // Si el abort fue por material OFF, reportar material_* (no "stopped"/E045).
    FeedStageError matErr = feedStageWarnToError(
        gFeedSideWarn[MOTION_SIDE_R], gFeedSideWarn[MOTION_SIDE_L], gFeedReq.useR,
        gFeedReq.useL);
    if (matErr == FEED_STAGE_OK && !gFeedReq.ignoreMaterial) {
      if (gFeedReq.useR && !materialIsOn(MOTION_SIDE_R) && gMaterialGoneEvent[MOTION_SIDE_R])
        feedStageWarnSide(MOTION_SIDE_R, FEED_WARN_MATERIAL);
      if (gFeedReq.useL && !materialIsOn(MOTION_SIDE_L) && gMaterialGoneEvent[MOTION_SIDE_L])
        feedStageWarnSide(MOTION_SIDE_L, FEED_WARN_MATERIAL);
      matErr = feedStageWarnToError(
          gFeedSideWarn[MOTION_SIDE_R], gFeedSideWarn[MOTION_SIDE_L], gFeedReq.useR,
          gFeedReq.useL);
    }
    gFeedFail = (matErr != FEED_STAGE_OK) ? matErr : FEED_STAGE_ERR_STOP;
  } else if (safetyIsActive()) {
    gFeedFail = FEED_STAGE_ERR_SAFETY;
  } else if (!gFeedReq.ignoreMaterial && gFeedReq.useR &&
             gFeedSideWarn[MOTION_SIDE_R] == FEED_WARN_NONE &&
             !materialIsOn(MOTION_SIDE_R) && gMaterialGoneEvent[MOTION_SIDE_R]) {
    feedStageWarnSide(MOTION_SIDE_R, FEED_WARN_MATERIAL);
  } else if (!gFeedReq.ignoreMaterial && gFeedReq.useL &&
             gFeedSideWarn[MOTION_SIDE_L] == FEED_WARN_NONE &&
             !materialIsOn(MOTION_SIDE_L) && gMaterialGoneEvent[MOTION_SIDE_L]) {
    feedStageWarnSide(MOTION_SIDE_L, FEED_WARN_MATERIAL);
  } else if (gFeedFail == FEED_STAGE_OK) {
    // Arranque L programado (skew desde TX de R); no espera confirm SDO de R.
    if (gFeedStartLPending && gFeedRunL && !gFeedSideStarted[MOTION_SIDE_L] &&
        (int32_t)(nowMs - gFeedStartLAt) >= 0) {
      if (!feedStageStartLNow()) {
        gFeedFail = FEED_STAGE_ERR_FEEDER;
        feederStopAll();
      }
    }

    // El arranque de L puede bloquear en CAN. No restar un TX posterior a nowMs.
    nowMs = millis();
    // T0 V1→V2 independiente por lado (ref raw previa a V1 + confirm SDO).
    feedStageArmMotionT0(nowMs);

    // Solape/async: si V1 ack pero el encoder no arranca, rearmar PV una vez.
    if (gFeedFail == FEED_STAGE_OK) {
      for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
        if (gFeedMotionKickDone[i] || !gFeedSideStarted[i] || gFeedSideStopped[i] ||
            gFeedSideT0[i] || !gFeedV1Confirmed[i])
          continue;
        uint32_t sideTx = gFeedSideTxMs[i] ? gFeedSideTxMs[i] : gFeedT0;
        if (!sideTx || (nowMs - sideTx < FEED_MOTION_KICK_MS)) continue;
        MotionSide side = (MotionSide)i;
        gFeedMotionKickDone[i] = true;
        if (!feedStageKickPv(side, true)) {
          gFeedFail = FEED_STAGE_ERR_FEEDER;
          feederStopAll();
          break;
        }
      }
    }

    // Prioridad: láser/parada → cambio V2 → continuar.
    // clean/expulsar: sin láser; cierra por timeout y marca lados usados.
    if (gFeedFail == FEED_STAGE_OK && gFeedReq.ignoreLaser) {
      uint32_t feedRef = gFeedT0 ? gFeedT0 : gFeedBeginMs;
      if (feedRef && (nowMs - feedRef >= gFeedReq.laserTimeoutMs)) {
        for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
          if ((i == MOTION_SIDE_R && !gFeedReq.useR) ||
              (i == MOTION_SIDE_L && !gFeedReq.useL)) {
            continue;
          }
          gFeedSideValidated[i] = true;
          gFeedSideStopped[i] = true;
        }
        gFeedOut.error = FEED_STAGE_OK;
        feedStageFinish();
        gInFeedTick = false;
        return false;
      }
    } else if (gFeedFail == FEED_STAGE_OK) {
      for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
        if (gFeedSideValidated[i]) continue;
        MotionSide side = (MotionSide)i;

        feedLaserLogSample(side, false);
        bool laserOn = laserIsOn(side);
        // Solape: ON heredado no cuenta. OFF arma el flanco. V1 ya corre.
        if (gFeedReq.waitNewEdge && !gFeedLaserEdgeArmed[i]) {
          if (!laserOn) {
            gFeedLaserEdgeArmed[i] = true;
            if (!gFeedDiag[i].tLaserOff) gFeedDiag[i].tLaserOff = nowMs;
            // Rules: cuenta del tramo desde OFF. Rearma V1 por si el eje
            // no generó movimiento con el ON heredado.
            if (gFeedSideStarted[i] && !gFeedSideStopped[i]) {
              if (!feedStageKickPv(side, true)) {
                gFeedFail = FEED_STAGE_ERR_FEEDER;
                feederStopAll();
                break;
              }
              gFeedMotionKickDone[i] = true;
            }
          }
          // Timeout también mientras se espera OFF (material atascado).
          uint32_t sideTx = gFeedSideTxMs[i] ? gFeedSideTxMs[i] : gFeedT0;
          if (gFeedSideStarted[i] && sideTx &&
              (nowMs - sideTx >= gFeedReq.laserTimeoutMs)) {
            gFeedFail =
                (side == MOTION_SIDE_R) ? FEED_STAGE_ERR_LASER_R : FEED_STAGE_ERR_LASER_L;
            break;
          }
          continue;
        }
        // Debounce: ON continuo >= laser_debounce_ms antes de parar (0 = inmediato).
        if (!gFeedSideStopped[i] && gFeedLaserEdgeArmed[i]) {
          if (laserOn) {
            if (!gFeedLaserOnSince[i]) gFeedLaserOnSince[i] = nowMs;
            if (!gFeedDiag[i].tLaserOn) gFeedDiag[i].tLaserOn = nowMs;
            if (gFeedLaserDebounceMs == 0 ||
                (nowMs - gFeedLaserOnSince[i]) >= gFeedLaserDebounceMs) {
              if (!feedStageStopForLaser(side)) break;
            }
          } else {
            gFeedLaserOnSince[i] = 0;
          }
        }

        if (!gFeedSideStarted[i]) continue;
        // Timeout láser desde TX de ese lado (no desde T0 de movimiento).
        uint32_t sideTx = gFeedSideTxMs[i] ? gFeedSideTxMs[i] : gFeedT0;
        if (!gFeedSideStopped[i] && sideTx && (nowMs - sideTx >= gFeedReq.laserTimeoutMs)) {
          gFeedFail =
              (side == MOTION_SIDE_R) ? FEED_STAGE_ERR_LASER_R : FEED_STAGE_ERR_LASER_L;
          break;
        }
      }
    }

    // V2 por lado: T0 de movimiento (encoder) + switch_ms de ese lado.
    if (gFeedFail == FEED_STAGE_OK && gFeedDualSpeed) {
      for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
        if (gFeedSideStopped[i] || !gFeedSideStarted[i] || gFeedSpeed2Sent[i] ||
            !gFeedSideT0[i])
          continue;
        if (gFeedSpeedSwitchMs[i] == 0 || (nowMs - gFeedSideT0[i] < gFeedSpeedSwitchMs[i]))
          continue;
        MotionSide side = (MotionSide)i;
        if (gFeedVel2Pps[i] == gFeedVel1Pps[i]) {
          gFeedSpeed2Sent[i] = true;
          continue;
        }
        int32_t cmd = feederSignedVelocityPps(side, gFeedVel2Pps[i]);
        uint32_t tTx = 0;
        bool ok = feedVelFire(side, cmd, 2, &tTx);
        gFeedSpeed2Sent[i] = ok;
        if (ok) gFeedDiag[i].tV2Tx = tTx;
        if (!ok) {
          gFeedFail = FEED_STAGE_ERR_FEEDER;
          feederStopAll();
          break;
        }
      }
    }
  }

  if (gFeedFail != FEED_STAGE_OK) {
    feedStageFinish();
    gInFeedTick = false;
    return false;
  }

  if (gFeedSideValidated[MOTION_SIDE_R] && gFeedSideValidated[MOTION_SIDE_L]) {
    bool anyHealthy = feedStageHealthyDone(MOTION_SIDE_R) || feedStageHealthyDone(MOTION_SIDE_L);
    if (!anyHealthy) {
      gFeedFail = feedStageWarnToError(
          gFeedSideWarn[MOTION_SIDE_R], gFeedSideWarn[MOTION_SIDE_L], gFeedReq.useR,
          gFeedReq.useL);
      if (gFeedFail == FEED_STAGE_OK) gFeedFail = FEED_STAGE_ERR_FEEDER;
    } else {
      gFeedOut.error = FEED_STAGE_OK;
    }
    feedStageFinish();
    gInFeedTick = false;
    return false;
  }

  // Watchdog absoluto: cubre lado stopped sin validar / tick irregular en solape.
  {
    uint32_t feedRef = gFeedT0 ? gFeedT0 : gFeedBeginMs;
    if (feedRef && (nowMs - feedRef >= gFeedReq.laserTimeoutMs)) {
      if (gFeedReq.useR && !gFeedSideValidated[MOTION_SIDE_R])
        gFeedFail = FEED_STAGE_ERR_LASER_R;
      else if (gFeedReq.useL && !gFeedSideValidated[MOTION_SIDE_L])
        gFeedFail = FEED_STAGE_ERR_LASER_L;
      else
        gFeedFail = FEED_STAGE_ERR_FEEDER;
      feedStageFinish();
      gInFeedTick = false;
      return false;
    }
  }

  gInFeedTick = false;
  return true;
}

static FeedStageResult FeedStage(FeedStageRequest req) {
  gFeedAsync = false;
  if (!feedStageBegin(req)) return gFeedOut;
  while (feedStageTick()) {
    pollSerial();
    delay(1);
  }
  return gLastFeedStage;
}

/* Avanza feed async del solape sin bloquear release_part / LM. */
static void feedStageServiceAsync() {
  if (!gFeedAsync || !gFeedTickable || !gFeedStageBusy) return;
  if (feedStageTick()) return;
  printFeedStageResultJson(gLastFeedStage);
  gFeedAsync = false;
}

static const char* feedWarnName(FeedStageSideWarn w) {
  if (w == FEED_WARN_MATERIAL) return "material";
  return "";
}

static void printFeedStageResultJson(const FeedStageResult& r) {
  FeedStageSideWarn wR = r.side[MOTION_SIDE_R].warn;
  FeedStageSideWarn wL = r.side[MOTION_SIDE_L].warn;
  Serial.print(F("{\"op\":\"feed_stage\",\"ok\":"));
  Serial.print(r.error == FEED_STAGE_OK ? "true" : "false");
  Serial.print(F(",\"error\":\""));
  Serial.print(feedStageErrorName(r.error));
  Serial.print(F("\",\"warn\":\""));
  if (wR != FEED_WARN_NONE && wL != FEED_WARN_NONE) {
    Serial.print("material_rl");
  } else if (wR != FEED_WARN_NONE) {
    Serial.print("material_r");
  } else if (wL != FEED_WARN_NONE) {
    Serial.print("material_l");
  }
  Serial.print(F("\",\"R\":{\"laser\":"));
  Serial.print(r.side[MOTION_SIDE_R].laserOn ? "true" : "false");
  Serial.print(F(",\"warn\":\""));
  Serial.print(feedWarnName(wR));
  Serial.print(F("\",\"enc_delta\":"));
  if (gFeedDiag[MOTION_SIDE_R].encStopOk)
    Serial.print((long)(gFeedDiag[MOTION_SIDE_R].encStop - gFeedDiag[MOTION_SIDE_R].encRef));
  else
    Serial.print(F("null"));
  Serial.print(F(",\"servo_delta\":"));
  if (gFeedDiag[MOTION_SIDE_R].servoRefOk && gFeedDiag[MOTION_SIDE_R].servoStopOk)
    Serial.print((long)(gFeedDiag[MOTION_SIDE_R].servoStop - gFeedDiag[MOTION_SIDE_R].servoRef));
  else
    Serial.print(F("null"));
  Serial.print(F("},\"L\":{\"laser\":"));
  Serial.print(r.side[MOTION_SIDE_L].laserOn ? "true" : "false");
  Serial.print(F(",\"warn\":\""));
  Serial.print(feedWarnName(wL));
  Serial.print(F("\",\"enc_delta\":"));
  if (gFeedDiag[MOTION_SIDE_L].encStopOk)
    Serial.print((long)(gFeedDiag[MOTION_SIDE_L].encStop - gFeedDiag[MOTION_SIDE_L].encRef));
  else
    Serial.print(F("null"));
  Serial.print(F(",\"servo_delta\":"));
  if (gFeedDiag[MOTION_SIDE_L].servoRefOk && gFeedDiag[MOTION_SIDE_L].servoStopOk)
    Serial.print((long)(gFeedDiag[MOTION_SIDE_L].servoStop - gFeedDiag[MOTION_SIDE_L].servoRef));
  else
    Serial.print(F("null"));
  Serial.println(F("}}"));
}

// Solo en fallo: 1 lectura P0.001. Alarma pisa cut_paths si el drive está en fault.
static void printLmAlarmErrorFields() {
  uint16_t alarm = 0;
  if (lmguideReadAlarmCode(&alarm) && alarm != 0) {
    Serial.print(F(",\"error\":\"lmguide_alarm\",\"alarm\":"));
    Serial.print((unsigned)alarm);
    return;
  }
  if (lmguideCutPathFault()) {
    Serial.print(F(",\"error\":\"cut_paths\""));
  }
}

// Ack de movimiento con estado útil (evita status aparte tras lmguide_move).
static void printLmguideMoveResult(bool ok, bool setDataApplied, long moveId,
                                 int32_t requestedPuu) {
  Serial.print(F("{\"op\":\"lmguide_move\",\"ok\":"));
  Serial.print(ok ? "true" : "false");
  Serial.print(F(",\"move_id\":"));
  Serial.print(moveId);
  Serial.print(F(",\"puu\":"));
  Serial.print((long)requestedPuu);
  Serial.print(F(",\"actual_puu\":"));
  if (lmguideLastActualValid()) Serial.print((long)lmguideLastActualPuu());
  else Serial.print(F("null"));
  Serial.print(F(",\"lm_homed\":"));
  Serial.print(gRt.lmguideHomed ? "true" : "false");
  Serial.print(F(",\"modbus_writes\":"));
  Serial.print((unsigned)lmguideLastModbusWrites());
  Serial.print(F(",\"profiles_applied\":"));
  Serial.print(lmguideProfilesApplied() ? "true" : "false");
  Serial.print(F(",\"confirm\":"));
  Serial.print(ok ? "true" : "false");
  Serial.print(F(",\"cut_path\":"));
  Serial.print((unsigned)lmguideLastCutPath());
  if (!ok) printLmAlarmErrorFields();
  if (setDataApplied) {
    Serial.print(F(",\"set_data\":true"));
  }
  Serial.println(F("}"));
}

// ── Blower Dual (GPIO Motion) ───────────────────────────────────────────────

static bool gBlowerOn = false;
static uint32_t gBlowerT0 = 0;
static uint32_t gBlowerMs = 0;

static void blowerOff() {
  digitalWrite(PARAM_PIN_BLOWER, LOW);
  gBlowerOn = false;
}

static uint32_t blowerOn(uint32_t ms) {
  if (ms < PARAM_BLOWER_MIN_MS) ms = PARAM_BLOWER_MIN_MS;
  if (ms > PARAM_BLOWER_MAX_MS) ms = PARAM_BLOWER_MAX_MS;
  digitalWrite(PARAM_PIN_BLOWER, HIGH);
  gBlowerOn = true;
  gBlowerT0 = millis();
  gBlowerMs = ms;
  return ms;
}

static void serviceBlower(uint32_t now) {
  if (!gBlowerOn) return;
  if ((uint32_t)(now - gBlowerT0) >= gBlowerMs) blowerOff();
}

static void initBlowerHw() {
  pinMode(PARAM_PIN_BLOWER, OUTPUT);
  digitalWrite(PARAM_PIN_BLOWER, LOW);
  gBlowerOn = false;
}

// Home a PUU 0 con blower: delay → ON → OFF solo al llegar a home (o abort).
// blowerMs > 0 = usar blower (compat; la duración por timer no aplica aquí).
// delay 0 = ON inmediato. Si ya está en home, omite blower.
static void blowerHoldOn() {
  digitalWrite(PARAM_PIN_BLOWER, HIGH);
  gBlowerOn = true;
  gBlowerT0 = millis();
  gBlowerMs = 0xFFFFFFFFu;  // sin apagado por tiempo; solo blowerOff()
}

static bool releasePartHomeWithBlower(uint32_t blowerDelayMs, uint32_t blowerMs) {
  gLmAbortRequested = false;
  gRt.lmguideHomed = false;
  const bool useBlower = (blowerMs > 0);

  int32_t startPuu = 0;
  lmguideInvalidateCutConfirm();
  if (modbusReadReg32(ASDA_REG_P5_016, &startPuu) &&
      lmPositionWithinTol(startPuu, 0, PARAM_LM_MOVE_TOLERANCE_MM)) {
    uint16_t dwoHome = 0;
    if (modbusReadReg16(ASDA_REG_P0_046, &dwoHome) &&
        (dwoHome & ASDA_DO_BIT_ZSPD)) {
      gRt.lmguideHomed = true;
      gRt.lmguideServoOn = true;
      return true;
    }
  }

  gLmModbusWrites = 0;
  if (!lmguideIssueMove(0, LM_PROFILE_TRAVEL)) return false;

  uint32_t t0 = millis();
  bool blowerStarted = false;

  // delay 0: GPIO ON al arrancar el regreso, sin esperar pollSerial/Modbus.
  if (useBlower && blowerDelayMs == 0) {
    blowerHoldOn();
    blowerStarted = true;
  }

  while ((uint32_t)(millis() - t0) < PARAM_LM_MOVE_DONE_TIMEOUT_MS) {
    uint32_t elapsed = (uint32_t)(millis() - t0);

    // delay > 0: ON en cuanto vence; permanece hasta home.
    if (!blowerStarted && useBlower && elapsed >= blowerDelayMs) {
      blowerHoldOn();
      blowerStarted = true;
    }

    pollSerial();
    canRxService();
    sensorEventsService();

    if (gLmAbortRequested || safetyIsActive()) {
      blowerOff();
      (void)lmguideStop();
      return false;
    }

    uint16_t dwo = 0;
    if (!modbusReadReg16(ASDA_REG_P0_046, &dwo)) {
      delay(5);
      continue;
    }

    // En movimiento solo se lee el estado. La posición se lee con el eje detenido.
    // Al cumplir tolerancia y paro, se acepta sin otra lectura.
    if ((dwo & ASDA_DO_BIT_ZSPD) != 0) {
      int32_t pos = 0;
      if (modbusReadReg32(ASDA_REG_P5_016, &pos) &&
          lmPositionWithinTol(pos, 0, PARAM_LM_MOVE_TOLERANCE_MM)) {
        gRt.lmguideHomed = true;
        gRt.lmguideServoOn = true;
        // Llegó a home antes de vencer el delay → omitir blower (rules §4.8).
        if (blowerStarted) blowerOff();
        return true;
      }
    }
    delay(5);
  }
  blowerOff();
  return false;
}

/* Hold manual: PV adelante a RPM fijo hasta feeder_run off / feeder_stop. */
static int32_t feederHoldVelocityFromRpm(MotionSide side, float rpm) {
  if (rpm < 1.0f) rpm = 1.0f;
  if (rpm > (float)PARAM_FEED_MAX_RPM) rpm = (float)PARAM_FEED_MAX_RPM;
  uint32_t pps =
      (uint32_t)((rpm * (float)PARAM_FEED_SHAFT_INC_PER_REV / 60.0f) + 0.5f);
  if (pps > PARAM_FEED_MAX_PPS) pps = PARAM_FEED_MAX_PPS;
  if (pps < 1u) pps = 1u;
  return feederSignedVelocityPps(side, pps);
}

static bool feederRunStart(MotionSide side, float rpm) {
  if (!gRt.feederReady[side]) return false;
  gFeedAbortRequested = false;
  if (!feederPreparePv(side)) return false;
  motionYieldMs(SERVO_CAN_CIA402_SHORT_MS);
  if (gLmAbortRequested || gFeedAbortRequested || safetyIsActive()) {
    feederStop(side);
    return false;
  }
  if (!feederStartPv(side, feederHoldVelocityFromRpm(side, rpm))) {
    feederStop(side);
    return false;
  }
  return true;
}

static bool feederRunStop(MotionSide side) {
  return feederStop(side);
}

static void printFeederRunResult(bool ok, MotionSide side, bool on, float rpm) {
  Serial.print(F("{\"op\":\"feeder_run\",\"ok\":"));
  Serial.print(ok ? "true" : "false");
  Serial.print(F(",\"side\":\""));
  Serial.print(side == MOTION_SIDE_L ? F("L") : F("R"));
  Serial.print(F("\",\"on\":"));
  Serial.print(on ? "true" : "false");
  Serial.print(F(",\"rpm\":"));
  Serial.print(rpm, 1);
  Serial.println(F("}"));
}

static void printReleasePartResult(bool ok) {
  Serial.print(F("{\"op\":\"release_part\",\"ok\":"));
  Serial.print(ok ? "true" : "false");
  Serial.print(F(",\"lm_homed\":"));
  Serial.print(gRt.lmguideHomed ? "true" : "false");
  Serial.print(F(",\"blower\":"));
  Serial.print(gBlowerOn ? "true" : "false");
  if (!ok) {
    uint16_t alarm = 0;
    if (lmguideReadAlarmCode(&alarm) && alarm != 0) {
      Serial.print(F(",\"error\":\"lmguide_alarm\",\"alarm\":"));
      Serial.print((unsigned)alarm);
    }
  }
  Serial.println(F("}"));
}

static void applyLmRampFromJson(const char* json) {
  gTune.lmguide.prSpeedRpm =
      lmClampSpeedRpm(jsonReadFloat(json, "lm_pr_speed_rpm", gTune.lmguide.prSpeedRpm));
  gTune.lmguide.accelMs =
      lmClampRampMs(jsonReadLong(json, "lm_accel_ms", (long)gTune.lmguide.accelMs));
  gTune.lmguide.decelMs =
      lmClampRampMs(jsonReadLong(json, "lm_decel_ms", (long)gTune.lmguide.decelMs));
  gTune.lmguide.travelPrSpeedRpm = lmClampSpeedRpm(
      jsonReadFloat(json, "lm_travel_pr_speed_rpm", gTune.lmguide.travelPrSpeedRpm));
  gTune.lmguide.travelAccelMs = lmClampRampMs(
      jsonReadLong(json, "lm_travel_accel_ms", (long)gTune.lmguide.travelAccelMs));
  gTune.lmguide.travelDecelMs = lmClampRampMs(
      jsonReadLong(json, "lm_travel_decel_ms", (long)gTune.lmguide.travelDecelMs));
  // Compat App antigua: lm_pr_* sin lm_travel_* → copiar a travel.
  if (!strstr(json, "lm_travel_pr_speed_rpm") && strstr(json, "lm_pr_speed_rpm")) {
    gTune.lmguide.travelPrSpeedRpm = gTune.lmguide.prSpeedRpm;
    gTune.lmguide.travelAccelMs = gTune.lmguide.accelMs;
    gTune.lmguide.travelDecelMs = gTune.lmguide.decelMs;
  }
}

static void releasePartRun(const char* line) {
  // Viaje (PR2). Con perfiles aplicados no reescribe rampas; el feed del solape
  // ya no pisa P5.020/060 porque cut/travel son paths distintos.
  gReleasePartBusy = true;
  if (!lmguideProfilesApplied()) applyLmRampFromJson(line);

  uint32_t blowerDelayMs =
      (uint32_t)jsonReadLong(line, "blower_delay_ms", (long)PARAM_MS_BLOWER_DELAY);
  uint32_t blowerMs =
      (uint32_t)jsonReadLong(line, "blower_ms", (long)PARAM_BLOWER_DEFAULT_MS);
  uint32_t homeSettleMs =
      (uint32_t)jsonReadLong(line, "home_settle_ms", (long)PARAM_MS_AT_HOME_END);

  long clearPuu = jsonReadLong(line, "clear_puu", LONG_MIN);
  bool doClear = (clearPuu != LONG_MIN);

  if (doClear) {
    if (!lmguideMove((int32_t)clearPuu, LM_PROFILE_TRAVEL)) {
      gReleasePartBusy = false;
      printReleasePartResult(false);
      return;
    }
  }

  if (!releasePartHomeWithBlower(blowerDelayMs, blowerMs)) {
    gReleasePartBusy = false;
    printReleasePartResult(false);
    return;
  }

  if (homeSettleMs > 0) {
    uint32_t tSettle = millis();
    while ((uint32_t)(millis() - tSettle) < homeSettleMs) {
      pollSerial();
      canRxService();
      sensorEventsService();
      serviceBlower(millis());
      delay(1);
    }
  }
  blowerOff();
  gReleasePartBusy = false;
  printReleasePartResult(true);
}

// ── LM Guide (ciclo: model/named; HW en ServoLMGuide.h) ───────────────────

static bool lmguideMoveModel(LmMoveProfile profile) {
  if (!gRt.lmguideHomed) return false;
  if (gData.targetLengthMm <= 0.0f) return false;
  float mm = gData.targetLengthMm + gData.measureCompMm;
  int32_t puu = (int32_t)lroundf(-mm * ASDA_FACTORY_STEPS_PER_MM);
  return lmguideMove(puu, profile);
}

static bool lmguideMoveNamed(const char* name, LmMoveProfile profile) {
  if (!name) return false;
  if (strncmp(name, "model", 5) == 0) return lmguideMoveModel(profile);
  if (strncmp(name, "home", 4) == 0) {
    return lmguideMove(0, LM_PROFILE_TRAVEL);
  }
  if (!gRt.lmguideHomed) return false;
  return lmguideMove(gTune.lmguide.posPuu, profile);
}
static void motionHwInitRun() {
  if (safetyIsActive()) {
    Serial.println(F("{\"op\":\"motion_hw_init\",\"ok\":false,\"error\":\"safety\"}"));
    return;
  }
  Serial.println(F("{\"op\":\"hw_init_stage\",\"stage\":\"feeder_init\"}"));
  bool okFeed = feederInitBus();
  if (!okFeed) {
    Serial.println(F("{\"op\":\"motion_hw_init\",\"ok\":false,\"error\":\"feeder_init\"}"));
    return;
  }
  Serial.println(F("{\"op\":\"hw_init_stage\",\"stage\":\"lmguide_init\"}"));
  if (!lmguideServoOn()) {
    Serial.println(F("{\"op\":\"motion_hw_init\",\"ok\":false,\"error\":\"lmguide_init\"}"));
    return;
  }
  Serial.println(F("{\"op\":\"hw_init_stage\",\"stage\":\"lmguide_home\"}"));
  bool okHome = lmguideHome();
  if (!okHome) {
    Serial.println(F("{\"op\":\"motion_hw_init\",\"ok\":false,\"error\":\"lmguide_home\"}"));
    return;
  }
  Serial.print(F("{\"op\":\"motion_hw_init\",\"ok\":true,\"feeder_init\":true,\"lmguide_home\":true"));
  Serial.print(F(",\"feeder_r_ready\":"));
  Serial.print(gRt.feederReady[MOTION_SIDE_R] ? "true" : "false");
  Serial.print(F(",\"feeder_l_ready\":"));
  Serial.print(gRt.feederReady[MOTION_SIDE_L] ? "true" : "false");
  Serial.print(F(",\"lm_homed\":"));
  Serial.print(gRt.lmguideHomed ? "true" : "false");
  Serial.println(F("}"));
}

// ── Serial / telemetría ─────────────────────────────────────────────────────

static void printStatusJson() {
  Serial.print(F("{\"op\":\"status\""));
  Serial.print(F(",\"data\":{\"target_mm\":"));
  Serial.print(gData.targetLengthMm, 2);
  Serial.print(F(",\"tol_mm\":"));
  Serial.print(gData.toleranceMm, 2);
  Serial.print(F(",\"comp_mm\":"));
  Serial.print(gData.measureCompMm, 2);
  Serial.print(F(",\"modelo\":\""));
  Serial.print(gData.modeloId);
  Serial.print(F("\"}"));

  // Clave legada enc_*: sensores por lado (sin telemetría de encoder OM).
  const char* sideTag[] = {"R", "L"};
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    MotionSide side = (MotionSide)i;
    Serial.print(F(",\"enc_"));
    Serial.print(sideTag[i]);
    Serial.print(F("\":{\"laser\":"));
    Serial.print(laserIsOn(side) ? "true" : "false");
    Serial.print(F(",\"material\":"));
    Serial.print(materialIsOn(side) ? "true" : "false");
    Serial.print(F(",\"material_event\":"));
    Serial.print(gMaterialGoneEvent[side] ? "true" : "false");
    Serial.print(F("}"));
  }

  Serial.print(F(",\"feeder_r_ready\":"));
  Serial.print(gRt.feederReady[MOTION_SIDE_R] ? "true" : "false");
  Serial.print(F(",\"feeder_l_ready\":"));
  Serial.print(gRt.feederReady[MOTION_SIDE_L] ? "true" : "false");
  Serial.print(F(",\"feeder_r_servo_on\":"));
  Serial.print(gRt.feederServoOn[MOTION_SIDE_R] ? "true" : "false");
  Serial.print(F(",\"feeder_l_servo_on\":"));
  Serial.print(gRt.feederServoOn[MOTION_SIDE_L] ? "true" : "false");
  Serial.print(F(",\"lm_servo_on\":"));
  Serial.print(gRt.lmguideServoOn ? "true" : "false");
  Serial.print(F(",\"lm_homed\":"));
  Serial.print(gRt.lmguideHomed ? "true" : "false");
  Serial.print(F(",\"blower\":"));
  Serial.print(gBlowerOn ? "true" : "false");
  Serial.print(F(",\"safety\":"));
  Serial.print(safetyIsActive() ? "true" : "false");
  Serial.println(F(",\"mcu\":\"motion\"}"));
}

static void applyTuneFromJson(const char* json) {
  uint32_t prevVelR = gTune.feeder[MOTION_SIDE_R].profileVelocityPps;
  uint32_t prevVelL = gTune.feeder[MOTION_SIDE_L].profileVelocityPps;

  gTune.feeder[MOTION_SIDE_R].profileVelocityPps =
      (uint32_t)jsonReadLong(json, "feed_r_vel_pps", (long)gTune.feeder[MOTION_SIDE_R].profileVelocityPps);
  gTune.feeder[MOTION_SIDE_R].secondaryVelocityPps =
      (uint32_t)jsonReadLong(json, "feed_r_vel2_pps",
                             (long)gTune.feeder[MOTION_SIDE_R].secondaryVelocityPps);
  gTune.feeder[MOTION_SIDE_R].targetPositionCounts =
      (int32_t)jsonReadLong(json, "feed_r_target_counts", gTune.feeder[MOTION_SIDE_R].targetPositionCounts);

  gTune.feeder[MOTION_SIDE_L].profileVelocityPps =
      (uint32_t)jsonReadLong(json, "feed_l_vel_pps", (long)gTune.feeder[MOTION_SIDE_L].profileVelocityPps);
  gTune.feeder[MOTION_SIDE_L].secondaryVelocityPps =
      (uint32_t)jsonReadLong(json, "feed_l_vel2_pps",
                             (long)gTune.feeder[MOTION_SIDE_L].secondaryVelocityPps);
  gTune.feeder[MOTION_SIDE_L].targetPositionCounts =
      (int32_t)jsonReadLong(json, "feed_l_target_counts", gTune.feeder[MOTION_SIDE_L].targetPositionCounts);

  if (gTune.feeder[MOTION_SIDE_R].secondaryVelocityPps > gTune.feeder[MOTION_SIDE_R].profileVelocityPps)
    gTune.feeder[MOTION_SIDE_R].secondaryVelocityPps = gTune.feeder[MOTION_SIDE_R].profileVelocityPps;
  if (gTune.feeder[MOTION_SIDE_L].secondaryVelocityPps > gTune.feeder[MOTION_SIDE_L].profileVelocityPps)
    gTune.feeder[MOTION_SIDE_L].secondaryVelocityPps = gTune.feeder[MOTION_SIDE_L].profileVelocityPps;

  if (gTune.feeder[MOTION_SIDE_R].profileVelocityPps != prevVelR)
    feederInvalidatePvConfig(MOTION_SIDE_R);
  if (gTune.feeder[MOTION_SIDE_L].profileVelocityPps != prevVelL)
    feederInvalidatePvConfig(MOTION_SIDE_L);

  bool touchLm = strstr(json, "lm_pr_speed_rpm") || strstr(json, "lm_accel_ms") ||
                 strstr(json, "lm_decel_ms") || strstr(json, "lm_travel_pr_speed_rpm") ||
                 strstr(json, "lm_travel_accel_ms") || strstr(json, "lm_travel_decel_ms");
  if (touchLm) {
    applyLmRampFromJson(json);
    lmguideInvalidateProfiles();
  }
  gTune.lmguide.posPuu = (int32_t)jsonReadLong(json, "lm_pos_puu", gTune.lmguide.posPuu);
  gTune.dualSpeedEnable = jsonReadBool(json, "feed_dual_speed_enable", gTune.dualSpeedEnable);
  // Preferente por lado; feed_speed_switch_ms legado aplica a ambos si no vienen R/L.
  long swLegacy = jsonReadLong(json, "feed_speed_switch_ms", -1);
  long swR = jsonReadLong(json, "feed_r_speed_switch_ms", -1);
  long swL = jsonReadLong(json, "feed_l_speed_switch_ms", -1);
  if (swR < 0) swR = (swLegacy >= 0) ? swLegacy : (long)gTune.feeder[MOTION_SIDE_R].speedSwitchMs;
  if (swL < 0) swL = (swLegacy >= 0) ? swLegacy : (long)gTune.feeder[MOTION_SIDE_L].speedSwitchMs;
  if (swR < 0) swR = 0;
  if (swL < 0) swL = 0;
  if ((uint32_t)swR > PARAM_FEED_SPEED_SWITCH_MS_MAX) swR = (long)PARAM_FEED_SPEED_SWITCH_MS_MAX;
  if ((uint32_t)swL > PARAM_FEED_SPEED_SWITCH_MS_MAX) swL = (long)PARAM_FEED_SPEED_SWITCH_MS_MAX;
  gTune.feeder[MOTION_SIDE_R].speedSwitchMs = (uint32_t)swR;
  gTune.feeder[MOTION_SIDE_L].speedSwitchMs = (uint32_t)swL;
  long debMs = jsonReadLong(json, "feed_laser_debounce_ms", (long)gTune.laserDebounceMs);
  if (debMs < 0) debMs = 0;
  if ((uint32_t)debMs > PARAM_FEED_LASER_DEBOUNCE_MS_MAX)
    debMs = (long)PARAM_FEED_LASER_DEBOUNCE_MS_MAX;
  gTune.laserDebounceMs = (uint32_t)debMs;
}

static void applyDataFromJson(const char* json) {
  gData.targetLengthMm = jsonReadFloat(json, "target_length_mm", gData.targetLengthMm);
  // Legado: tolerancia solo referencia visual HMI (±3 mm); no valida encoder.
  gData.toleranceMm = jsonReadFloat(json, "tolerance_mm", gData.toleranceMm);
  gData.measureCompMm = jsonReadFloat(json, "measure_comp_mm", gData.measureCompMm);

  const char* p = nullptr;
  if (jsonFindKey(json, "modelo_id", &p)) {
    if (*p == '"') {
      p++;
      size_t i = 0;
      while (*p && *p != '"' && i + 1 < sizeof(gData.modeloId)) {
        gData.modeloId[i++] = *p++;
      }
      gData.modeloId[i] = '\0';
    }
  }
  dataSaveNvs();
}

static void handleSerialLine(char* line) {
  while (*line == ' ' || *line == '\t') line++;
  if (*line == '\0') return;

  if (strstr(line, "\"op\":\"ping\"") || strstr(line, "\"op\": \"ping\"")) {
    Serial.println(F("{\"op\":\"pong\"}"));
    return;
  }
  if (strstr(line, "\"op\":\"status\"")) {
    printStatusJson();
    return;
  }
  if (strstr(line, "\"op\":\"sensor_events_clear\"")) {
    bool clearR = true;
    bool clearL = true;
    if (strstr(line, "\"side\":\"R\"")) clearL = false;
    else if (strstr(line, "\"side\":\"L\"")) clearR = false;
    sensorEventsClear(clearR, clearL);
    Serial.print(F("{\"op\":\"sensor_events_clear\",\"ok\":true"));
    Serial.print(F(",\"R\":{\"material_event\":"));
    Serial.print(gMaterialGoneEvent[MOTION_SIDE_R] ? "true" : "false");
    Serial.print(F("},\"L\":{\"material_event\":"));
    Serial.print(gMaterialGoneEvent[MOTION_SIDE_L] ? "true" : "false");
    Serial.println(F("}}"));
    return;
  }
  if (strstr(line, "\"op\":\"set_tune\"")) {
    applyTuneFromJson(line);
    bool lmOk = lmguideApplyProfiles();
    bool feedOk = true;
    if (gRt.feederReady[MOTION_SIDE_R]) {
      if (!feederApplyPvConfig(MOTION_SIDE_R)) feedOk = false;
    } else {
      feederInvalidatePvConfig(MOTION_SIDE_R);
    }
    if (gRt.feederReady[MOTION_SIDE_L]) {
      if (!feederApplyPvConfig(MOTION_SIDE_L)) feedOk = false;
    } else {
      feederInvalidatePvConfig(MOTION_SIDE_L);
    }
    bool applied = lmOk && feedOk;
    Serial.print(F("{\"op\":\"set_tune\",\"ok\":"));
    Serial.print(applied ? "true" : "false");
    Serial.print(F(",\"applied\":"));
    Serial.print(applied ? "true" : "false");
    Serial.print(F(",\"lm_profiles\":"));
    Serial.print(lmOk ? "true" : "false");
    Serial.print(F(",\"feeder_pv\":"));
    Serial.print(feedOk ? "true" : "false");
    Serial.print(F(",\"feeder_pdo_r\":"));
    Serial.print(feederPvUsesPdo(MOTION_SIDE_R) ? "true" : "false");
    Serial.print(F(",\"feeder_pdo_l\":"));
    Serial.print(feederPvUsesPdo(MOTION_SIDE_L) ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"set_data\"")) {
    applyDataFromJson(line);
    Serial.println(F("{\"op\":\"set_data\",\"ok\":true}"));
    return;
  }
  if (strstr(line, "\"op\":\"motion_hw_init\"")) {
    motionHwInitRun();
    return;
  }
  if (strstr(line, "\"op\":\"feeder_init\"")) {
    if (strstr(line, "\"side\":\"both\"") || !strstr(line, "\"side\"")) {
      feederInitBus();
    } else if (strstr(line, "\"side\":\"L\"")) {
      bool ok = feederBringUp(MOTION_SIDE_L, feederProbe(MOTION_SIDE_L));
      Serial.print(F("{\"op\":\"feeder_init\",\"ok\":"));
      Serial.print(ok ? "true" : "false");
      Serial.print(F(",\"ok_l\":"));
      Serial.print(ok ? "true" : "false");
      Serial.println(F("}"));
    } else {
      bool ok = feederBringUp(MOTION_SIDE_R, feederProbe(MOTION_SIDE_R));
      Serial.print(F("{\"op\":\"feeder_init\",\"ok\":"));
      Serial.print(ok ? "true" : "false");
      Serial.print(F(",\"ok_r\":"));
      Serial.print(ok ? "true" : "false");
      Serial.println(F("}"));
    }
    return;
  }
  if (strstr(line, "\"op\":\"feeder_jog\"")) {
    if (safetyIsActive()) {
      Serial.println(F("{\"op\":\"feeder_jog\",\"ok\":false,\"error\":\"safety\"}"));
      return;
    }
    MotionSide side = MOTION_SIDE_R;
    if (strstr(line, "\"side\":\"L\"")) side = MOTION_SIDE_L;
    long dir = jsonReadLong(line, "dir", 1);
    bool ok = feederJogStep(side, dir >= 0 ? 1 : -1);
    Serial.print(F("{\"op\":\"feeder_jog\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"feeder_run\"")) {
    if (safetyIsActive()) {
      Serial.println(F("{\"op\":\"feeder_run\",\"ok\":false,\"error\":\"safety\"}"));
      return;
    }
    MotionSide side = MOTION_SIDE_R;
    if (strstr(line, "\"side\":\"L\"")) side = MOTION_SIDE_L;
    bool on = jsonReadBool(line, "on", true);
    float rpm = jsonReadFloat(line, "rpm", PARAM_FEED_HOLD_RPM_DEFAULT);
    if (rpm < 1.0f) rpm = 1.0f;
    if (rpm > (float)PARAM_FEED_MAX_RPM) rpm = (float)PARAM_FEED_MAX_RPM;
    bool ok = on ? feederRunStart(side, rpm) : feederRunStop(side);
    printFeederRunResult(ok, side, on, rpm);
    return;
  }
  if (strstr(line, "\"op\":\"feeder_stop\"")) {
    gFeedAbortRequested = true;
    gLmAbortRequested = true;
    blowerOff();
    bool ok = feederStopAll();
    Serial.print(F("{\"op\":\"feeder_stop\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"feeder_servo_on\"")) {
    bool ok = false;
    if (strstr(line, "\"side\":\"L\"")) ok = feederServoOn(MOTION_SIDE_L);
    else if (strstr(line, "\"side\":\"R\"")) ok = feederServoOn(MOTION_SIDE_R);
    else ok = feederServoOnAll();
    Serial.print(F("{\"op\":\"feeder_servo_on\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.print(F(",\"feeder_r_servo_on\":"));
    Serial.print(gRt.feederServoOn[MOTION_SIDE_R] ? "true" : "false");
    Serial.print(F(",\"feeder_l_servo_on\":"));
    Serial.print(gRt.feederServoOn[MOTION_SIDE_L] ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"feeder_servo_off\"")) {
    bool ok = false;
    if (strstr(line, "\"side\":\"L\"")) ok = feederServoOff(MOTION_SIDE_L);
    else if (strstr(line, "\"side\":\"R\"")) ok = feederServoOff(MOTION_SIDE_R);
    else ok = feederServoOffAll();
    Serial.print(F("{\"op\":\"feeder_servo_off\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.print(F(",\"feeder_r_servo_on\":"));
    Serial.print(gRt.feederServoOn[MOTION_SIDE_R] ? "true" : "false");
    Serial.print(F(",\"feeder_l_servo_on\":"));
    Serial.print(gRt.feederServoOn[MOTION_SIDE_L] ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"feed_stage\"")) {
    if (strstr(line, "feed_r_vel_pps") || strstr(line, "feed_l_vel_pps") ||
        strstr(line, "feed_r_vel2_pps") || strstr(line, "feed_l_vel2_pps") ||
        strstr(line, "feed_dual_speed_enable") ||
        strstr(line, "feed_laser_debounce_ms") ||
        strstr(line, "feed_speed_switch_ms") || strstr(line, "feed_r_speed_switch_ms") ||
        strstr(line, "feed_l_speed_switch_ms") ||
        strstr(line, "feed_r_target_counts") || strstr(line, "feed_l_target_counts") ||
        strstr(line, "lm_pos_puu")) {
      applyTuneFromJson(line);
    }
    FeedStageRequest req = feedStageDefaultRequest();
    if (strstr(line, "\"side\":\"L\"")) req.useR = false;
    else if (strstr(line, "\"side\":\"R\"")) req.useL = false;
    if (strstr(line, "\"mode\":\"clean\"")) {
      req.ignoreLaser = true;
      req.ignoreMaterial = true;   // purga: material puede seguir ausente
      req.laserTimeoutMs = 3000u;
    } else if (strstr(line, "\"mode\":\"laser\"")) {
      req.ignoreMaterial = true;
      req.laserTimeoutMs = 10000u;
    }
    if (strstr(line, "\"ignore_material\":true") || strstr(line, "\"ignore_material\": true")) {
      req.ignoreMaterial = true;
    }
    // Solape tras cortadores: solo "edge" pide OFF→ON. async no implica edge
    // (hold/clean async no debe heredar waitNewEdge ni pasar el láser).
    if (strstr(line, "\"edge\":true") || strstr(line, "\"edge\": true")) {
      req.waitNewEdge = true;
    }
    long timeoutMs = jsonReadLong(line, "timeout_ms", (long)req.laserTimeoutMs);
    if (timeoutMs >= 500 && timeoutMs <= 60000) req.laserTimeoutMs = (uint32_t)timeoutMs;

    // Solape: arrancar y volver. El reply sale al cerrar el flanco.
    // REVERTIR arranque en descarga: dejar solo gReleasePartBusy (el feed
    // async existía únicamente dentro de release_part, sin "async":true).
    if (gReleasePartBusy || strstr(line, "\"async\":true") || strstr(line, "\"async\": true")) {
      gFeedAsync = true;
      if (!feedStageBegin(req)) {
        printFeedStageResultJson(
            gFeedOut.error != FEED_STAGE_OK ? gFeedOut : gLastFeedStage);
        gFeedAsync = false;
      }
      return;
    }

    FeedStageResult r = FeedStage(req);
    printFeedStageResultJson(r);
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_servo_on\"")) {
    bool ok = lmguideServoOn();
    Serial.print(F("{\"op\":\"lmguide_servo_on\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_servo_off\"")) {
    bool ok = lmguideServoOff();
    Serial.print(F("{\"op\":\"lmguide_servo_off\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_alarm_reset\"")) {
    bool ok = lmguideAlarmReset();
    Serial.print(F("{\"op\":\"lmguide_alarm_reset\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    if (lmguideLastAlarmValid()) {
      Serial.print(F(",\"alarm\":"));
      Serial.print((unsigned)lmguideLastAlarm());
    }
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_home\"")) {
    if (safetyIsActive()) {
      Serial.println(F("{\"op\":\"lmguide_home\",\"ok\":false,\"error\":\"safety\"}"));
      return;
    }
    bool ok = lmguideHome();
    Serial.print(F("{\"op\":\"lmguide_home\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    if (!ok) {
      uint16_t alarm = 0;
      if (lmguideReadAlarmCode(&alarm) && alarm != 0) {
        Serial.print(F(",\"error\":\"lmguide_alarm\",\"alarm\":"));
        Serial.print((unsigned)alarm);
      }
    }
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_cut_release\"")) {
    lmguideReleaseCutPaths();
    Serial.println(F("{\"op\":\"lmguide_cut_release\",\"ok\":true}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_cut_cfg\"")) {
    if (safetyIsActive()) {
      Serial.println(F("{\"op\":\"lmguide_cut_cfg\",\"ok\":false,\"error\":\"safety\"}"));
      return;
    }
    int32_t rPuu = (int32_t)jsonReadLong(line, "r_puu", 0);
    int32_t lPuu = (int32_t)jsonReadLong(line, "l_puu", 0);
    bool allowSkip = jsonReadBool(line, "verify", true);
    bool ok = lmguideConfigureCutPaths(rPuu, lPuu, allowSkip);
    Serial.print(F("{\"op\":\"lmguide_cut_cfg\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.print(F(",\"r_puu\":"));
    Serial.print((long)rPuu);
    Serial.print(F(",\"l_puu\":"));
    Serial.print((long)lPuu);
    Serial.print(F(",\"r_read\":"));
    Serial.print((long)lmguideCutReadR());
    Serial.print(F(",\"l_read\":"));
    Serial.print((long)lmguideCutReadL());
    Serial.print(F(",\"wrote\":"));
    Serial.print(lmguideCutPathsWrote() ? "true" : "false");
    Serial.print(F(",\"modbus_writes\":"));
    Serial.print((unsigned)lmguideLastModbusWrites());
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_move\"")) {
    if (safetyIsActive()) {
      long moveIdSafe = jsonReadLong(line, "move_id", 0);
      Serial.print(F("{\"op\":\"lmguide_move\",\"ok\":false,\"error\":\"safety\",\"move_id\":"));
      Serial.print(moveIdSafe);
      Serial.println(F("}"));
      return;
    }
    bool setDataApplied = false;
    long moveId = jsonReadLong(line, "move_id", 0);
    if (strstr(line, "target_length_mm") || strstr(line, "tolerance_mm") ||
        strstr(line, "modelo_id") || strstr(line, "measure_comp_mm")) {
      applyDataFromJson(line);
      setDataApplied = true;
    }
    LmMoveProfile profile = jsonReadLmProfile(line, LM_PROFILE_TRAVEL);
    long cutPath = jsonReadLong(line, "cut_path", 0);
    if (cutPath == 1 || cutPath == 3) lmguideSetCutPathRequest((uint8_t)cutPath);
    else lmguideSetCutPathRequest(0);
    // Compat: rampas embebidas sin perfiles aplicados (App antigua).
    if (!lmguideProfilesApplied() &&
        (strstr(line, "lm_pr_speed_rpm") || strstr(line, "lm_accel_ms") ||
         strstr(line, "lm_travel_pr_speed_rpm"))) {
      applyLmRampFromJson(line);
    }
    const char* target = "home";
    const char* key = strstr(line, "\"target\"");
    if (key) {
      const char* q = strchr(key, ':');
      if (q) {
        q++;
        while (*q == ' ' || *q == '"') q++;
        target = q;
      }
    }
    long customPuu = jsonReadLong(line, "puu", LONG_MIN);
    bool ok = false;
    int32_t requestedPuu = 0;
    if (customPuu != LONG_MIN) {
      requestedPuu = (int32_t)customPuu;
      ok = lmguideMove(requestedPuu, profile);
    } else {
      ok = lmguideMoveNamed(target, profile);
      requestedPuu = lmguideLastTargetPuu();
    }
    printLmguideMoveResult(ok, setDataApplied, moveId, requestedPuu);
    return;
  }
  if (strstr(line, "\"op\":\"release_part\"")) {
    if (safetyIsActive()) {
      Serial.println(F("{\"op\":\"release_part\",\"ok\":false,\"error\":\"safety\"}"));
      return;
    }
    releasePartRun(line);
    return;
  }
  if (strstr(line, "\"op\":\"blower_on\"")) {
    uint32_t ms = blowerOn((uint32_t)jsonReadLong(line, "ms", (long)PARAM_BLOWER_DEFAULT_MS));
    Serial.print(F("{\"op\":\"blower_on\",\"ok\":true,\"ms\":"));
    Serial.print(ms);
    Serial.print(F(",\"blower\":true"));
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"blower_off\"")) {
    blowerOff();
    Serial.println(F("{\"op\":\"blower_off\",\"ok\":true,\"blower\":false}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_jog\"")) {
    if (safetyIsActive()) {
      Serial.println(F("{\"op\":\"lmguide_jog\",\"ok\":false,\"error\":\"safety\"}"));
      return;
    }
    if (!lmguideProfilesApplied() &&
        (strstr(line, "lm_pr_speed_rpm") || strstr(line, "lm_accel_ms"))) {
      applyLmRampFromJson(line);
    }
    bool ok = false;
    if (strstr(line, "\"delta_puu\"")) {
      ok = lmguideJogDelta((int32_t)jsonReadLong(line, "delta_puu", 0));
    } else {
      long dir = jsonReadLong(line, "dir", 1);
      ok = lmguideJog(dir >= 0 ? 1 : -1);
    }
    Serial.print(F("{\"op\":\"lmguide_jog\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.println(F("}"));
    return;
  }
  if (strstr(line, "\"op\":\"lmguide_stop\"")) {
    blowerOff();
    bool ok = lmguideStop();
    Serial.print(F("{\"op\":\"lmguide_stop\",\"ok\":"));
    Serial.print(ok ? "true" : "false");
    Serial.println(F("}"));
    return;
  }

  Serial.println(F("{\"op\":\"error\",\"msg\":\"unknown_command\"}"));
}

static char gSerialLine[512];
static size_t gSerialLineLen = 0;

static void pollSerialDispatchLine(char* line) {
  // REVERTIR: aceptar feed_stage anidado solo con
  // gSerialPollDepth == 2 && gReleasePartBusy (no durante lmguide_move).
  if (gSerialPollDepth > 1 && strstr(line, "\"op\":\"feed_stage\"")) {
    if (!gFeedStageBusy) handleSerialLine(line);
    return;
  }
  if (gSerialPollDepth > 1) {
    if (strstr(line, "\"op\":\"feeder_stop\"") || strstr(line, "\"op\":\"lmguide_stop\"")) {
      gFeedAbortRequested = true;
      gLmAbortRequested = true;
      return;
    }
    // Hold manual: soltar durante prepare no debe dejar el eje en marcha.
    if (strstr(line, "\"op\":\"feeder_run\"") &&
        (strstr(line, "\"on\":false") || strstr(line, "\"on\": false"))) {
      gFeedAbortRequested = true;
      if (!gDeferredSerialPending) {
        strncpy(gDeferredSerialLine, line, sizeof(gDeferredSerialLine) - 1);
        gDeferredSerialLine[sizeof(gDeferredSerialLine) - 1] = '\0';
        gDeferredSerialPending = true;
      }
      return;
    }
    if (gFeedStageBusy && (strstr(line, "\"op\":\"feeder_servo_on\"") ||
                           strstr(line, "\"op\":\"feeder_servo_off\""))) {
      return;
    }
    if (!gDeferredSerialPending) {
      strncpy(gDeferredSerialLine, line, sizeof(gDeferredSerialLine) - 1);
      gDeferredSerialLine[sizeof(gDeferredSerialLine) - 1] = '\0';
      gDeferredSerialPending = true;
    }
    return;
  }
  handleSerialLine(line);
}

static void pollSerial() {
  gSerialPollDepth++;

  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      char line[sizeof(gSerialLine)];
      memcpy(line, gSerialLine, gSerialLineLen);
      line[gSerialLineLen] = '\0';
      gSerialLineLen = 0;
      pollSerialDispatchLine(line);
      continue;
    }
    if (gSerialLineLen + 1 < sizeof(gSerialLine)) {
      gSerialLine[gSerialLineLen++] = c;
    }
  }

  if (gSerialPollDepth == 1) {
    if (gDeferredSerialPending) {
      if (gFeedStageBusy &&
          (strstr(gDeferredSerialLine, "\"op\":\"feeder_servo_on\"") ||
           strstr(gDeferredSerialLine, "\"op\":\"feeder_servo_off\""))) {
        gDeferredSerialPending = false;
      } else {
        gDeferredSerialPending = false;
        handleSerialLine(gDeferredSerialLine);
      }
    }
  }
  // REVERTIR: en profundidad 2, tick del feed solo si gReleasePartBusy.
  if (!gInFeedTick && (gSerialPollDepth == 1 || gSerialPollDepth == 2)) {
    feedStageServiceAsync();
  }

  gSerialPollDepth--;
}
static void motionYieldMs(uint32_t ms) {
  uint32_t t0 = millis();
  while ((uint32_t)(millis() - t0) < ms) {
    pollSerial();
    canRxService();
    sensorEventsService();
    delay(1);
  }
}

// ── Arduino ─────────────────────────────────────────────────────────────────

void setup() {
  Serial.begin(PARAM_SERIAL_BAUD);

  motionTuneSetDefaults(&gTune);
  dataLoadNvs();
  runtimeInit(&gRt);
  feederBind(&gTune, gRt.feederReady, gRt.feederServoOn, motionYieldMs, pollSerial);
  lmguideBind(&gTune, &gRt, &gLmAbortRequested, motionYieldMs, pollSerial, safetyIsActive);

  {
    EncoderPCNT::Config encCfg;
    encCfg.right = {PARAM_PIN_ENC_A_R, PARAM_PIN_ENC_B_R, PARAM_PIN_ENC_Z_R};
    encCfg.left = {PARAM_PIN_ENC_A_L, PARAM_PIN_ENC_B_L, PARAM_PIN_ENC_Z_L};
    encCfg.inputMode = INPUT_PULLUP;
    encCfg.glitchFilterNs = PARAM_ENC_GLITCH_FILTER_NS;
    if (!gEncoders.begin(encCfg)) {
      Serial.printf("{\"op\":\"boot\",\"mcu\":\"motion\",\"enc_ok\":false,\"err\":%d}\n",
                    (int)gEncoders.lastError());
    }
  }
  initLasersHw();
  initBlowerHw();
  modbusBeginHw();
  sensorTaskStart();

  // Feeders y LM Guide no se inicializan en boot: solo con motion_hw_init
  // (Parámetros / Motion → Inicializar) o feeder_init / lmguide_* explícitos.

  Serial.println(F("{\"op\":\"boot\",\"mcu\":\"motion\"}"));
  printStatusJson();
}

void loop() {
  pollSerial();
  // Solape: el feed async debe avanzar aunque no haya tráfico serial nuevo.
  if (gFeedAsync && gFeedStageBusy && gFeedTickable && !gInFeedTick) {
    feedStageServiceAsync();
  }
  canRxService();
  sensorEventsService();

  uint32_t now = millis();
  serviceBlower(now);
  if (now - gLastEncoderPollMs >= PARAM_ENC_POLL_MS) {
    gLastEncoderPollMs = now;
    gEncoders.update();
  }
}
