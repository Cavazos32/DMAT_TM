#pragma once

#include <Arduino.h>
#include <Wire.h>
#include <Preferences.h>
#include <Adafruit_TCS34725.h>

// ============================================================
// API de color TCS34725 — alineada a sensorcolor 2.ino
//
// Calibrar: LED + descarte + 20 muestras @ 400 ms → promedio.
// Trigger:  LED + descarte + 1 lectura (como /api/detect).
// Lectura:  getRawData + RGB 0..255 / Clear + transparencia.
// Match:    ±25 RGB, ±400 Clear, ±12 Transp.
// ============================================================

class ColorApi {
public:
  static constexpr int NUM_COLORES = 10;  // IDs 1..10
  static constexpr uint8_t DIRECCION_I2C = 0x29;

  // Catálogo fijo
  // 1 Rojo | 2 Azul celeste | 3 Negro | 4 Azul oscuro
  // 5 Blanco/cafe | 6 Blanco/blanco | 7 Verde | 8 Amarillo
  // 9 Gris/cafe | 10 Gris/blanco
  static const char* const NOMBRES[NUM_COLORES];

  // begin(sda, scl, led). Si ledPolaridadInvertida=true, el LED se prende en LOW.
  // Defaults alineados a PreFeeder (config.h): SDA4 SCL5 LED13.
  bool begin(int pinSda = 4, int pinScl = 5, int pinLed = 13,
             bool ledPolaridadInvertida = false);

  bool seleccionar(int id);
  int colorActivo() const { return _colorActivo; }
  const char* nombre(int id) const;
  bool estaCalibrado(int id) const;
  bool sensorConectado() const { return _conectado; }

  bool calibrar();
  bool calibrar(int id);

  // true = good (dentro de límites), false = ng / error.
  bool trigger();
  bool trigger(int id);

  void mantener();

  // Última captura (calibrar/trigger) para telemetría HMI.
  float lastR() const { return _lastR; }
  float lastG() const { return _lastG; }
  float lastB() const { return _lastB; }
  float lastClear() const { return _lastClear; }
  float lastTransp() const { return _lastTransp; }
  bool lastValid() const { return _lastValid; }

  // Perfil guardado del ID (false si no calibrado).
  bool perfil(int id, float& r, float& g, float& b, float& clearV,
              float& transpV) const;

private:
  // Perfil como sensorcolor 2.ino: RGB 0..255 + Clear + transparencia + límites.
  struct Slot {
    uint8_t calibrado = 0;
    float r = 0, g = 0, b = 0;
    float clearAvg = 0;
    float transpAvg = 0;
    // Defaults del sketch (UI no los edita).
    float limR = 25.0f, limG = 25.0f, limB = 25.0f;
    float limClear = 400.0f;
    float limTransp = 12.0f;
  };

  // Exacto sensorcolor 2.ino: AUTO_SAMPLES / AUTO_SAMPLE_GAP_MS.
  static constexpr int NUM_MUESTRAS = 20;
  static constexpr uint32_t SAMPLE_GAP_MS = 400;
  static constexpr uint32_t LED_STABLE_MS = 120;
  static constexpr uint32_t LED_AFTER_DISCARD_MS = 60;

  Adafruit_TCS34725 _driver{TCS34725_INTEGRATIONTIME_50MS, TCS34725_GAIN_4X};
  Preferences _memoria;
  Slot _slots[NUM_COLORES] = {};

  int _pinSda = 4;
  int _pinScl = 5;
  int _pinLed = 13;
  int _nivelLedOn = HIGH;
  int _colorActivo = 1;
  bool _conectado = false;
  bool _memoriaLista = false;
  uint32_t _ultimoIntento = 0;

  uint16_t _rawR = 0, _rawG = 0, _rawB = 0, _rawC = 0;
  float _rgbR = 0, _rgbG = 0, _rgbB = 0;
  float _transp = 0;

  float _lastR = 0, _lastG = 0, _lastB = 0;
  float _lastClear = 0, _lastTransp = 0;
  bool _lastValid = false;

  bool idValido(int id) const;
  int indice(int id) const { return id - 1; }

  void ajustarLed(bool encender);
  void conectarSensor();
  void leerSensor();
  void encenderLedParaLectura();
  void apagarLedTrasLectura();
  static float calcularTransparencia(float r, float g, float b);
  bool dentroDeLimites(const Slot& slot, float r, float g, float b,
                       float clearV, float transpV) const;
  bool capturarPromedio(float& r, float& g, float& b, float& clearV,
                        float& transpV);
  bool capturarUna(float& r, float& g, float& b, float& clearV, float& transpV);

  void cargarSlots();
  bool guardarSlot(int id);
};
