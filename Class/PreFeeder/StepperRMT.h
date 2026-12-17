#pragma once
#include <Arduino.h>
#include <math.h>
#include "driver/gpio.h"
#include "driver/rmt_types.h"
#include "driver/rmt_tx.h"
#include "driver/rmt_encoder.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

// -------- User-tweakable defaults (compile-time) -----------------
#ifndef STEPPERRMT_DEFAULT_MICROSTEP
#define STEPPERRMT_DEFAULT_MICROSTEP   4
#endif
#ifndef STEPPERRMT_DEFAULT_ACCEL_RPM_S
#define STEPPERRMT_DEFAULT_ACCEL_RPM_S 3000
#endif
#ifndef STEPPERRMT_DEFAULT_DECEL_RPM_S
#define STEPPERRMT_DEFAULT_DECEL_RPM_S 3000
#endif
#ifndef STEPPERRMT_PULSE_US
#define STEPPERRMT_PULSE_US            10
#endif
#ifndef STEPPERRMT_BASE_STEPS_PER_REV
#define STEPPERRMT_BASE_STEPS_PER_REV  200
#endif
#ifndef STEPPERRMT_RMT_RES_HZ
#define STEPPERRMT_RMT_RES_HZ          312500
#endif

// -------- Driver selection --------------------------------------
enum StepperDriverType : uint8_t {
  DRIVER_DM556T = 0,
  DRIVER_DRV8825 = 1
};

class StepperRMT {
public:
  struct Pins {
    int step=25, dir=26, en=27, ms1=14, ms2=12, ms3=13, rst=-1;
  };

  StepperRMT(StepperDriverType driver, const Pins& pins);

  bool begin();

  void setDefault(uint16_t microstep, float accel_rpm_s, float decel_rpm_s);

  bool setMicrostep(uint16_t microstep);

  bool setSpeed(float rpm, float accel_override_rpm_s = -1.0f);

  void Stop();

  void Brake();

  float currentRPM() const { return _cur_rpm; }
  float targetRPM()  const { return _tgt_rpm; }
  float defaultAccel() const { return _accel_def; }
  float defaultDecel() const { return _decel_def; }
  uint16_t microstep() const { return _microstep; }
  StepperDriverType driver() const { return _driver; }
  bool isEnabled() const { return _enabled; }

private:
  void _enable(bool on);
  void _setDirLevel(bool cw);
  void _applyMicrostepPins();     
  static void _rampTimerThunk(void* arg);
  void _rampTimerISR();           
  static void _pulseTaskThunk(void* arg);
  void _pulseTask();             

  inline uint32_t _rpmToPeriodUs(float rpm) const {
    if (rpm <= 0) return 0;
    const float steps_per_rev = STEPPERRMT_BASE_STEPS_PER_REV * (float)_microstep_eff;
    const float steps_per_sec = (rpm * steps_per_rev) / 60.0f;
    if (steps_per_sec < 1e-6f) return 0;
    const float period_us = 1e6f / steps_per_sec;
    return (uint32_t)(period_us + 0.5f);
  }

  StepperDriverType _driver;
  Pins _pins;

  bool _step_active_high;
  bool _dir_active_high;
  bool _en_active_high;   

  volatile float _cur_rpm = 0.0f;
  volatile float _tgt_rpm = 0.0f;
  volatile float _accel_def = STEPPERRMT_DEFAULT_ACCEL_RPM_S;
  volatile float _decel_def = STEPPERRMT_DEFAULT_DECEL_RPM_S;
  volatile float _accel_override = -1.0f; 

  volatile bool  _hold_on_zero = false;  
  volatile bool  _enabled = false;
  volatile int   _dir_sign = +1;         

  uint16_t _microstep = STEPPERRMT_DEFAULT_MICROSTEP;  
  uint16_t _microstep_eff = STEPPERRMT_DEFAULT_MICROSTEP; 

  rmt_channel_handle_t  _rmt = nullptr;
  rmt_encoder_handle_t  _enc = nullptr;
  rmt_transmit_config_t _txcfg = { .loop_count = 0 };

  esp_timer_handle_t _rampTimer = nullptr;
  TaskHandle_t       _pulseTaskHandle = nullptr;
  portMUX_TYPE       _mux = portMUX_INITIALIZER_UNLOCKED;
};
