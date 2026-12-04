#pragma once

#include <stdint.h>

// The master bounds a press independently of the HMI. The side bounds it
// independently of its network task, including when an HTTP call blocks.
constexpr uint32_t PF_FORCE_MASTER_MS = 1200;
constexpr uint32_t PF_FORCE_CONFIG_GAP_MS = 500;

struct ForceFeedLease {
  uint32_t id = 0;
  uint32_t startedAt = 0;
  uint32_t duration = 0;

  uint32_t remaining(uint32_t now) const {
    const uint32_t elapsed = now - startedAt;
    return id && elapsed < duration ? duration - elapsed : 0;
  }

  void cancel() { duration = 0; }  // Keep ID to reject a stale renewal.

  void begin(uint32_t key, uint32_t now, uint32_t ms) {
    id = key;
    startedAt = now;
    duration = ms;
  }

  // A duplicate ID may prolong only an unexpired local hold. Use the request
  // start as the clock origin so slow HTTP replies cannot extend the budget.
  bool receive(uint32_t key, uint32_t ms, uint32_t requestedAt, uint32_t now) {
    if (!key || !ms || (key == id && !remaining(now))) {
      cancel();
      return false;
    }
    if (ms > PF_FORCE_CONFIG_GAP_MS) ms = PF_FORCE_CONFIG_GAP_MS;
    begin(key, requestedAt, ms);
    return remaining(now) != 0;
  }
};
