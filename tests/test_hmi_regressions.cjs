const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

const source = fs.readFileSync(path.join(__dirname, "../static/js/main.js"), "utf8");
function extract(name) {
  const pattern = new RegExp("^  (?:async )?function " + name + "\\(", "m");
  const start = source.search(pattern);
  assert.notEqual(start, -1, name);
  const end = source.indexOf("\n  }", start);
  assert.notEqual(end, -1, name);
  return source.slice(start, end + 4);
}
function load(names, values) {
  return vm.createContext(values), vm.runInContext(names.map(extract).join("\n"), values), values;
}

test("Motion unavailable, stale or malformed cannot confirm lasers off", async function () {
  const btn = { disabled: false };
  const ledR = { classList: { toggle() {} } };
  const ledL = { classList: { toggle() {} } };
  let now = 5000;
  const context = load([
    "setRecoverySensorEl", "validMotionEncoder", "readSensorValue",
    "recoveryLasersClear", "syncRecoveryLaserReading", "pollRecoverySensors",
  ], {
    SENSOR_MAX_AGE_MS: 1500,
    Date: { now: () => now },
    els: {
      recoveryModal: { hidden: false, dataset: { sensorMode: "laser" } },
      recoverySensors: { hidden: false },
      recoverySensorR: ledR,
      recoverySensorL: ledL,
      recoveryActions: { querySelector: () => btn },
    },
    recoveryViewKey: "piezas",
    recoveryPollBusy: false,
    recoveryMotionReading: null,
    readMotionStatus: async () => context.result,
  });
  context.result = {ok: true, sent: false, encoder: { R: null, L: null }};
  await context.pollRecoverySensors();
  assert.equal(ledR.textContent, "Sin lectura");
  assert.equal(ledL.textContent, "Sin lectura");
  assert.equal(btn.disabled, true);

  context.result = {ok: true, sent: true, encoder: { R: {laser: false}, L: {laser: 0} }};
  await context.pollRecoverySensors();
  assert.equal(btn.disabled, true);
  assert.equal(ledL.textContent, "Sin lectura");

  context.result.encoder.L.laser = false;
  await context.pollRecoverySensors();
  assert.equal(btn.disabled, false);
  assert.equal(ledL.textContent, "Apagado");

  now += 1500;
  context.syncRecoveryLaserReading();
  assert.equal(btn.disabled, true);
  assert.equal(ledL.textContent, "Sin lectura");
});

test("late state sample cannot overwrite action result or newer state sample", async function () {
  const replies = [];
  const received = [];
  const reply = (estado) => ({json: async () => ({ok: true, estado})});
  const context = load(["fetchState"], {
    actionStateGeneration: 0,
    requestedStatePoll: 0,
    appliedStatePoll: 0,
    fetch: () => new Promise((resolve) => replies.push(resolve)),
    applyState: (data) => received.push(data.estado),
    pushLocalEvent() {},
  });

  const earlier = context.fetchState();
  // Model applyState's generation bump and committing the POST result.
  context.actionStateGeneration += 1;
  context.applyState({estado: "running"});
  replies.shift()(reply("idle"));
  await earlier;
  assert.deepEqual(received, ["running"]);

  const poll1 = context.fetchState();
  const poll2 = context.fetchState();
  const first = replies.shift();
  replies.shift()(reply("paused"));
  await poll2;
  first(reply("idle"));
  await poll1;
  assert.deepEqual(received, ["running", "paused"]);
});

test("checklist requires each of the four actual, valid sensor readings", function () {
  const context = load(["readSensorValue", "checklistHolguraReady"], {
    SENSOR_MAX_AGE_MS: 1500,
    Date: { now: () => 5000 },
    checklistMotionReading: {at: 5000, encoder: {R: {material: true}, L: {material: true}}},
  });
  const pf = {R: {online: true, sensors: {holgura: true}}, L: {online: true, sensors: {holgura: true}}};
  assert.equal(context.checklistHolguraReady(pf), true);
  for (const side of ["R", "L"]) {
    pf[side].sensors.holgura = false;
    assert.equal(context.checklistHolguraReady(pf), false);
    pf[side].sensors.holgura = true;
    context.checklistMotionReading.encoder[side].material = null;
    assert.equal(context.checklistHolguraReady(pf), false);
    context.checklistMotionReading.encoder[side].material = true;
  }
  pf.L.online = false;
  assert.equal(context.checklistHolguraReady(pf), false);
  pf.L.online = true;
  context.checklistMotionReading.at = 3000;
  assert.equal(context.checklistHolguraReady(pf), false);
});

