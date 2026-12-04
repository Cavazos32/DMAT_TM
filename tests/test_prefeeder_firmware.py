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
        start = sketch.index("static void FeedingMode(uint32_t nowMs) {")
        end = sketch.index("// --- HTTP hacia el maestro.", start)
        production_loop = sketch[start:end]
        self.run_cpp(STUBS + production_loop + CASES)

    def test_master_rejects_legacy_start_and_expired_renewals(self):
        sketch = (FEEDER / "Master" / "Master.ino").read_text(encoding="utf-8")
        link_helpers = sketch[sketch.index("static bool forceLinkFresh("):
                              sketch.index("static SideLive* sideLive(")]
        config = sketch[sketch.index("static void handleConfigGet() {"):
                        sketch.index("static void replySetFeedLockSerial(")]
        commands = sketch[sketch.index("static void printForceReply("):
                          sketch.index("static void replyClearFaultSerial(")]
        self.run_cpp(MASTER_STUBS + link_helpers + MASTER_RESPONSE + config + commands + MASTER_CASES)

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
#include "ForceFeedLease.h"
struct SensorSnapshot { bool holguraOn, tensionOn, cylinderOpen; };
struct FeedParams { float rpm, pullerRpm; };
enum Fault { FAULT_NONE, FAULT_CYLINDER, FAULT_HOLGURA, FAULT_TENSION };
enum Mode { FEED_NONE, FEED_HOLGURA };
static Fault fault = FAULT_NONE;
static Mode feederMode = FEED_NONE;
static bool gClearFaultReq, gEmptyIdle, gJogBtn, gFeedLock, gFeedLockPrev;
static bool feederDemand, pendingTension, remoteHold;
static uint32_t holguraOffSinceMs, holguraOffStoppedSinceMs;
static float feederOut, pullerOut;
static SensorSnapshot snapshot = {true, false, false};
static const int PIN_JOG = 23, INPUT_PULLUP = 0, JOG_ACTIVE_LEVEL = 1;
static const uint32_t JOG_STABLE_MS = 20;
static void pinMode(int, int) {}
static int digitalRead(int) { return 0; }
static const SensorSnapshot& SensorMonitor(uint32_t) { return snapshot; }
static FeedParams paramsNow() { return {80, 50}; }
static void FeedMotor(float rpm) { feederOut = rpm; }
static void MotorPuller(float rpm) { pullerOut = rpm; }
static bool remoteForceFeedActive() { return remoteHold; }
static void stopFeederDemand() { feederDemand = false; feederMode = FEED_NONE; }
static void applyFeedOutputs(const FeedParams& p) {
  FeedMotor(feederDemand && fault == FAULT_NONE ? p.rpm : 0);
  MotorPuller(feederDemand && fault == FAULT_NONE ? p.pullerRpm : 0);
}
static void enterFault(Fault value) {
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
static void beginHolguraFeed(const SensorSnapshot&) { feederMode = FEED_HOLGURA; }
static void serviceHolguraFeed(uint32_t, const SensorSnapshot&, const FeedParams&) {}
static void serviceHolguraEmptyIdle(uint32_t, const SensorSnapshot&) {}
static void serviceHolguraWatchdog(uint32_t, const SensorSnapshot&) {}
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
  assert(!gFeedLock);
  remoteHold = true;
  FeedingMode(26);
  assert(feederOut == 80 && pullerOut == 50);
  remoteHold = false;
  FeedingMode(28);
  assert(!feederDemand && feederOut == 0 && pullerOut == 0);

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
#include <string>
#include "ForceFeedLease.h"
#define F(value) value

struct String : std::string {
  using std::string::string;
  char charAt(unsigned index) const { return index < size() ? (*this)[index] : '\0'; }
};
struct SideLive {
  ForceFeedLease forceFeed;
  uint32_t forceLinkId = 0, forceLinkAt = 0;
};
static SideLive liveL, liveR;
static bool wifiUp = true;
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
}
"""


if __name__ == "__main__":
    unittest.main()
