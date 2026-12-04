"""Exercise the pre-feeder control loop without connecting to hardware."""

import pathlib
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
FEEDER = ROOT / "Class" / "PreFeeder"


class PreFeederFirmwareTests(unittest.TestCase):
    def test_tension_and_remote_hold(self):
        sketch = (FEEDER / "PreFeeder.ino").read_text(encoding="utf-8")
        start = sketch.index("static void beginHolguraFeed(")
        end = sketch.index("// --- HTTP hacia el maestro.", start)
        production_loop = sketch[start:end]
        settings = (FEEDER / "config.h").read_text(encoding="utf-8")
        constants = "\n".join(line for line in settings.splitlines()
                              if line.startswith("constexpr uint32_t HOLGURA_")
                              and any(key in line for key in ("STOPPED", "EMPTY_IDLE")))
        self.run_cpp(STUBS + constants + "\n" + production_loop + CASES)

    def test_master_rejects_legacy_start_and_expired_renewals(self):
        sketch = (FEEDER / "Master" / "Master.ino").read_text(encoding="utf-8")
        link_helpers = sketch[sketch.index("static bool forceLinkFresh("):
                              sketch.index("static SideLive* sideLive(")]
        config = sketch[sketch.index("static void handleConfigGet() {"):
                        sketch.index("static const char* autoTarget(")]
        commands = sketch[sketch.index("static const char* autoTarget("):
                          sketch.index("static void replyClearFaultSerial(")]
        rearm_lifetime = next(line for line in sketch.splitlines()
                              if line.startswith("static constexpr uint32_t PF_AUTO_REARM_LIFETIME_MS"))
        self.run_cpp(MASTER_STUBS + rearm_lifetime + "\n" + link_helpers + MASTER_RESPONSE
                     + config + commands + MASTER_CASES)

    def run_cpp(self, program):
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "test.cpp"
            binary = pathlib.Path(directory) / "test"
            source.write_text(program, encoding="utf-8")
            subprocess.run(
                ["g++", "-std=c++11", "-Wall", "-Werror", "-I", str(FEEDER),
                 str(source), "-o", str(binary)], check=True,
            )
            subprocess.run([str(binary)], check=True)


STUBS = r"""
#include <cassert>
#include "ErrorCode.h"
#include "ForceFeedLease.h"
struct SensorSnapshot { bool holguraOn, tensionOn, cylinderOpen; };
struct FeedParams { float rpm, pullerRpm; uint32_t settleMs; float onSec; };
enum Mode { FEED_NONE, FEED_HOLGURA };
enum Phase { HOLG_IDLE, HOLG_WAIT_ON, HOLG_SETTLE, HOLG_TIMED_FEED };
struct AutoFeedCommands { bool locked, stop, rearm; };
static AutoFeedCommands queued = {false, false, false};
static SystemFault fault = FAULT_NONE;
static Mode feederMode = FEED_NONE;
static Phase holguraPhase = HOLG_IDLE;
static bool gClearFaultReq, gEmptyIdle, gJogBtn, gManualStopped;
static bool feederDemand, pendingTension, remoteHold, jogInput, checkMotorRPM = true;
static bool holguraOffMoving, holguraSawOn, holguraLastOn;
static uint32_t holguraOffSinceMs, holguraOffStoppedSinceMs;
static uint32_t holguraSettleEndMs, holguraTimedEndMs;
static float feederOut, pullerOut;
static SensorSnapshot snapshot = {true, false, false};
static const int PIN_JOG = 23, INPUT_PULLUP = 0, JOG_ACTIVE_LEVEL = 1;
static const uint32_t JOG_STABLE_MS = 20;
static void pinMode(int, int) {}
static int digitalRead(int) { return jogInput; }
static const SensorSnapshot& SensorMonitor(uint32_t) { return snapshot; }
static FeedParams paramsNow() { return {80, 50, 150, 2}; }
static void FeedMotor(float rpm) { feederOut = rpm; }
static void MotorPuller(float rpm) { pullerOut = rpm; }
static bool remoteForceFeedActive() { return remoteHold; }
static void cancelRemoteForceFeed() { remoteHold = false; }
static bool autoStandby() { return gEmptyIdle || gManualStopped; }
static bool FeedMotorMoving() { return feederOut > 0; }
static bool feedOutputMoving() { return checkMotorRPM && feederOut > 0; }
static void resetHolguraEmptyTimer() { holguraOffMoving = false; holguraOffSinceMs = 0; }
static void stopFeederDemand() {
  feederDemand = false; feederMode = FEED_NONE; holguraPhase = HOLG_IDLE;
  holguraSettleEndMs = holguraTimedEndMs = 0;
  holguraLastOn = holguraSawOn = false;
  resetHolguraEmptyTimer();
}
static void holguraOnRisingEdge(uint32_t nowMs, const FeedParams& p) {
  holguraSawOn = true; holguraPhase = HOLG_SETTLE;
  holguraSettleEndMs = nowMs + p.settleMs; holguraTimedEndMs = 0;
}
static AutoFeedCommands takeAutoCommands() {
  const auto data = queued; queued.stop = queued.rearm = false; return data;
}
static void applyFeedOutputs(const FeedParams& p) {
  FeedMotor(feederDemand && fault == FAULT_NONE ? p.rpm : 0);
  MotorPuller(feederDemand && fault == FAULT_NONE ? p.pullerRpm : 0);
}
static void enterFault(SystemFault value) {
  fault = value; stopFeederDemand(); applyFeedOutputs(paramsNow());
}
static void tryClearFault(const SensorSnapshot& s) {
  if ((fault == FAULT_CYLINDER && !s.cylinderOpen) ||
      (fault == FAULT_HOLGURA && s.holguraOn) ||
      (fault == FAULT_TENSION && !s.tensionOn)) fault = FAULT_NONE;
}
static bool takeTensionRise() {
  const bool value = pendingTension; pendingTension = false; return value;
}
"""


