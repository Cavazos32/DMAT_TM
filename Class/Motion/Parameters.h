#pragma once

/*
 * Parameters.h — fuente única de parámetros MCU Motion
 *
 * [A] Fijos en firmware (rules.md / banco mecánico) — no Motion.json
 * [B] Motion.json + set_tune (RAM en ESP32)
 * [C] Datos de ciclo + set_data / modelo (NVS en ESP32)
 *
 * Claves JSON (data/Motion.json) ↔ tune:
 *   feeder.R/L.profile_velocity_pps, secondary_velocity_pps, target_position_counts
 *   feed_stage.dual_speed_enable
 *   feed_stage.laser_debounce_ms (ON continuo antes de parar; 0 = inmediato)
 *   feeder.R/L.speed_switch_ms (cambio V1→V2 independiente por lado)
 *   lmguide.pr_speed_rpm, accel_ms, decel_ms (corte / PR1)
 *   lmguide.travel_pr_speed_rpm, travel_accel_ms, travel_decel_ms (viaje / PR2)
 *   lmguide.pos_puu
 *   set_tune serial: lm_pr_* (cut) + lm_travel_* (travel)
 *   set_data: target_length_mm, modelo_id, measure_comp_mm
 *   (tolerance_mm legado/opcional: solo referencia visual HMI ±3 mm; no gobierna FeedStage)
 *
 * FeedStage (PV): velocidad primaria por lado; opcional secundaria tras
 * speed_switch_ms de ese lado si dual_speed_enable. Paro en su láser tras
 * laser_debounce_ms de ON continuo (filtra parpadeos).
 *
 * Config vs ejecución: set_tune aplica perfiles a drives una vez
 * (LM PR + feeder PV/608x + mapeo RPDO1→60FF); lmguide_move / feed_stage
 * en régimen solo ejecutan (feeder: 1 PDO por consigna V1/V2/paro).
 */

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// ── [A] Ciclo automático (rules.md §6.7) ────────────────────────────────────

static const uint32_t PARAM_MS_HOLDER_ENC_STABLE   = 100;
static const uint32_t PARAM_MS_LM_AT_CUT          = 100;
static const uint32_t PARAM_MS_LM_AT_DISCHARGE    = 100;
static const uint32_t PARAM_MS_CUTTER_ON          = 50;
static const uint32_t PARAM_MS_AFTER_CUTTER       = 100;
static const uint32_t PARAM_MS_AFTER_GRIP_RELEASE = 100;
static const uint32_t PARAM_MS_BLOWER_DELAY       = 0;  // ON al arrancar home
static const uint32_t PARAM_MS_AT_HOME_END        = 50;

/* Legado NVS/set_data. No es parámetro de ciclo; HMI muestra ±3 mm solo visual. */
static const float PARAM_DATA_TOLERANCE_MM_DEFAULT = 3.0f;

// ── [A] Blower Dual (GPIO en Motion; pin provisional, cableable) ───────────
static const int      PARAM_PIN_BLOWER       = 33;
static const uint32_t PARAM_BLOWER_MIN_MS    = 200;
static const uint32_t PARAM_BLOWER_MAX_MS    = 300000;
static const uint32_t PARAM_BLOWER_DEFAULT_MS = 2000;

// ── [A] Encoder OM (pines; lógica en Encoder.h / EncoderPCNT) + láser + material ─
// Joint: solo GPIO reservados (sin lectura ni lógica).

static const uint32_t PARAM_ENC_POLL_MS = 80;
static const uint32_t PARAM_ENC_GLITCH_FILTER_NS = 5000;

