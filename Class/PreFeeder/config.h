#pragma once

#include <Arduino.h>

// Lado: comentar la línea siguiente para L, descomentar para R (misma base de firmware).
#define PF_SIDE_RIGHT

#ifndef PF_CONFIG_SIDE
#if defined(PF_SIDE_RIGHT)
#define PF_CONFIG_SIDE 2
#else
#define PF_CONFIG_SIDE 1
#endif
#endif

#if PF_CONFIG_SIDE == 2
#define PF_SIDE_TAG "R"
#define PF_STA_IP_0 10
#define PF_STA_IP_1 10
#define PF_STA_IP_2 32
#define PF_STA_IP_3 102
#define PF_HOSTNAME "prefeeder-R"
#else
#define PF_SIDE_TAG "L"
#define PF_STA_IP_0 10
#define PF_STA_IP_1 10
#define PF_STA_IP_2 32
#define PF_STA_IP_3 101
#define PF_HOSTNAME "prefeeder-L"
#endif

// HTTP hacia el maestro (.100).
static const char* const WIFI_SSID = "R&D_TCM";
static const char* const WIFI_PASS = "TCM2026!r&d";
#define PF_MASTER_HOST "10.10.32.100"
#define STA_GW_0 10
#define STA_GW_1 10
#define STA_GW_2 32
#define STA_GW_3 72
#define STA_MASK_0 255
#define STA_MASK_1 255
#define STA_MASK_2 255
#define STA_MASK_3 0

constexpr uint8_t PIN_CYLINDER = 25;
constexpr int PIN_FEEDER_STEP = 18;
constexpr int PIN_PULLER_STEP = 32;      // MotorA (loop); distinto de Feeder MotorB
constexpr uint8_t PIN_HOLGURA = 22;       // HIGH = holgura OK (ON)
constexpr uint8_t HOLGURA_ON_LEVEL = HIGH;
constexpr uint8_t PIN_TENSION = 21;       // HIGH = límite de tensión (insuficiencia de holgura)
constexpr uint8_t TENSION_ON_LEVEL = HIGH;
constexpr uint8_t PIN_JOG = 23;
constexpr uint8_t JOG_ACTIVE_LEVEL = HIGH;
constexpr uint32_t JOG_STABLE_MS = 20;
// TCS34725 (ColorApi): SDA4, SCL5, flash/LED13.
constexpr int PIN_COLOR_SDA = 4;
constexpr int PIN_COLOR_SCL = 5;
constexpr int PIN_COLOR_LED = 13;
constexpr bool COLOR_LED_ACTIVE_LOW = false;
constexpr float PULLER_GEAR_RATIO = 10.0f;
constexpr float FEEDER_GEAR_RATIO = 1.0f;
constexpr float FEED_RPM = 60.0f;
constexpr float PULLER_RPM = 60.0f;
// SensorMonitor
constexpr uint32_t HOLGURA_ON_STABLE_MS = 50;
constexpr uint32_t HOLGURA_OFF_STABLE_MS = 100;
constexpr uint32_t TENSION_STABLE_MS = 50;  // debounce ON/OFF
// FeedingMode. Valores hasta que el maestro manda los suyos.
constexpr uint16_t HOLGURA_SETTLE_MS = 150;
constexpr uint16_t HOLGURA_SETTLE_MS_MIN = 10;
constexpr uint16_t HOLGURA_SETTLE_MS_MAX = 500;
constexpr float HOLGURA_ON_FEED_SEC = 2.0f;
// Holgura OFF y feeder quieto → FAULT_HOLGURA (gracia si ya hay demanda de giro).
constexpr uint32_t HOLGURA_STOPPED_FAULT_MS = 500;
constexpr uint32_t HOLGURA_STOPPED_SPINUP_MS = 2000;
// Fijo: holgura OFF con feed_lock → idle local. Con feed desbloqueado manda el watchdog.
constexpr uint32_t HOLGURA_EMPTY_IDLE_MS = 8000;
