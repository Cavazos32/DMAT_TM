#pragma once

#include <stdint.h>

// Fallas compartidas por el lado y el maestro. No cambiar los números.
enum SystemFault : uint8_t {
  FAULT_NONE = 0,
  FAULT_CYLINDER = 3,
  FAULT_HOLGURA = 6,  // legado; el firmware ya no lo enciende por holgura OFF
  FAULT_TENSION = 7,  // pin tensión: única falla de “insuficiencia de holgura” (E099/E100)
};

// Estado que ve el maestro. Error gana sobre busy.
// No hay modo standby: vacío / paro manual quedan en idle (enclavados hasta rearm).
enum PfRunState : uint8_t {
  PF_RUN_IDLE = 0,
  PF_RUN_BUSY = 1,
  PF_RUN_ERROR = 2,
};

#define PF_HTTP_STATUS "/api/status"
#define PF_HTTP_CONFIG "/api/config"

static inline PfRunState pfResolveState(SystemFault fault, bool feeding) {
  if (fault != FAULT_NONE) return PF_RUN_ERROR;
  return feeding ? PF_RUN_BUSY : PF_RUN_IDLE;
}

static inline const char* pfStateName(PfRunState state) {
  switch (state) {
    case PF_RUN_BUSY: return "busy";
    case PF_RUN_ERROR: return "error";
    default: return "idle";
  }
}

static inline const char* pfFaultName(SystemFault fault) {
  switch (fault) {
    case FAULT_CYLINDER: return "Cilindro";
    case FAULT_HOLGURA: return "Holgura";
    case FAULT_TENSION: return "Tension";
    default: return "";
  }
}