static const int PARAM_PIN_ENC_A_R = 18;
static const int PARAM_PIN_ENC_B_R = 19;
static const int PARAM_PIN_ENC_Z_R = 21;
static const int PARAM_PIN_ENC_A_L = 22;
static const int PARAM_PIN_ENC_B_L = 23;
static const int PARAM_PIN_ENC_Z_L = 25;
static const int   PARAM_PIN_LASER_R        = 32;
static const int   PARAM_PIN_LASER_L        = 14;
static const bool  PARAM_LASER_ACTIVE_HIGH  = false;
static const int   PARAM_PIN_JOINT_R        = 27;
static const int   PARAM_PIN_JOINT_L        = 13;
static const bool  PARAM_MATERIAL_SENSOR_ENABLE = true;
static const int   PARAM_PIN_MATERIAL_R       = 39;
static const int   PARAM_PIN_MATERIAL_L       = 36;
static const bool  PARAM_MATERIAL_ACTIVE_HIGH = false;  // ON = material presente
static const uint32_t PARAM_MATERIAL_DEBOUNCE_ON_MS  = 5;
static const uint32_t PARAM_MATERIAL_DEBOUNCE_OFF_MS = 25;
static const uint32_t PARAM_SENSOR_TASK_PERIOD_MS = 1;
static const uint32_t PARAM_SENSOR_TASK_STACK     = 3072;
static const uint8_t  PARAM_SENSOR_TASK_PRIO      = 3;
static const int   PARAM_PIN_SAFETY         = 26;

// ── [A] FeedStage (solo firmware) ─────────────────────────────────────────

/* Alimentación real ~1.5–2 s a Vel típica; 4 s detecta falta de láser sin falso positivo. */
static const uint32_t PARAM_FEED_STAGE_LASER_TIMEOUT_MS = 4000u;
static const bool     PARAM_FEED_DUAL_SPEED_ENABLE       = true;
static const uint32_t PARAM_FEED_SPEED_SWITCH_MS_DEFAULT = 800u;
static const uint32_t PARAM_FEED_SPEED_SWITCH_MS_MAX     = 15000u;
/* ON continuo antes de paro por láser. 0 = flanco inmediato. UI/Motion.json. */
static const uint32_t PARAM_FEED_LASER_DEBOUNCE_MS_DEFAULT = 5u;
static const uint32_t PARAM_FEED_LASER_DEBOUNCE_MS_MAX     = 50u;
/* Prueba Purga/ciclo: desfase de arranque R→L (no bloqueante). Probar individual no lo usa. */
static const uint32_t PARAM_FEED_DUAL_START_SKEW_MS = 50u;
/* Counts de encoder para dar por iniciado el movimiento (T0 V1→V2 por lado). */
static const int32_t  PARAM_FEED_MOTION_START_COUNTS = 8;

// ── [A] Feeder CAN (CiA402) ────────────────────────────────────────────────

static const int      PARAM_CAN_TX_GPIO           = 4;
static const int      PARAM_CAN_RX_GPIO           = 5;
static const uint32_t PARAM_CAN_BITRATE_KBPS      = 500;
static const uint8_t  PARAM_CAN_NODE_R            = 1;
static const uint8_t  PARAM_CAN_NODE_L            = 2;
static const uint8_t  PARAM_CAN_RX_QUEUE_LEN      = 32;
static const uint8_t  PARAM_CAN_TX_QUEUE_LEN      = 16;
static const uint8_t  PARAM_CAN_INIT_MAX_RETRIES  = 3;
static const uint32_t PARAM_CAN_INIT_RETRY_MS     = 400;
static const uint32_t PARAM_CAN_SERVO_POWERUP_MS  = 1000;
static const uint32_t PARAM_CAN_FAULT_RESET_MS    = 300;
static const uint32_t PARAM_CAN_NMT_PREOP_MS      = 500;
static const uint32_t PARAM_CAN_NMT_OPERATIONAL_MS = 500;
static const uint32_t PARAM_CAN_CIA402_STEP_MS    = 200;
static const uint32_t PARAM_CAN_CIA402_SHORT_MS   = 50;

/* DSY 6091:01=1, 6091:02=10000 → 0x60FF = RPM * 10000 / 60 */
static const uint32_t PARAM_FEED_SHAFT_INC_PER_REV = 10000u;
static const int8_t   PARAM_FEED_CMD_SIGN_R       = 1;
static const int8_t   PARAM_FEED_CMD_SIGN_L       = -1;

