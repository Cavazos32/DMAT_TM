#include "ColorApi.h"
#include <math.h>
#include <string.h>

const char* const ColorApi::NOMBRES[ColorApi::NUM_COLORES] = {
  "Rojo",            // 1
  "Azul celeste",    // 2
  "Negro",           // 3
  "Azul oscuro",     // 4
  "Blanco / cafe",   // 5
  "Blanco / blanco", // 6
  "Verde",           // 7
  "Amarillo",        // 8
  "Gris / cafe",     // 9
  "Gris / blanco",   // 10
};

bool ColorApi::idValido(int id) const {
  return id >= 1 && id <= NUM_COLORES;
}

bool ColorApi::begin(int pinSda, int pinScl, int pinLed, bool ledPolaridadInvertida) {
  _pinSda = pinSda;
  _pinScl = pinScl;
  _pinLed = pinLed;
  _nivelLedOn = ledPolaridadInvertida ? LOW : HIGH;

  pinMode(_pinLed, OUTPUT);
  ajustarLed(false);

  Wire.begin(_pinSda, _pinScl);
  cargarSlots();
  conectarSensor();
  return _conectado;
}

const char* ColorApi::nombre(int id) const {
  if (!idValido(id)) return "";
  return NOMBRES[indice(id)];
}

bool ColorApi::estaCalibrado(int id) const {
  if (!idValido(id)) return false;
  return _slots[indice(id)].calibrado != 0;
}

bool ColorApi::seleccionar(int id) {
  if (!idValido(id)) return false;
  _colorActivo = id;
  return true;
}

bool ColorApi::perfil(int id, float& r, float& g, float& b, float& clearV,
                      float& transpV) const {
  if (!estaCalibrado(id)) return false;
  const Slot& slot = _slots[indice(id)];
  r = slot.r;
  g = slot.g;
  b = slot.b;
  clearV = slot.clearAvg;
  transpV = slot.transpAvg;
  return true;
}

bool ColorApi::calibrar() {
  return calibrar(_colorActivo);
}

bool ColorApi::calibrar(int id) {
  if (!_memoriaLista || !idValido(id)) return false;
  if (!_conectado) conectarSensor();
  if (!_conectado) return false;

  float r = 0, g = 0, b = 0, clearV = 0, transpV = 0;
  if (!capturarPromedio(r, g, b, clearV, transpV)) return false;

  Slot backup = _slots[indice(id)];
  Slot& slot = _slots[indice(id)];
  slot.r = r;
  slot.g = g;
  slot.b = b;
  slot.clearAvg = clearV;
  slot.transpAvg = transpV;
  // Igual que sensorcolor 2.ino (defaults; la UI del sketch no los edita).
  slot.limR = 25.0f;
  slot.limG = 25.0f;
  slot.limB = 25.0f;
  slot.limClear = 400.0f;
  slot.limTransp = 12.0f;
  slot.calibrado = 1;
  _colorActivo = id;

  if (!guardarSlot(id)) {
    slot = backup;
    return false;
  }
  return true;
}

bool ColorApi::trigger() {
  return trigger(_colorActivo);
}

bool ColorApi::trigger(int id) {
  if (!idValido(id)) return false;

  const Slot& slot = _slots[indice(id)];
  if (!slot.calibrado) return false;

  if (!_conectado) conectarSensor();
  if (!_conectado) return false;

  // Igual que handleDetect del sketch: 1 lectura válida tras LED + descarte.
  float r = 0, g = 0, b = 0, clearV = 0, transpV = 0;
  if (!capturarUna(r, g, b, clearV, transpV)) return false;

  _colorActivo = id;
  return dentroDeLimites(slot, r, g, b, clearV, transpV);
}

void ColorApi::mantener() {
  if (!_conectado && (millis() - _ultimoIntento >= 2000)) {
    conectarSensor();
  }
}

// ------------------------------------------------------------
// Internos — sensorcolor 2.ino (calibracionAutomatica / handleDetect)
// ------------------------------------------------------------

void ColorApi::ajustarLed(bool encender) {
  int apagado = (_nivelLedOn == HIGH) ? LOW : HIGH;
  digitalWrite(_pinLed, encender ? _nivelLedOn : apagado);
}

void ColorApi::conectarSensor() {
  _ultimoIntento = millis();
  Wire.begin(_pinSda, _pinScl);
  _conectado = _driver.begin(DIRECCION_I2C, &Wire);
  Wire.begin(_pinSda, _pinScl);
}