test("air-test failure clears pending lock and retains visible error", async function () {
  let resolveAction;
  let renders = 0;
  const live = {textContent: ""};
  const btn = { disabled: false };
  const state = {checklist: {paso: 3}};
  const vmData = load(["runChecklistAirTest", "checklistLiveText"], {
    checklistAirPending: false,
    checklistAirError: "",
    checklistViewKey: "air",
    lastChecklistState: state,
    document: { getElementById: () => live },
    sendAction: () => new Promise((resolve) => { resolveAction = resolve; }),
    renderChecklist: () => { renders++; },
  });
  const action = vmData.runChecklistAirTest(btn, {});
  assert.equal(btn.disabled, true);
  assert.equal(vmData.checklistAirPending, true);
  resolveAction({ok: false, error: "Sin conexión"});
  await action;
  assert.equal(vmData.checklistAirPending, false);
  assert.equal(vmData.checklistViewKey, "");
  assert.equal(renders, 1);
  assert.equal(vmData.checklistLiveText(state), "Sin conexión");
});

test("manual release waits for outstanding ON and failed OFF stays unconfirmed", async function () {
  const requests = [];
  const statuses = [];
  let completeOn;
  const context = load(["renewPfManualHold", "releasePfManualHold", "finishPfManualHold"], {
    pfManualHold: null,
    PF_HOLD_RENEW_MS: 250,
    Date,
    document: {hidden: false},
    clearTimeout() {},
    setTimeout: () => assert.fail("Release must not schedule another renewal"),
    setPfManualStatus: (_, status) => statuses.push(status),
    postPfManual: (_side, on) => {
      requests.push(on);
      if (on) return new Promise((resolve) => { completeOn = resolve; });
      return Promise.reject(new Error("No ACK"));
    },
    pushLocalEvent() {},
    setPfHint() {},
  });
  const hold = {
    wanted: true, side: "R", pointerId: 7,
    btn: {isConnected: true, closest: () => null},
  };
  context.pfManualHold = hold;
  const run = context.renewPfManualHold(hold, false);
  context.releasePfManualHold({pointerId: 7});
  assert.deepEqual(requests, [true]);
  completeOn();
  await run;
  assert.deepEqual(requests, [true, false]);
  assert.equal(statuses.at(-1), "unknown");
  assert.equal(context.pfManualHold, null);
});

test("dedicated PC stop targets only prefeeder and requires positive ACK", async function () {
  const calls = [];
  const uiState = [];
  const note = {};
  const events = [];
  let good = false;
  const context = load(["stopPrefeederOnly"], {
    pfStopPending: false,
    els: {btnStopPrefeeder: {}, prefeederStopStatus: note},
    fetch: async (path, command) => {
      calls.push([path, JSON.parse(command.body)]);
      return {ok: good, json: async () => good
        ? ({ok: true, message: "Parada confirmada", state: {estado: "running"}})
        : ({ok: false, error: "Falló el enlace"})};
    },
    releasePfManualHold() {},
    applyState: (state) => uiState.push(state.estado),
    pushLocalEvent: (message, type) => events.push([message, type]),
  });
  await context.stopPrefeederOnly();
  assert.deepEqual(calls[0], ["/api/prefeeder/cmd", {op: "stop_prefeeder"}]);
  assert.deepEqual(uiState, []);
  assert.match(note.textContent, /Sin confirmar/);
  assert.equal(events.at(-1)[1], "error");
  assert.equal(context.els.btnStopPrefeeder.disabled, false);

  good = true;
  await context.stopPrefeederOnly();
  assert.equal(note.textContent, "Parada confirmada");
  assert.deepEqual(uiState, ["running"]);
});

test("prefeeder standby is shown separately, but offline/errors prevail", function () {
  const context = load(["pfPaintBanner"], {});
  const el = {};
  context.pfPaintBanner(el, {online: true, standby: true, state: "idle"});
  assert.match(el.textContent, /Espera|espera/);
  context.pfPaintBanner(el, {online: true, standby: false, state: "idle"});
  assert.equal(el.textContent, "Idle");
  context.pfPaintBanner(el, {online: false, standby: true});
  assert.equal(el.textContent, "Sin enlace");
  context.pfPaintBanner(el, {online: true, standby: true, fault: 1});
  assert.equal(el.textContent, "Error");
});