static const uint32_t PARAM_FEED_TARGET_COUNTS_DEFAULT = 42500u;
static const uint32_t PARAM_FEED_PROFILE_VEL_DEFAULT   = 42500u;
static const uint32_t PARAM_FEED_PROFILE_ACCEL_PPS2      = 800000u;
static const uint32_t PARAM_FEED_PROFILE_DECEL_PPS2      = 800000u;
static const int32_t  PARAM_FEED_JOG_STEP_COUNTS         = 5000;
static const uint32_t PARAM_FEED_MAX_RPM                 = 3000u;
static const uint8_t  PARAM_FEED_HALT_OPTION_CODE        = 2;
static const uint32_t PARAM_FEED_HALT_DECEL_PP           = 8000000u;
static const uint32_t PARAM_FEED_MAX_PPS =
    (uint32_t)((uint64_t)PARAM_FEED_MAX_RPM * PARAM_FEED_SHAFT_INC_PER_REV / 60u);

/* PV hold manual (Helpers Alimentar L/R): velocidad constante mientras se pulsa. */
static const float    PARAM_FEED_HOLD_RPM_DEFAULT = 60.0f;

// ── [A] LM Guide Modbus (ASDA-B3) ─────────────────────────────────────────

static const uint8_t  PARAM_MODBUS_SLAVE_ID       = 0x01;
static const uint32_t PARAM_MODBUS_BAUD           = 9600;
static const int      PARAM_PIN_MODBUS_RX         = 16;
static const int      PARAM_PIN_MODBUS_TX         = 17;

static const float    PARAM_LM_PR_SPEED_RPM       = 1200.0f;
static const float    PARAM_LM_PR_SPEED_RPM_MIN   = 400.0f;
static const float    PARAM_LM_PR_SPEED_RPM_MAX   = 5000.0f;
static const uint16_t PARAM_LM_ACCEL_MS           = 200;
static const uint16_t PARAM_LM_DECEL_MS           = 500;
static const uint16_t PARAM_LM_RAMP_MS_MIN        = 1;
static const uint16_t PARAM_LM_RAMP_MS_MAX        = 65500;
static const int32_t  PARAM_LM_JOG_DELTA_PUU      = 2000;
static const uint32_t PARAM_LM_SERVO_ON_SETTLE_MS = 2000;

// Validación LM Guide (ASDA PUU vs objetivo; fábrica ServoLMGuide.h [7]).
// Misma magnitud que LMGUIDE_MM_RES en app.py (snap de consignas = tol. llegada).
static const float    PARAM_LM_MOVE_TOLERANCE_MM  = 0.10f;
static const float    PARAM_LM_HOME_TOLERANCE_MM  = 1.0f;
/* Carrera útil jog/manual; igual que LMGUIDE_MAX_TRAVEL_MM en app.py. */
static const float    PARAM_LM_MAX_TRAVEL_MM      = 1460.0f;
/* Tope del tramo de torque: misma carrera útil (antes 120 mm cortaba el home lejos). */
static const float    PARAM_LM_HOME_MAX_TRAVEL_MM = PARAM_LM_MAX_TRAVEL_MM;
/* Trabajo = PUU negativo (app LMGUIDE_PUU_SIGN). Home = 0. */
static const int8_t   PARAM_LM_WORK_PUU_SIGN     = -1;
static const uint32_t PARAM_LM_MOVE_DONE_TIMEOUT_MS = 2000;
static const uint8_t  PARAM_LM_MOVE_MAX_ATTEMPTS  = 1;

static const uint16_t PARAM_LM_HOME_TORQUE_PCT    = 10;
static const uint16_t PARAM_LM_HOME_TIME_MS       = 150;
static const float    PARAM_LM_HOME_SPEED_RPM     = 10.0f;
static const uint16_t PARAM_LM_HOME_METHOD_FWD    = 0x0029;
static const uint16_t PARAM_LM_HOME_METHOD_REV    = 0x002A;
/* Tramo largo a 10 RPM: host lmguide_home / motion_hw_init = 120 s. */
static const uint32_t PARAM_LM_HOME_DONE_TIMEOUT_MS = 60000;

static const uint32_t PARAM_SERIAL_BAUD         = 115200;