float ColorApi::calcularTransparencia(float r, float g, float b) {
  float mx = max(r, max(g, b));
  float mn = min(r, min(g, b));
  if (mx < 1.0f) return 100.0f;
  float chroma = (mx - mn) / mx;
  return constrain((1.0f - chroma) * 100.0f, 0.0f, 100.0f);
}

void ColorApi::leerSensor() {
  if (!_conectado) return;

  // Misma ruta que sensorcolor 2.ino (getRawData + RGB/Clear).
  uint16_t rawR = 0, rawG = 0, rawB = 0, rawC = 0;
  _driver.getRawData(&rawR, &rawG, &rawB, &rawC);
  _rawR = rawR;
  _rawG = rawG;
  _rawB = rawB;
  _rawC = rawC;

  if (_rawC == 0) {
    _rgbR = _rgbG = _rgbB = 0;
  } else {
    float scale = 255.0f / float(_rawC);
    float r = _rawR * scale;
    float g = _rawG * scale;
    float b = _rawB * scale;
    if (r > 255.0f) r = 255.0f;
    if (g > 255.0f) g = 255.0f;
    if (b > 255.0f) b = 255.0f;
    _rgbR = r;
    _rgbG = g;
    _rgbB = b;
  }
  _transp = calcularTransparencia(_rgbR, _rgbG, _rgbB);
}

void ColorApi::encenderLedParaLectura() {
  ajustarLed(true);
  delay(LED_STABLE_MS);
  leerSensor();  // descarte
  delay(LED_AFTER_DISCARD_MS);
}

void ColorApi::apagarLedTrasLectura() {
  ajustarLed(false);
}

bool ColorApi::dentroDeLimites(const Slot& slot, float r, float g, float b,
                               float clearV, float transpV) const {
  // Exacto como sensorcolor 2.ino / dentroDeLimites().
  return fabsf(r - slot.r) <= slot.limR &&
         fabsf(g - slot.g) <= slot.limG &&
         fabsf(b - slot.b) <= slot.limB &&
         fabsf(clearV - slot.clearAvg) <= slot.limClear &&
         fabsf(transpV - slot.transpAvg) <= slot.limTransp;
}

bool ColorApi::capturarUna(float& r, float& g, float& b, float& clearV,
                           float& transpV) {
  if (!_conectado) return false;
  encenderLedParaLectura();
  leerSensor();
  apagarLedTrasLectura();
  r = _rgbR;
  g = _rgbG;
  b = _rgbB;
  clearV = float(_rawC);
  transpV = _transp;
  _lastR = r;
  _lastG = g;
  _lastB = b;
  _lastClear = clearV;
  _lastTransp = transpV;
  _lastValid = true;
  return true;
}

bool ColorApi::capturarPromedio(float& r, float& g, float& b, float& clearV,
                                float& transpV) {
  if (!_conectado) return false;

  encenderLedParaLectura();

  float sumR = 0, sumG = 0, sumB = 0, sumC = 0, sumT = 0;
  for (int i = 0; i < NUM_MUESTRAS; ++i) {
    if (i > 0) delay(SAMPLE_GAP_MS);
    leerSensor();
    sumR += _rgbR;
    sumG += _rgbG;
    sumB += _rgbB;
    sumC += float(_rawC);
    sumT += _transp;
  }

  apagarLedTrasLectura();

  r = sumR / NUM_MUESTRAS;
  g = sumG / NUM_MUESTRAS;
  b = sumB / NUM_MUESTRAS;
  clearV = sumC / NUM_MUESTRAS;
  transpV = sumT / NUM_MUESTRAS;
  _lastR = r;
  _lastG = g;
  _lastB = b;
  _lastClear = clearV;
  _lastTransp = transpV;
  _lastValid = true;
  return true;
}

void ColorApi::cargarSlots() {
  _memoriaLista = _memoria.begin("color-api-v2", false);
  if (!_memoriaLista) return;

  for (int i = 0; i < NUM_COLORES; ++i) {
    String clave = "c" + String(i + 1);
    Slot slot = {};
    if (_memoria.isKey(clave.c_str()) &&
        _memoria.getBytes(clave.c_str(), &slot, sizeof(slot)) == sizeof(slot)) {
      _slots[i] = slot;
    } else {
      _slots[i] = {};
    }
  }
}

bool ColorApi::guardarSlot(int id) {
  if (!_memoriaLista || !idValido(id)) return false;
  String clave = "c" + String(id);
  const Slot& slot = _slots[indice(id)];
  return _memoria.putBytes(clave.c_str(), &slot, sizeof(slot)) == sizeof(slot);
}
