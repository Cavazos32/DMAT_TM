#pragma once

/*
 * PlcIo_Uso.h — MCU PLC (ESP32) ↔ sensores + válvulas neumáticas (GPIO)
 *
 * No hay Modbus ni CAN hacia el PLC: entradas y salidas digitales por nivel.
 * Órdenes por Serial. Sin WiFi.
 * Referencia: Parameters.h · PlcStates.h · MCU_PLC.ino
 *
 * Segmentos:
 *   [1] Enlace físico (pines entrada/salida)
 *   [2] Códigos lógicos (bytes PlcStates — solo etiqueta, no trama serial)
 *   [3] Salidas válvulas — nivel sostenido
 *   [4] Entradas sensores — lectura y debounce
 *   [5] Blower y reset
 *   [6] All off
 *   [7] Ejemplos numéricos
 */

#include <stdint.h>

// ═══════════════════════════════════════════════════════════════════════════
// [1] Enlace físico — MCU ↔ I/O
// ═══════════════════════════════════════════════════════════════════════════


#ifndef PLC_PIN_IN_CUTTER
static const uint8_t PLC_PIN_IN_CUTTER  = 26;
static const uint8_t PLC_PIN_IN_GRIPPER = 27;
static const uint8_t PLC_PIN_IN_HOLDER  = 32;
static const uint8_t PLC_PIN_IN_ENCODER = 34;

static const uint8_t PLC_PIN_OUT_CUTTER_R = 25;
static const uint8_t PLC_PIN_OUT_CUTTER_L = 14;
static const uint8_t PLC_PIN_OUT_GRIPPER  = 16;
static const uint8_t PLC_PIN_OUT_HOLDER   = 17;
static const uint8_t PLC_PIN_OUT_ENCODER  = 21;
static const uint8_t PLC_PIN_OUT_RESET    = 33;

static const uint8_t PLC_BIT_GRIPPER = (1 << 0);
static const uint8_t PLC_BIT_HOLDER  = (1 << 1);
static const uint8_t PLC_BIT_CUTTER  = (1 << 2);
static const uint8_t PLC_BIT_ENCODER = (1 << 5);
#endif

// ═══════════════════════════════════════════════════════════════════════════
// [2] Códigos lógicos (PlcStates.h — mapa nombre ↔ byte)
// ═══════════════════════════════════════════════════════════════════════════

#ifndef PLC_CMD_CUTTER_R
static const uint8_t PLC_CMD_CUTTER_R        = 0x19;
static const uint8_t PLC_CMD_CUTTER_L        = 0x1A;
static const uint8_t PLC_CMD_GRIPPER         = 0x1B;
static const uint8_t PLC_CMD_HOLDER          = 0x1C;
static const uint8_t PLC_CMD_ENCODER_VALVE   = 0x1D;
static const uint8_t PLC_CMD_RESET           = 0x1E;
static const uint8_t PLC_CMD_HOLDER_ENCODER  = 0x2A;
static const uint8_t PLC_CMD_CUTTERS         = 0x2B;

static const uint8_t PLC_ERR_CUTTER  = 0x1F;
static const uint8_t PLC_ERR_GRIPPER = 0x20;
static const uint8_t PLC_ERR_HOLDER  = 0x21;
static const uint8_t PLC_ERR_ENCODER = 0x22;
#endif

// ═══════════════════════════════════════════════════════════════════════════
// [3] Válvulas — nivel sostenido (MCU → PLC/driver)
// ═══════════════════════════════════════════════════════════════════════════

// ═══════════════════════════════════════════════════════════════════════════
// [4] Sensores — lectura (drive → MCU)
// ═══════════════════════════════════════════════════════════════════════════

#ifndef PLC_SENSOR_DEBOUNCE_MS
static const unsigned long PLC_SENSOR_DEBOUNCE_MS = 150;
static const unsigned long PLC_BOOT_GRACE_MS      = 15000;
#endif


// ═══════════════════════════════════════════════════════════════════════════
// [5] Reset hardware
// ═══════════════════════════════════════════════════════════════════════════

// ═══════════════════════════════════════════════════════════════════════════
// [6] All off
// ═══════════════════════════════════════════════════════════════════════════

// ═══════════════════════════════════════════════════════════════════════════
// [7] Ejemplos numéricos
// ═══════════════════════════════════════════════════════════════════════════
// ── Ejemplo A: Gripper ON ──
// ── Ejemplo A2: Gripper + holder/encoder en una sola orden ──
// ── Ejemplo B: Holder+Encoder con settle_ms=100 ──
// ── Ejemplo C: Cutters ms=50 ──
// ── Ejemplo F: Leer sensor Cutter ──
// ── Ejemplo G: Reset ──