// ── [B] Motion.json / set_tune (RAM) ───────────────────────────────────────

enum MotionSide : uint8_t { MOTION_SIDE_R = 0, MOTION_SIDE_L = 1, MOTION_SIDE_COUNT = 2 };

struct MotionFeederSideTune {
  uint32_t profileVelocityPps;
  uint32_t secondaryVelocityPps;
  uint32_t speedSwitchMs;  // V1→V2 desde movimiento de ese lado
  int32_t targetPositionCounts;
};

struct MotionLMGuideTune {
  float prSpeedRpm;       // corte — PR1 / P5.060
  uint16_t accelMs;       // corte — PR1 / P5.020
  uint16_t decelMs;       // corte — PR1 / P5.021
  float travelPrSpeedRpm; // viaje — PR2 / P5.061
  uint16_t travelAccelMs; // viaje — PR2 / P5.022
  uint16_t travelDecelMs; // viaje — PR2 / P5.023
  int32_t posPuu;
};

/* Perfil LM Guide para disparo PR (cut=PR1, travel=PR2). */
enum LmMoveProfile : uint8_t { LM_PROFILE_CUT = 0, LM_PROFILE_TRAVEL = 1 };

struct MotionTune {
  MotionFeederSideTune feeder[MOTION_SIDE_COUNT];
  MotionLMGuideTune lmguide;
  bool dualSpeedEnable;
  uint32_t laserDebounceMs;
};

// ── [C] set_data / modelo (NVS) ────────────────────────────────────────────

struct MotionData {
  float targetLengthMm;
  float toleranceMm;
  float measureCompMm;
  char modeloId[24];
};

static inline void motionTuneSetDefaults(MotionTune* tune) {
  if (!tune) return;
  memset(tune, 0, sizeof(MotionTune));
  for (int i = 0; i < MOTION_SIDE_COUNT; i++) {
    tune->feeder[i].profileVelocityPps = PARAM_FEED_PROFILE_VEL_DEFAULT;
    tune->feeder[i].secondaryVelocityPps = PARAM_FEED_PROFILE_VEL_DEFAULT;
    tune->feeder[i].speedSwitchMs = PARAM_FEED_SPEED_SWITCH_MS_DEFAULT;
    tune->feeder[i].targetPositionCounts = (int32_t)PARAM_FEED_TARGET_COUNTS_DEFAULT;
  }
  tune->lmguide.prSpeedRpm = PARAM_LM_PR_SPEED_RPM;
  tune->lmguide.accelMs = PARAM_LM_ACCEL_MS;
  tune->lmguide.decelMs = PARAM_LM_DECEL_MS;
  tune->lmguide.travelPrSpeedRpm = PARAM_LM_PR_SPEED_RPM;
  tune->lmguide.travelAccelMs = PARAM_LM_ACCEL_MS;
  tune->lmguide.travelDecelMs = PARAM_LM_DECEL_MS;
  tune->lmguide.posPuu = 0;
  tune->dualSpeedEnable = PARAM_FEED_DUAL_SPEED_ENABLE;
  tune->laserDebounceMs = PARAM_FEED_LASER_DEBOUNCE_MS_DEFAULT;
}

static inline void motionDataSetDefaults(MotionData* data) {
  if (!data) return;
  memset(data, 0, sizeof(MotionData));
  data->toleranceMm = PARAM_DATA_TOLERANCE_MM_DEFAULT;
}

// ── Alias compatibilidad (ServoFeeder.h / ServoLMGuide.h / GPIO) ────────────

#define LASER_PIN_R       PARAM_PIN_LASER_R
#define LASER_PIN_L       PARAM_PIN_LASER_L
#define LASER_ACTIVE_HIGH PARAM_LASER_ACTIVE_HIGH
#define JOINT_PIN_R       PARAM_PIN_JOINT_R
#define JOINT_PIN_L       PARAM_PIN_JOINT_L
#define MATERIAL_PIN_R       PARAM_PIN_MATERIAL_R
#define MATERIAL_PIN_L       PARAM_PIN_MATERIAL_L
#define MATERIAL_ACTIVE_HIGH PARAM_MATERIAL_ACTIVE_HIGH
#define SAFETY_PIN        PARAM_PIN_SAFETY