CASES = r"""
int main() {
  fault = FAULT_HOLGURA;
  pendingTension = true;  // short pulse has already fallen before this loop
  FeedingMode(10);
  assert(fault == FAULT_HOLGURA && pendingTension);
  gClearFaultReq = true;
  FeedingMode(12);
  assert(fault == FAULT_TENSION && !pendingTension);

  // A distinct new event coinciding with a successful Reset is not lost.
  pendingTension = true;
  gClearFaultReq = true;
  FeedingMode(14);
  assert(fault == FAULT_TENSION && !pendingTension);
  snapshot.tensionOn = true;
  gClearFaultReq = true;
  FeedingMode(16);
  assert(fault == FAULT_TENSION);
  snapshot.tensionOn = false;
  gClearFaultReq = true;
  FeedingMode(18);
  assert(fault == FAULT_NONE);

  snapshot.cylinderOpen = true;
  pendingTension = true;
  FeedingMode(20);
  assert(fault == FAULT_CYLINDER && pendingTension);
  snapshot.cylinderOpen = false;
  FeedingMode(22);
  assert(fault == FAULT_TENSION && !pendingTension);
  gClearFaultReq = true;
  FeedingMode(24);
  assert(fault == FAULT_NONE);

  // The remote path must relinquish motor demand even with feed lock off.
  assert(!queued.locked);
  remoteHold = true;
  FeedingMode(26);
  assert(feederOut == 80 && pullerOut == 50);
  remoteHold = false;
  FeedingMode(28);
  assert(!feederDemand && feederOut == 0 && pullerOut == 0);

  // Demand alone is not time spent moving with the sensor OFF.
  snapshot.holguraOn = false;
  checkMotorRPM = false;
  FeedingMode(30);
  FeedingMode(30 + HOLGURA_EMPTY_IDLE_MS);
  assert(!autoStandby() && feederOut == 80);
  checkMotorRPM = true;
  uint32_t start = 32 + HOLGURA_EMPTY_IDLE_MS;
  FeedingMode(start);
  FeedingMode(start + HOLGURA_EMPTY_IDLE_MS - 1);
  assert(!autoStandby() && feederOut == 80);
  FeedingMode(start + HOLGURA_EMPTY_IDLE_MS);
  assert(gEmptyIdle && !gManualStopped && fault == FAULT_NONE && feederOut == 0);
  assert(pfResolveState(fault, feederDemand, autoStandby()) == PF_RUN_STANDBY);

  // Sensor ON, an ordinary lock/unlock, JOG, and Reset cannot clear standby.
  uint32_t next = start + HOLGURA_EMPTY_IDLE_MS + 1;
  snapshot.holguraOn = true;
  gClearFaultReq = true;
  queued.locked = true;
  FeedingMode(next++);
  queued.locked = false;
  FeedingMode(next++);
  assert(gEmptyIdle && feederOut == 0);
  remoteHold = true;
  FeedingMode(next++);
  assert(gEmptyIdle && feederOut == 80);
  remoteHold = false;
  FeedingMode(next++);
  assert(gEmptyIdle && feederOut == 0);

  // Explicit Rearm can clear standby while hardware is still locked.
  queued.rearm = queued.locked = true;
  snapshot.holguraOn = false;
  FeedingMode(next++);
  assert(!autoStandby() && feederOut == 0);
  queued.locked = false;
  FeedingMode(next++);
  assert(feederOut == 80);

  // Sustained sensor ON preserves settle + programmed feed, and resets OFF time.
  FeedingMode(next += HOLGURA_EMPTY_IDLE_MS - 100);
  snapshot.holguraOn = true;
  FeedingMode(next += 50);
  assert(holguraPhase == HOLG_SETTLE && !holguraOffMoving && feederOut == 80);
  FeedingMode(next += 150);
  assert(holguraPhase == HOLG_TIMED_FEED && feederOut == 80);
  FeedingMode(next += 2000);
  assert(!autoStandby() && feederOut == 0);

  // Dedicated STOP cancels remote motion and latches until explicit Rearm.
  remoteHold = true;
  FeedingMode(next++);
  assert(feederOut == 80);
  queued.stop = true;
  FeedingMode(next++);
  assert(gManualStopped && autoStandby() && !remoteHold && feederOut == 0);
  jogInput = true;
  FeedingMode(next++);
  FeedingMode(next += JOG_STABLE_MS);
  assert(gManualStopped && feederOut == 80);
  jogInput = false;
  FeedingMode(next++);
  FeedingMode(next += JOG_STABLE_MS);
  assert(gManualStopped && feederOut == 0);

  ForceFeedLease slave;
  assert(slave.receive(1, PF_FORCE_MASTER_MS, 100, 105));
  assert(slave.remaining(599) == 1 && !slave.remaining(600));
  assert(!slave.receive(1, 1200, 601, 605));  // no renewal after local expiry
  assert(slave.receive(2, 500, 606, 610));
  slave.cancel();  // disconnected, not just timed out
  assert(!slave.receive(2, 500, 611, 615));
  assert(!slave.receive(3, 200, 616, 817));  // stale response: request budget expired
  assert(slave.receive(4, 100, UINT32_MAX - 5, 4));  // normal millis rollover
  assert(slave.remaining(4) == 90);
  assert(!slave.receive(0, 0, 5, 5));  // release or config without valid lease
  assert(!slave.remaining(5));
}
"""