test("material selector preserves Ambos through absent, old and restored sensor reads", function () {
  const pills = ["R", "L", "LR"].map(value => ({value, disabled: false}));
  const selector = {value: "LR", querySelectorAll: () => pills};
  const cont = {disabled: false};
  const ledR = {classList: {toggle() {}}}, ledL = {classList: {toggle() {}}};
  const mk = (at, r, l) => ({at, encoder: {R: {material: r}, L: {material: l}}});
  const context = load([
    "setRecoverySensorEl", "readSensorValue", "recoveryMaterialAllowed", "syncRecoveryMaterialReading",
  ], {
    SENSOR_MAX_AGE_MS: 1500, Date: {now: () => 5000},
    recoveryMotionReading: mk(5000, true, true),
    recoveryMaterialReadingSince: 4900, recoveryMaterialSubmitting: false,
    els: {
      recoveryModal: {hidden: false, dataset: {sensorMode: "material"}},
      recoverySensorR: ledR, recoverySensorL: ledL,
      recoveryActions: {querySelector: (q) => q.includes("side-select") ? selector : cont},
    },
  });
  assert.equal(context.syncRecoveryMaterialReading(), true);
  for (const [sample, label] of [[mk(5000, true, null), "Sin lectura"],
      [mk(5000, true, false), "Sin Material"], [mk(4899, true, true), "Sin lectura"]]) {
    context.recoveryMotionReading = sample;
    assert.equal(context.syncRecoveryMaterialReading(), false);
    assert.equal(selector.value, "LR");
    assert.equal(pills[2].disabled, true);
    assert.equal(ledL.textContent, label);
    assert.equal(cont.disabled, true);
  }
  context.recoveryMotionReading = mk(5000, true, true);
  assert.equal(context.syncRecoveryMaterialReading(), true);
  assert.equal(selector.value, "LR");
  assert.equal(pills[2].disabled, false);
  assert.equal(cont.disabled, false);
  context.recoveryMaterialSubmitting = true;
  assert.equal(context.syncRecoveryMaterialReading(), false);
});


test("length rectangle follows the selected model color and clears to default", function () {
  const css = new Map();
  const ctx = load(["findModeloInCatalog", "syncPieceColor", "updatePieceVisual"], {
    modelosCatalog: [
      {modelo: "A", longitud_mm: 400, color: "#D64052"},
      {modelo: "B", longitud_mm: 800, color: "#3BA36A"},
      {modelo: "C", longitud_mm: 600, color: "green"},
    ],
    els: {pieceTube: {style: {setProperty: (k, v) => css.set(k, v),
      removeProperty: (k) => css.delete(k)}, classList: {toggle() {}}}},
  });
  ctx.updatePieceVisual({numero_modelo: "A", longitud_modelo_mm: 400});
  assert.equal(css.get("--piece-color"), "#D64052");
  assert.equal(css.get("--piece-scale"), "0.5");
  ctx.updatePieceVisual({numero_modelo: "B", longitud_modelo_mm: 800});
  assert.equal(css.get("--piece-color"), "#3BA36A");
  assert.equal(css.get("--piece-scale"), "1");
  ctx.updatePieceVisual({numero_modelo: "C", longitud_modelo_mm: 600});
  assert.equal(css.has("--piece-color"), false);
  ctx.updatePieceVisual({numero_modelo: "", longitud_modelo_mm: null});
  assert.equal(css.has("--piece-color"), false);
});

test("Detener bypasses pending Start, coalesces repeats and discards the late Start", async function () {
  const calls = [];
  const applied = [];
  const context = load(["sendAction"], {
    kanbanStartBlocked: () => false,
    readKanbanInput: () => 12,
    serverStopEpoch: 4,
    serverProcessSession: "ses-a",
    processActionInFlight: null,
    processStopInFlight: false,
    processStopGeneration: 0,
    refreshProcessGate() {},
    labelForAction: (a) => a,
    PROCESS_ACTIONS: new Set(["start", "stop"]),
    lastProcessAction: null,
    applyState: (x) => applied.push(x.estado),
    fetch: (_url, req) => new Promise((resolve) => calls.push({data: JSON.parse(req.body), resolve})),
    pushLocalEvent() {},
  });
  const start = context.sendAction("proceso", "start");
  const stop = context.sendAction("proceso", "stop");
  await context.sendAction("proceso", "stop");
  await context.sendAction("proceso", "start");
  assert.deepEqual(calls.map((x) => x.data), [
    {block: "proceso", action: "start", expected_cantidad: 12, stop_epoch: 4, process_session: "ses-a"},
    {block: "proceso", action: "stop"},
  ]);
  calls[1].resolve({ok: true, json: async () => ({ok: true, state: {estado: "idle"}})});
  await stop;
  calls[0].resolve({ok: true, json: async () => ({ok: true, state: {estado: "running"}})});
  assert.equal((await start).obsolete, true);
  assert.deepEqual(applied, ["idle"]);
});