#define SERVO_CAN_TX_GPIO           PARAM_CAN_TX_GPIO
#define SERVO_CAN_RX_GPIO           PARAM_CAN_RX_GPIO
#define SERVO_CAN_BITRATE_KBPS      PARAM_CAN_BITRATE_KBPS
#define SERVO_CAN_NODE_R            PARAM_CAN_NODE_R
#define SERVO_CAN_NODE_L            PARAM_CAN_NODE_L
#define SERVO_CAN_RX_QUEUE_LEN      PARAM_CAN_RX_QUEUE_LEN
#define SERVO_CAN_TX_QUEUE_LEN      PARAM_CAN_TX_QUEUE_LEN
#define SERVO_CAN_INIT_MAX_RETRIES  PARAM_CAN_INIT_MAX_RETRIES
#define SERVO_CAN_INIT_RETRY_MS     PARAM_CAN_INIT_RETRY_MS
#define SERVO_CAN_POWERUP_MS        PARAM_CAN_SERVO_POWERUP_MS
#define SERVO_CAN_FAULT_RESET_MS    PARAM_CAN_FAULT_RESET_MS
#define SERVO_CAN_NMT_PREOP_MS      PARAM_CAN_NMT_PREOP_MS
#define SERVO_CAN_NMT_OPERATIONAL_MS PARAM_CAN_NMT_OPERATIONAL_MS
#define SERVO_CAN_CIA402_STEP_MS    PARAM_CAN_CIA402_STEP_MS
#define SERVO_CAN_CIA402_SHORT_MS   PARAM_CAN_CIA402_SHORT_MS
#define SERVO_CAN_ENC_INC_PER_REV   PARAM_FEED_SHAFT_INC_PER_REV
#define SERVO_CAN_CMD_SIGN_R        PARAM_FEED_CMD_SIGN_R
#define SERVO_CAN_CMD_SIGN_L        PARAM_FEED_CMD_SIGN_L
#define SERVO_CAN_HOME_PP           PARAM_FEED_TARGET_COUNTS_DEFAULT
#define SERVO_CAN_PROFILE_ACCEL_PPS2 PARAM_FEED_PROFILE_ACCEL_PPS2
#define SERVO_CAN_PROFILE_DECEL_PPS2 PARAM_FEED_PROFILE_DECEL_PPS2
#define SERVO_CAN_JOG_STEP_COUNTS   PARAM_FEED_JOG_STEP_COUNTS
#define SERVO_CAN_MAX_RPM           PARAM_FEED_MAX_RPM
#define SERVO_CAN_MAX_PPS           PARAM_FEED_MAX_PPS
#define SERVO_CAN_HALT_OPTION_CODE  PARAM_FEED_HALT_OPTION_CODE
#define SERVO_CAN_HALT_DECEL_PP     PARAM_FEED_HALT_DECEL_PP

#define MODBUS_ASDA_SLAVE_ID      PARAM_MODBUS_SLAVE_ID
#define MODBUS_ASDA_BAUD          PARAM_MODBUS_BAUD
#define ASDA_PR_SPEED_RPM         PARAM_LM_PR_SPEED_RPM
#define ASDA_JOG_DELTA_PUU        PARAM_LM_JOG_DELTA_PUU
#define ASDA_SERVO_ON_SETTLE_MS   PARAM_LM_SERVO_ON_SETTLE_MS
#define ASDA_HOME_TORQUE_PCT_DEFAULT PARAM_LM_HOME_TORQUE_PCT
#define ASDA_HOME_TIME_MS_DEFAULT    PARAM_LM_HOME_TIME_MS
#define ASDA_HOME_SPEED_RPM_DEFAULT  PARAM_LM_HOME_SPEED_RPM
#define ASDA_HOME_METHOD_FORWARD     PARAM_LM_HOME_METHOD_FWD
#define ASDA_HOME_METHOD_REVERSE     PARAM_LM_HOME_METHOD_REV