MASTER_STUBS = r"""
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <string>
#include "ForceFeedLease.h"
#define F(value) value

struct String : std::string {
  using std::string::string;
  char charAt(unsigned index) const { return index < size() ? (*this)[index] : '\0'; }
  int indexOf(const char* key) const { auto n = find(key); return n == npos ? -1 : (int)n; }
};
struct SideLive {
  ForceFeedLease forceFeed, autoRearm;
  bool autoStop = false, autoControlSupported = false;
  uint32_t forceLinkId = 0, forceLinkAt = 0;
};
static SideLive liveL, liveR;
static bool wifiUp = true;
static bool gFeedLock = true;
static uint32_t clockMs = 200;
static uint32_t millis() { return clockMs; }
static uint32_t esp_random() { static uint32_t next = 3; return ++next; }
static SideLive* sideLive(char side) { return side == 'L' ? &liveL : side == 'R' ? &liveR : nullptr; }
static bool sideOnline(const SideLive&, uint32_t) { return true; }
static bool jsonSide(const String& s, char& side) {
  auto at = s.find("\"side\":\"");
  if (at == std::string::npos) return false;
  side = s.charAt(at + 8);
  return true;
}
static bool jsonBool(const String& s, const char* key, bool& value) {
  const std::string needle = std::string("\"") + key + "\":";
  auto at = s.find(needle);
  if (at == std::string::npos) return false;
  value = s.compare(at + needle.size(), 4, "true") == 0;
  return true;
}
struct SerialStub {
  std::string output;
  void print(const char* s) { output += s; }
  void print(char c) { output += c; }
  void println(const char* s) { print(s); output += '\n'; }
} Serial;
struct ServerStub {
  String key;
  std::string payload;
  bool hasArg(const char* name) { return std::string(name) == "side" || !key.empty(); }
  String arg(const char* name) { return std::string(name) == "side" ? String("L") : key; }
  void send(int code, const char*, const String& text) { assert(code == 200); payload = text; }
} server;
"""