test("failed or pending Kanban blocks Start, queued saves use the last confirmed exact value", async function () {
  const writes = [];
  let draft = 20;
  const context = load(["saveCantidad", "kanbanStartBlocked"], {
    kanbanUnconfirmed: true,
    kanbanSaving: false,
    kanbanQueued: null,
    kanbanWriting: null,
    kanbanEditRevision: 1,
    actionStateGeneration: 0,
    processStopGeneration: 0,
    latestProcessState: {cantidad: 10},
    els: {metricCantidad: {}},
    readKanbanInput: () => draft,
    applyState: (state) => { context.latestProcessState = state; context.actionStateGeneration += 1; },
    refreshProcessGate() {},
    setKanbanFeedback() {},
    pushLocalEvent() {},
    fetch: (_url, req) => new Promise((resolve) => writes.push({data: JSON.parse(req.body), resolve})),
  });
  const first = context.saveCantidad(20);
  await context.saveCantidad(20);
  assert.equal(writes.length, 1);
  assert.equal(context.kanbanQueued, null);
  draft = 30;
  context.kanbanEditRevision++;
  context.saveCantidad(30);
  assert.equal(context.kanbanStartBlocked(), true);
  writes[0].resolve({ok: true, json: async () => ({ok: true, state: {cantidad: 20}})});
  await new Promise(setImmediate);
  assert.deepEqual(writes.map((w) => w.data.cantidad), [20, 30]);
  writes[1].resolve({ok: false, json: async () => ({ok: false, error: "Sin enlace"})});
  await first;
  assert.equal(context.kanbanStartBlocked(), true);
  const retry = context.saveCantidad(30);
  writes[2].resolve({ok: true, json: async () => ({ok: true, state: {cantidad: 30}})});
  await retry;
  assert.equal(context.kanbanStartBlocked(), false);
});

test("material side rejects without closing, and updates options again", async function () {
  const ui = {group: {hidden: false}, select: {value: "LR"}};
  let accepted = false;
  let freshReads = 0;
  const context = load(["applyBannerSideSelection"], {
    bannerSideSubmitting: false,
    bannerSideError: "",
    bannerSideReading: {},
    syncBannerSideOptions: () => true,
    bannerSideControls: () => ui,
    setBannerSidePoll() {},
    fetchState() {},
    pollBannerSideReading: () => { freshReads++; },
    sendAction: async () => accepted ? {ok: true} : {ok: false, error: "Falta material derecho"},
  });
  await context.applyBannerSideSelection();
  assert.equal(ui.group.hidden, false);
  assert.equal(context.bannerSideError, "Falta material derecho");
  assert.equal(freshReads, 1);
  accepted = true;
  await context.applyBannerSideSelection();
  assert.equal(ui.group.hidden, true);
});

test("failed inspection restores both choices without closing", async function () {
  const buttons = [
    {disabled: false, isConnected: true, getAttribute: () => "R"},
    {disabled: false, isConnected: true},
  ];
  let open = false;
  const context = load(["submitRecoveryInspection"], {
    recoveryInspectionPending: false,
    latestProcessState: null,
    els: {recoveryActions: {querySelectorAll: () => buttons}},
    sendAction: async function () {
      assert.equal(buttons.every((b) => b.disabled), true);
      return {ok: false};
    },
    openRecoveryModal: () => { open = true; },
    fetchState() {},
  });
  await context.submitRecoveryInspection("inspect_good", buttons[0]);
  assert.equal(buttons.every((b) => !b.disabled), true);
  assert.equal(open, false);
});

test("purga and home respect the current purge phase", function () {
  const purge = {};
  const home = {};
  const context = load(["syncRoutine"], {
    els: {},
    actionButton: (name) => name === "purga" ? purge : home,
    setButtonOn() {},
    renderChecklist() {},
    renderMantenimiento() {},
    lastChecklistState: null,
  });
  context.syncRoutine({estado: "paused", rutina: "purga", rutina_fase: "segura"});
  assert.equal(purge.disabled, true);
  assert.equal(home.disabled, true);
  context.syncRoutine({estado: "paused", rutina: "purga", rutina_fase: "espera"});
  assert.equal(purge.disabled, true);
  assert.equal(home.disabled, false);
});