MASTER_RESPONSE = r"""
static String slaveConfigJson(SideLive& value, uint32_t now) {
  return remainingForceFeed(value, now) ? "on" : "off";
}
"""


MASTER_CASES = r"""
int main() {
  const String start = R"({"side":"L","on":true})";
  const String renew = R"({"side":"L","on":true,"renew":true})";
  const String stop = R"({"side":"L","on":false})";
  replySetForceSerial(start, false);  // old host cannot latch the relay
  assert(Serial.output == "{\"op\":\"set_force_feed\",\"ok\":false}\n");
  replySetForceSerial(start, true);  // old side without a lease handshake
  assert(!remainingForceFeed(liveL, millis()));
  server.key = "88";
  handleConfigGet();
  replySetForceSerial(start, true);
  assert(Serial.output.find("\"op\":\"set_force_feed_lease\",\"ok\":true") != std::string::npos);
  assert(remainingForceFeed(liveL, millis()) == PF_FORCE_MASTER_MS);
  const uint32_t firstHoldId = liveL.forceFeed.id;
  clockMs += 300;
  handleConfigGet();
  assert(server.payload == "on");
  replySetForceSerial(renew, true);
  assert(liveL.forceFeed.id == firstHoldId && liveL.forceFeed.remaining(millis()) == PF_FORCE_MASTER_MS);
  for (int i = 0; i < 4; ++i) { clockMs += 300; handleConfigGet(); }
  assert(server.payload == "off");  // active config link does not keep browser lease alive
  Serial.output.clear();
  replySetForceSerial(renew, true);
  assert(Serial.output == "{\"op\":\"set_force_feed_lease\",\"ok\":false}\n");
  replySetForceSerial(start, true);
  assert(remainingForceFeed(liveL, millis()));
  server.key = "89";  // side reconnects before master lease itself expires
  handleConfigGet();
  assert(server.payload == "off");
  replySetForceSerial(renew, true);
  assert(!remainingForceFeed(liveL, millis()));
  replySetForceSerial(start, true);  // a deliberate new press after reconnect
  assert(remainingForceFeed(liveL, millis()));
  Serial.output.clear();
  replySetForceSerial(stop, false);
  assert(Serial.output == "{\"op\":\"set_force_feed\",\"ok\":true,\"side\":\"L\",\"on\":false}\n");
  assert(!remainingForceFeed(liveL, millis()));

  const String stopL = R"({"side":"L"})";
  const String lockedStart = R"({"locked":true,"rearm":true,"side":"L"})";
  liveL.autoControlSupported = true;
  replyStopFeedSerial(stopL);
  assert(liveL.autoStop && !liveR.autoStop);
  replySetForceSerial(start, true);
  assert(!remainingForceFeed(liveL, millis()));
  replySetFeedLockSerial(R"({"locked":false})");
  assert(liveL.autoStop && !liveL.autoRearm.remaining(millis()));
  Serial.output.clear();
  replySetFeedLockSerial(lockedStart);
  assert(Serial.output == "{\"op\":\"set_feed_lock\",\"ok\":true,\"locked\":true,\"rearm\":true,\"side\":\"L\"}\n");
  assert(gFeedLock && !liveL.autoStop && liveL.autoRearm.remaining(millis()));
  server.key = "90";
  handleConfigGet();
  assert(!liveL.autoRearm.remaining(millis()));  // one-shot never survives new link
  replySetFeedLockSerial(lockedStart);
  assert(liveL.autoRearm.remaining(millis()));
  replyStopFeedSerial(R"({"side":"RL"})");
  assert(gFeedLock && liveL.autoStop && liveR.autoStop && !liveL.autoRearm.remaining(millis()));
}
"""


if __name__ == "__main__":
    unittest.main()
