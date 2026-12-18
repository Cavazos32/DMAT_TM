(function () {
  const STORAGE_EVENTS = "dmat_events_panel";
  const STORAGE_THEME = "dmat_theme";
  const STORAGE_MODEL = "dmat_modelo";
  const STORAGE_PLC_BLOWER_MS = "dmat_plc_blower_ms";
  const PARAMS_PASSWORD = "R&D26";
  const ACTUATOR_STAGE_ORDER = ["feeder", "lmguide", "home", "ready"];
  const LINK_COM_ERROR_CODES = {
    E010: 1,
    E017: 1,
    E018: 1,
    E019: 1,
    E040: 1,
    E041: 1,
    E042: 1,
    E043: 1,
    E070: 1,
    E071: 1,
    E072: 1,
    E090: 1,
    E091: 1,
    E092: 1,
    E094: 1,
    E097: 1,
  };
  const MATERIALISTA_CODES = {
    E053: 1,
    E054: 1,
    E055: 1,
  };

  const els = {
    statusBanner: document.getElementById("statusBanner"),
    statusBannerLabel: document.getElementById("statusBannerLabel"),
    statusBannerDetail: document.getElementById("statusBannerDetail"),
    progressPct: document.getElementById("progressPct"),
    progressFill: document.getElementById("progressFill"),
    selectModelo: document.getElementById("selectModelo"),
    modelCombo: document.getElementById("modelCombo"),
    modelComboList: document.getElementById("modelComboList"),
    metricModeloDesc: document.getElementById("metricModeloDesc"),
    metricLongitud: document.getElementById("metricLongitud"),
    metricTolerancia: document.getElementById("metricTolerancia"),
    metricCantidad: document.getElementById("metricCantidad"),
    metricCantidadKey: document.getElementById("metricCantidadKey"),
    metricLongitudInput: document.getElementById("metricLongitudInput"),
    fieldLongitudEdit: document.getElementById("fieldLongitudEdit"),
    metricCutCompR: document.getElementById("metricCutCompR"),
    metricCutCompL: document.getElementById("metricCutCompL"),
    btnActualizarOrden: document.getElementById("btnActualizarOrden"),
    ordenStatus: document.getElementById("ordenStatus"),
    btnModeProduccion: document.getElementById("btnModeProduccion"),
    btnModeDevelop: document.getElementById("btnModeDevelop"),
    pieceTube: document.getElementById("pieceTube"),
    metricTiempoCiclo: document.getElementById("metricTiempoCiclo"),
    metricProdHora: document.getElementById("metricProdHora"),
    metricProdMinuto: document.getElementById("metricProdMinuto"),
    metricPiezasProducidas: document.getElementById("metricPiezasProducidas"),
    metricPiezasTotal: document.getElementById("metricPiezasTotal"),
    metricTiempoEstimado: document.getElementById("metricTiempoEstimado"),
    metricTiempoCorriendo: document.getElementById("metricTiempoCorriendo"),
    eventsPanel: document.getElementById("eventsPanel"),
    eventsLog: document.getElementById("eventsLog"),
    btnClearEvents: document.getElementById("btnClearEvents"),
    selectMotionPort: document.getElementById("selectMotionPort"),
    selectPlcPort: document.getElementById("selectPlcPort"),
    selectAndonPort: document.getElementById("selectAndonPort"),
    selectPrefeederPort: document.getElementById("selectPrefeederPort"),
    btnRefreshPorts: document.getElementById("btnRefreshPorts"),
    btnTestAllPorts: document.getElementById("btnTestAllPorts"),
    btnMotionTest: document.getElementById("btnMotionTest"),
    btnPlcTest: document.getElementById("btnPlcTest"),
    btnAndonTest: document.getElementById("btnAndonTest"),
    btnPrefeederTest: document.getElementById("btnPrefeederTest"),
    serialMotionStatus: document.getElementById("serialMotionStatus"),
    serialPlcStatus: document.getElementById("serialPlcStatus"),
    serialAndonStatus: document.getElementById("serialAndonStatus"),
    serialPrefeederStatus: document.getElementById("serialPrefeederStatus"),
    serialMotionBadge: document.getElementById("serialMotionBadge"),
    serialPlcBadge: document.getElementById("serialPlcBadge"),
    serialAndonBadge: document.getElementById("serialAndonBadge"),
    serialPrefeederBadge: document.getElementById("serialPrefeederBadge"),
    btnStopPrefeeder: document.getElementById("btnStopPrefeeder"),
    prefeederTuneForm: document.getElementById("prefeederTuneForm"),
    prefeederTuneReload: document.getElementById("prefeederTuneReload"),
    prefeederStatusRefresh: document.getElementById("prefeederStatusRefresh"),
    prefeederEsp32Hint: document.getElementById("prefeederEsp32Hint"),
    pfBanL: document.getElementById("pfBanL"),
    pfBanR: document.getElementById("pfBanR"),
    toggleEventsPanel: document.getElementById("toggleEventsPanel"),
    settingsModal: document.getElementById("settingsModal"),
    parametrosModal: document.getElementById("parametrosModal"),
    btnAppSettings: document.getElementById("btnAppSettings"),
    settingsModalClose: document.getElementById("settingsModalClose"),
    parametrosModalClose: document.getElementById("parametrosModalClose"),
    parametrosModalBack: document.getElementById("parametrosModalBack"),
    themeToggle: document.getElementById("themeToggle"),
    motionTuneForm: document.getElementById("motionTuneForm"),
    motionTuneReload: document.getElementById("motionTuneReload"),
    motionStatusRefresh: document.getElementById("motionStatusRefresh"),
    motionEsp32Hint: document.getElementById("motionEsp32Hint"),
    plcManualForm: document.getElementById("plcManualForm"),
    plcEsp32Hint: document.getElementById("plcEsp32Hint"),
    plcBlowerMs: document.getElementById("plcBlowerMs"),
    plcGraceNote: document.getElementById("plcGraceNote"),
    settingsTabs: document.querySelectorAll(".modal-tab[data-tab]"),
    settingsTabPanels: document.querySelectorAll("[data-tab-panel]"),
    cycleStepsList: document.getElementById("cycleStepsList"),
    cycleParamsForm: document.getElementById("cycleParamsForm"),
    calibracionParamsForm: document.getElementById("calibracionParamsForm"),
    cycleStepStart: document.getElementById("cycleStepStart"),
    cycleStepNext: document.getElementById("cycleStepNext"),
    cycleStepStop: document.getElementById("cycleStepStop"),
    cycleStepTestHint: document.getElementById("cycleStepTestHint"),
    statusBannerActions: document.getElementById("statusBannerActions"),
    statusBannerClose: document.getElementById("statusBannerClose"),
    charolaModal: document.getElementById("charolaModal"),
    charolaModalClose: document.getElementById("charolaModalClose"),
    charolaModalDetail: document.getElementById("charolaModalDetail"),
    charolaListoInput: document.getElementById("charolaListoInput"),
    charolaContinuar: document.getElementById("charolaContinuar"),
    checklistModal: document.getElementById("checklistModal"),
    checklistModalClose: document.getElementById("checklistModalClose"),
    checklistBody: document.getElementById("checklistBody"),
    grossModal: document.getElementById("grossModal"),
    grossModalClose: document.getElementById("grossModalClose"),
    grossLogView: document.getElementById("grossLogView"),
    grossRefreshBtn: document.getElementById("grossRefreshBtn"),
    mantenimientoModal: document.getElementById("mantenimientoModal"),
    mantenimientoModalBack: document.getElementById("mantenimientoModalBack"),
    mantenimientoModalClose: document.getElementById("mantenimientoModalClose"),
    developModal: document.getElementById("developModal"),
    developModalBack: document.getElementById("developModalBack"),
    developModalClose: document.getElementById("developModalClose"),
    mantBody: document.getElementById("mantBody"),
    empleadoModal: document.getElementById("empleadoModal"),
    empleadoModalClose: document.getElementById("empleadoModalClose"),
    empleadoInput: document.getElementById("empleadoInput"),
    empleadoConfirm: document.getElementById("empleadoConfirm"),
    paramsPasswordModal: document.getElementById("paramsPasswordModal"),
    paramsPasswordModalClose: document.getElementById("paramsPasswordModalClose"),
    paramsPasswordInput: document.getElementById("paramsPasswordInput"),
    paramsPasswordConfirm: document.getElementById("paramsPasswordConfirm"),
    paramsPasswordError: document.getElementById("paramsPasswordError"),
    parametrosModalTitle: document.getElementById("parametrosModalTitle"),
    btnOpenRecovery: document.getElementById("btnOpenRecovery"),
    actuatorsStrip: document.getElementById("actuatorsStrip"),
    actuatorsStatusLabel: document.getElementById("actuatorsStatusLabel"),
    btnInitActuators: document.getElementById("btnInitActuators"),
    recoveryModal: document.getElementById("recoveryModal"),
    recoveryModalClose: document.getElementById("recoveryModalClose"),
    recoveryModalTitle: document.getElementById("recoveryModalTitle"),
    recoveryStepLabel: document.getElementById("recoveryStepLabel"),
    recoverySkipLink: document.getElementById("recoverySkipLink"),
    recoveryLead: document.getElementById("recoveryLead"),
    recoveryErrorBox: document.getElementById("recoveryErrorBox"),
    recoveryCode: document.getElementById("recoveryCode"),
    recoveryErrorDesc: document.getElementById("recoveryErrorDesc"),
    recoveryText: document.getElementById("recoveryText"),
    recoverySensors: document.getElementById("recoverySensors"),
    recoverySensorR: document.getElementById("recoverySensorR"),
    recoverySensorL: document.getElementById("recoverySensorL"),
    recoveryHolguraSlot: document.getElementById("recoveryHolguraSlot"),
    recoveryActions: document.getElementById("recoveryActions"),
  };

  let eventsEnabled = false;
  let pendingProdLog = [];
  let eventsRev = -1;
  let clearingLog = false;
  let parametrosCalibOnly = false;
  let paramsPasswordWait = null;
  let lastProcessAction = null;
  let modelosCatalog = [];
  const PIECE_COLOR_HEX = {
    BLACK: "#343C49",
    GRAY: "#627985",
    GREY: "#627985",
    WHITE: "#E8E5DC",
    GREEN: "#3BA36A",
    BROWN: "#AF704C",
    CYAN: "#4CBADC",
    PURPLE: "#8D6CC0",
    BLUE: "#3558A8",
    RED: "#D64052",
    YELLOW: "#E7B53D",
    ORANGE: "#fb8c00",
    PINK: "#ec407a",
    CLEAR: "#cfd8dc",
    NATURAL: "#d7ccc8",
    SILVER: "#b0bec5",
  };
  let ordenRefreshing = false;
  let ordenRefreshSeq = 0;
  let modeSwitching = false;
  let lengthSaving = false;
  let lengthUnconfirmed = false;
  let syncingModelSelect = false;
  let cycleParamsDirty = false;
  let motionTuneDirty = false;
  let prefeederDirty = { L: false, R: false };
  let motionStepsPerMm = 770 / 45;
  let motionPuuSign = -1;
  let motionMmRes = 0.1;
  let motionFeedShaftIncPerRev = 10000;
  let motionEncPollTimer = null;
  let motionEncPollBusy = false;
  let motionCommandInFlight = false;
  let statePollTimer = null;
  let latestProcessState = null;
  let serverStopEpoch = null;
  let serverProcessSession = null;
  const retiredProcessSessions = new Set();
  let kanbanUnconfirmed = false;
  let kanbanSaving = false;
  let kanbanSaveRun = null;
  let kanbanQueued = null;
  let kanbanWriting = null;
  let kanbanEditRevision = 0;
  let processActionInFlight = null;
  let processStopInFlight = false;
  let processStopGeneration = 0;
  const uiActionBusy = Object.create(null);
  let purgeActionBusy = false;
  let empleadoConfirmBusy = false;
  let bannerSideReading = null;
  let bannerSideTimer = null;
  let bannerSidePollBusy = false;
  let bannerSideSubmitting = false;
  let bannerSideError = "";
  let purgeLaserPollTimer = null;
  let purgeLaserPollBusy = false;
  let purgeLaserReading = null;
  let purgeLaserSides = "LR";
  let recoveryInspectionPending = false;
  /** @type {{ op: string, side: string, label: string } | null} */
  let recoveryInspectConfirm = null;
  let actionStateGeneration = 0;
  let requestedStatePoll = 0;
  let appliedStatePoll = 0;
  let stateFetchInFlight = null;
  let checklistLoadRetryTimer = null;
  let recoveryHelperChoice = "";
  const SENSOR_MAX_AGE_MS = 1500;
  let motionStatusRequest = null;
  let checklistMotionReading = null;
  let recoveryMotionReading = null;
  let checklistAirPending = false;
  let checklistAirError = "";
  let cycleStepsCatalog = [];
  let plcPollTimer = null;
  let lastPlcOutputs = null;
  let lastPrefeederStatus = null;
  let lastMotionSnap = { lm_homed: null, encoder: null };
  let pfPollTimer = null;
  const PF_HOLD_SELECTOR = "[data-pf-hold], [data-check-pf-hold]";
  const PF_HOLD_RENEW_MS = 250;
  let pfManualHold = null;
  let pfStopPending = false;
  const pfManualStatus = { R: "", L: "" };
  let checklistViewKey = "";
  let lastChecklistState = null;
  let mantViewKey = "";
  let mantResetSide = "";
  let empleadoWait = null;
  let recoveryPollTimer = null;
  let recoveryPollBusy = false;
  let recoveryViewKey = "";
  let recoveryWantOpen = false;
  let recoveryAutoKey = "";
  let recoveryMaterialChoice = "";
  let recoveryMaterialSubmitting = false;
  let recoveryMaterialReadingSince = 0;
  let bannerOpenTarget = "recovery";
  let lastBannerErrorCode = "";
  let charolaWantOpen = false;
  let charolaAutoOpened = false;
  let charolaSubmitting = false;

  const PLC_OUTPUTS = [
    ["holder", "holder"],
    ["encoder", "encoder"],
    ["cutter_r", "cutter_r"],
    ["cutter_l", "cutter_l"],
    ["gripper", "gripper"],
  ];

  const PLC_FAULTS = [
    ["plcFaultHolder", "fault_holder"],
    ["plcFaultEncoder", "fault_encoder"],
    ["plcFaultCutter", "fault_cutter"],
    ["plcFaultGripper", "fault_gripper"],
  ];

  const PROCESS_ACTIONS = new Set([
    "start",
    "step_start",
    "step_next",
    "resume",
    "pause",
    "stop",
    "reset",
  ]);

  const bannerClassByEstado = {
    idle: "status-banner--idle",
    running: "status-banner--running",
    paused: "status-banner--paused",
    stopped: "status-banner--stopped",
    error: "status-banner--error",
    materialista: "status-banner--materialista",
    manual: "status-banner--manual",
    warning: "status-banner--warning",
    done: "status-banner--done",
  };

  function formatTime(date) {
    return date.toLocaleTimeString("es-MX", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  }

  function formatSeconds(total) {
    if (total == null || !Number.isFinite(Number(total)) || Number(total) < 0) {
      return "—";
    }
    const n = Number(total);
    const s = Math.floor(n);
    if (s >= 3600) {
      const h = Math.floor(s / 3600);
      const m = Math.floor((s % 3600) / 60);
      return h + " h " + String(m).padStart(2, "0") + " min";
    }
    const m = Math.floor(s / 60);
    const r = s % 60;
    if (m > 0) {
      return m + " min " + String(r).padStart(2, "0") + " s";
    }
    return n.toFixed(1) + " s";
  }

  function piecesPerCycle(state) {
    const sidesEl = document.querySelector("[data-cycle-param='feed_sides']");
    const raw = String(
      (state && (state.lote_lados || state.feed_sides)) ||
        (sidesEl ? sidesEl.value : "") ||
        ""
    )
      .trim()
      .toUpperCase()
      .replace(/\s+/g, "")
      .replace(/\+/g, "");
    if (raw === "LR" || raw === "RL" || raw === "BOTH" || raw === "AMBOS") {
      return 2;
    }
    return 1;
  }

  function formatProdRate(cycleS, perSeconds, pcsPerCycle) {
    const t = Number(cycleS);
    if (!Number.isFinite(t) || t <= 0) return "—";
    const pcs = Math.max(1, Number(pcsPerCycle) || 1);
    const rate = perSeconds / (t / pcs);
    if (!Number.isFinite(rate) || rate <= 0) return "—";
    const digits = rate >= 100 ? 0 : rate >= 10 ? 1 : 2;
    return rate.toFixed(digits) + " pza";
  }

  function formatPiezasCount(n) {
    const v = Number(n);
    if (!Number.isFinite(v) || v < 0) return "—";
    return String(Math.floor(v));
  }

  function formatMm(value) {
    if (value == null) return "—";
    return Number(value).toFixed(2);
  }

  function setCantidadInput(n, locked) {
    if (!els.metricCantidad) return;
    const asOutput = !!locked;
    els.metricCantidad.disabled = asOutput;
    els.metricCantidad.readOnly = asOutput;
    els.metricCantidad.classList.toggle("is-readonly", asOutput);
    if (els.metricCantidadKey) {
      if (currentAppMode() === "develop") {
        els.metricCantidadKey.textContent = "Kanban (trial)";
        els.metricCantidad.setAttribute(
          "aria-label",
          asOutput ? "Kanban trial" : "Kanban trial: piezas objetivo del lote"
        );
      } else {
        els.metricCantidadKey.textContent = "Cantidad (orden)";
        els.metricCantidad.setAttribute("aria-label", "Cantidad de la orden");
      }
    }
    if (document.activeElement === els.metricCantidad || kanbanUnconfirmed || kanbanSaving) return;
    const v = parseInt(n, 10);
    els.metricCantidad.value = Number.isFinite(v) && v > 0 ? String(v) : "1";
  }

  function currentAppMode(state) {
    const src = state || latestProcessState || {};
    if (src.app_mode === "develop" || (src.orden && src.orden.mode === "develop")) {
      return "develop";
    }
    return "produccion";
  }

  function syncModeButtons(state) {
    const mode = currentAppMode(state);
    const busyLot = !!(state && (state.ciclo_en_curso || state.lote_activo));
    const loteTerminado = !!(state && state.lote_terminado);
    const modeBlocked = modeSwitching || busyLot || ordenRefreshing || loteTerminado;
    [els.btnModeProduccion, els.btnModeDevelop].forEach(function (btn) {
      if (!btn) return;
      const active = btn.dataset.mode === mode;
      btn.classList.toggle("is-active", active);
      btn.disabled = modeBlocked;
      btn.title = busyLot
        ? "No se cambia el modo con un lote en curso"
        : ordenRefreshing
          ? "Espera a que termine la consulta de la orden"
          : loteTerminado
            ? "Espera a que termine el aviso de lote terminado"
            : "";
    });
  }

  function syncLengthInput(state) {
    const develop = currentAppMode(state) === "develop";
    const busyLot = !!(state && (state.ciclo_en_curso || state.lote_activo || state.charola_llena));
    if (els.fieldLongitudEdit) {
      els.fieldLongitudEdit.hidden = false;
    }
    if (!els.metricLongitudInput) return;
    const editable = develop && !busyLot && !lengthSaving;
    els.metricLongitudInput.disabled = !editable;
    els.metricLongitudInput.readOnly = !editable;
    els.metricLongitudInput.classList.toggle("is-readonly", !editable);
    if (
      document.activeElement === els.metricLongitudInput ||
      lengthUnconfirmed ||
      lengthSaving
    ) {
      return;
    }
    const len = Number(state && state.longitud_modelo_mm);
    els.metricLongitudInput.value =
      Number.isFinite(len) && len > 0 ? String(len) : "";
  }

  function syncOrdenStatus(state) {
    const orden = (state && state.orden) || {};
    const status = String(orden.status || "sin_orden");
    const label = String(orden.label || "Sin orden");
    if (
      status === "sin_orden" ||
      !String(orden.item || "").trim()
    ) {
      try {
        localStorage.removeItem(STORAGE_MODEL);
      } catch (e) {
      }
    }
    if (els.ordenStatus) {
      if (ordenRefreshing || orden.consultando) {
        els.ordenStatus.dataset.status = "consultando";
        els.ordenStatus.textContent = "Consultando…";
        els.ordenStatus.title = "";
      } else {
        els.ordenStatus.dataset.status = status;
        els.ordenStatus.textContent = label;
        els.ordenStatus.title = status === "error"
          ? String(orden.error || "Error")
          : status === "develop"
            ? "Modo develop: cantidad y longitud editables"
            : (orden.updated_at ? ("Actualizada " + orden.updated_at) : "");
      }
    }
    const develop = currentAppMode(state) === "develop";
    if (els.selectModelo) {
      els.selectModelo.readOnly = true;
      els.selectModelo.classList.add("is-readonly");
      els.selectModelo.title = develop
        ? "Modelo trial (develop)"
        : "Modelo de la orden de trabajo";
      els.selectModelo.setAttribute("aria-label", "Número de modelo");
    }
    if (els.btnActualizarOrden) {
      const busyLot = !!(state && (state.ciclo_en_curso || state.lote_activo || state.charola_llena));
      const loteTerminado = !!(state && state.lote_terminado);
      els.btnActualizarOrden.disabled =
        ordenRefreshing || busyLot || develop || loteTerminado || !!orden.consultando;
      els.btnActualizarOrden.title = develop
        ? "Disponible solo en modo Producción"
        : loteTerminado
          ? "Espera a que termine el aviso de lote terminado"
          : "";
    }
    syncModeButtons(state);
    syncLengthInput(state);
  }

  async function setAppMode(mode) {
    if (modeSwitching || ordenRefreshing) return;
    const want = mode === "develop" ? "develop" : "produccion";
    if (currentAppMode() === want) {
      syncModeButtons(latestProcessState);
      return;
    }
    modeSwitching = true;
    syncModeButtons(latestProcessState);
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const abortTimer = controller
      ? setTimeout(function () { controller.abort(); }, 10000)
      : null;
    try {
      const res = await fetch("/api/modo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: want }),
        signal: controller ? controller.signal : undefined,
      });
      const data = await res.json().catch(function () { return {}; });
      if (data.state) applyState(data.state, "modo");
      else await fetchState();
      if (!data.ok) {
        pushLocalEvent(data.error || "No se pudo cambiar el modo.", "error");
      } else {
        pushLocalEvent(want === "develop"
          ? "Modo Develop: modelo trial editable."
          : "Modo Producción. Usa Actualizar orden si necesitas la API.");
      }
    } catch (err) {
      const aborted = !!(err && (err.name === "AbortError" || err.code === 20));
      pushLocalEvent(
        aborted ? "Timeout al cambiar el modo." : "Error al cambiar el modo.",
        "error"
      );
      try { await fetchState(); } catch (e) { /* ignore */ }
    } finally {
      if (abortTimer) clearTimeout(abortTimer);
      modeSwitching = false;
      syncModeButtons(latestProcessState);
    }
  }

  async function saveLongitudInput() {
    if (!els.metricLongitudInput || els.metricLongitudInput.disabled) return;
    const raw = String(els.metricLongitudInput.value || "").trim();
    const n = Number(raw);
    if (!Number.isFinite(n) || n <= 0) {
      els.metricLongitudInput.setAttribute("aria-invalid", "true");
      els.metricLongitudInput.title = "Longitud inválida";
      return;
    }
    lengthSaving = true;
    lengthUnconfirmed = true;
    els.metricLongitudInput.disabled = true;
    try {
      const res = await fetch("/api/longitud", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ longitud_mm: n }),
      });
      const data = await res.json().catch(function () { return {}; });
      if (data.state) applyState(data.state, "longitud");
      if (!data.ok) {
        lengthUnconfirmed = true;
        els.metricLongitudInput.setAttribute("aria-invalid", "true");
        els.metricLongitudInput.title = data.error || "No se pudo guardar";
        pushLocalEvent(data.error || "No se pudo guardar la longitud.", "error");
      } else {
        lengthUnconfirmed = false;
        els.metricLongitudInput.removeAttribute("aria-invalid");
        els.metricLongitudInput.title = "";
      }
    } catch (err) {
      lengthUnconfirmed = true;
      pushLocalEvent("Error al guardar la longitud.", "error");
    } finally {
      lengthSaving = false;
      if (latestProcessState) syncLengthInput(latestProcessState);
    }
  }

  async function refreshWorkOrder() {
    if (ordenRefreshing || modeSwitching) return;
    if (latestProcessState && latestProcessState.lote_terminado) return;
    const seq = ++ordenRefreshSeq;
    ordenRefreshing = true;
    if (els.btnActualizarOrden) els.btnActualizarOrden.disabled = true;
    if (els.ordenStatus) {
      els.ordenStatus.dataset.status = "consultando";
      els.ordenStatus.textContent = "Consultando…";
      els.ordenStatus.title = "";
    }
    if (latestProcessState) {
      syncModeButtons(latestProcessState);
      syncProcessControls(latestProcessState);
    }
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const abortTimer = controller
      ? setTimeout(function () { controller.abort(); }, 15000)
      : null;
    try {
      const res = await fetch("/api/orden/actualizar", {
        method: "POST",
        signal: controller ? controller.signal : undefined,
      });
      const data = await res.json().catch(function () { return {}; });
      if (seq !== ordenRefreshSeq) return;
      if (data.state) applyState(data.state, "orden");
      else {
        const fresh = await fetchState();
        if (seq !== ordenRefreshSeq) return;
        if (!fresh && latestProcessState) syncOrdenStatus(latestProcessState);
      }
      if (!data.ok) {
        pushLocalEvent(data.error || "No se pudo actualizar la orden.", "error");
      } else {
        const status = data.orden && data.orden.status;
        const label = (data.orden && data.orden.label) ||
          (status === "sin_orden" ? "Sin orden" : "Orden actualizada");
        pushLocalEvent(label + ".");
      }
    } catch (err) {
      if (seq !== ordenRefreshSeq) return;
      const aborted = !!(err && (err.name === "AbortError" || err.code === 20));
      if (els.ordenStatus) {
        els.ordenStatus.dataset.status = "error";
        els.ordenStatus.textContent = "Error";
        els.ordenStatus.title = aborted ? "Timeout sin respuesta" : "Sin respuesta de la orden";
      }
      pushLocalEvent(
        aborted
          ? "Timeout al consultar la orden de trabajo."
          : "Error al consultar la orden de trabajo.",
        "error"
      );
      try { await fetchState(); } catch (e) { /* ignore */ }
    } finally {
      if (abortTimer) clearTimeout(abortTimer);
      if (seq === ordenRefreshSeq) {
        ordenRefreshing = false;
        if (latestProcessState) {
          syncOrdenStatus(latestProcessState);
          syncProcessControls(latestProcessState);
        } else if (els.btnActualizarOrden) {
          els.btnActualizarOrden.disabled = false;
        }
      }
    }
  }

  function readKanbanInput() {
    if (!els.metricCantidad) return null;
    const raw = String(els.metricCantidad.value).trim();
    const n = Number(raw);
    return /^\d+$/.test(raw) && Number.isSafeInteger(n) && n >= 1 ? n : null;
  }

  function kanbanStartBlocked() {
    return kanbanSaving || kanbanUnconfirmed ||
      (!!els.metricCantidad && readKanbanInput() === null);
  }

  function refreshProcessGate() {
    if (!latestProcessState) return;
    syncProcessControls(latestProcessState);
    syncCycleStepTestControls(latestProcessState);
  }

  function setKanbanFeedback(message) {
    if (els.metricCantidad) {
      els.metricCantidad.title = message || "";
      els.metricCantidad.setAttribute("aria-invalid", message ? "true" : "false");
    }
  }

  async function saveCantidad(n) {
    if ([kanbanWriting, kanbanQueued].some(function (entry) {
      return entry && entry.revision === kanbanEditRevision && entry.cantidad === n;
    })) return kanbanSaveRun;
    kanbanQueued = { cantidad: n, revision: kanbanEditRevision };
    kanbanUnconfirmed = true;
    if (kanbanSaving) return kanbanSaveRun;
    kanbanSaving = true;
    let saveDone;
    kanbanSaveRun = new Promise(function (resolve) { saveDone = resolve; });
    refreshProcessGate();
    try {
      while (kanbanQueued) {
        const request = kanbanQueued;
        kanbanQueued = null;
        kanbanWriting = request;
        const generation = processStopGeneration;
        const stateGeneration = actionStateGeneration;
        try {
          const res = await fetch("/api/cantidad", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              cantidad: request.cantidad,
              modelo: (els.selectModelo && els.selectModelo.value) || "",
            }),
          });
          const data = await res.json();
          if (!res.ok || !data || data.ok !== true || !data.state ||
              Number(data.state.cantidad) !== request.cantidad) {
            throw new Error((data && data.error) || "No se confirmó el Kanban.");
          }
          const mid = String(
            (data.state && data.state.numero_modelo) ||
              (els.selectModelo && els.selectModelo.value) ||
              ""
          ).trim();
          if (mid && typeof findModeloInCatalog === "function") {
            const hit = findModeloInCatalog(mid);
            if (hit) hit.qty = request.cantidad;
          }
          const stale = generation !== processStopGeneration || stateGeneration !== actionStateGeneration;
          if (!stale) applyState(data.state);
          if (request.revision === kanbanEditRevision && !kanbanQueued &&
              readKanbanInput() === request.cantidad) {
            if (stale) await fetchState();
            kanbanUnconfirmed = !latestProcessState ||
              Number(latestProcessState.cantidad) !== request.cantidad ||
              request.revision !== kanbanEditRevision ||
              readKanbanInput() !== request.cantidad;
            setKanbanFeedback(kanbanUnconfirmed ? "Confirma de nuevo el Kanban con Enter." : "");
          }
        } catch (err) {
          kanbanUnconfirmed = true;
          if (request.revision === kanbanEditRevision && !kanbanQueued) {
            const msg = err.message || "Sin conexión al guardar el Kanban.";
            setKanbanFeedback(msg + " Pulsa Enter para reintentar.");
            pushLocalEvent(msg, "error");
          }
        }
      }
    } finally {
      kanbanWriting = null;
      kanbanSaving = false;
      refreshProcessGate();
      saveDone();
    }
  }

  function submitKanbanInput() {
    const n = readKanbanInput();
    if (n === null) {
      kanbanUnconfirmed = true;
      const msg = "El Kanban tiene que ser un entero de 1 o más.";
      setKanbanFeedback(msg);
      pushLocalEvent(msg, "error");
      refreshProcessGate();
      return;
    }
    if (!kanbanUnconfirmed && latestProcessState && Number(latestProcessState.cantidad) === n) return;
    saveCantidad(n);
  }

  function formatCycleMm(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "";
    return n.toFixed(2);
  }

  function setCutCompOutput(el, mm) {
    if (!el) return;
    const n = Number(mm);
    el.textContent = Number.isFinite(n) ? n.toFixed(2) : "0.00";
  }

  function syncUiFromPersistedState(state) {
    if (!state) return;
    const modelo = state.numero_modelo || "";
    const ordenStatus = String((state.orden && state.orden.status) || "sin_orden");
    if (modelo && ordenStatus !== "sin_orden" && ordenStatus !== "error") {
      try {
        localStorage.setItem(STORAGE_MODEL, modelo);
      } catch (e) {
      }
      syncModelSelect(modelo);
    } else {
      try {
        localStorage.removeItem(STORAGE_MODEL);
      } catch (e) {
      }
      syncModelSelect("");
    }
    syncModeloDesc(state);
  }

  function findModeloInCatalog(modeloId) {
    const mid = String(modeloId || "").trim();
    if (!mid) return null;
    for (let i = 0; i < modelosCatalog.length; i++) {
      if (modelosCatalog[i].modelo === mid) return modelosCatalog[i];
    }
    return null;
  }

  function syncModeloDesc(stateOrModelo) {
    if (!els.metricModeloDesc) return;
    let desc = "";
    if (stateOrModelo && typeof stateOrModelo === "object") {
      desc = String(stateOrModelo.modelo_desc || "").trim();
      if (!desc) {
        const hit = findModeloInCatalog(stateOrModelo.numero_modelo);
        desc = hit && hit.desc ? String(hit.desc).trim() : "";
      }
    } else {
      const hit = findModeloInCatalog(stateOrModelo);
      desc = hit && hit.desc ? String(hit.desc).trim() : "";
    }
    els.metricModeloDesc.textContent = desc || "";
    els.metricModeloDesc.title = desc || "";
    els.metricModeloDesc.hidden = !desc;
  }

  function resolvePieceColorHex(token) {
    if (typeof token !== "string") return "";
    const raw = token.trim();
    if (!raw) return "";
    if (/^#[0-9a-f]{6}$/i.test(raw)) return raw.toUpperCase();
    const named = PIECE_COLOR_HEX[raw.toUpperCase()];
    return named || "";
  }

  function ingestPieceColorCatalog(colores) {
    if (!Array.isArray(colores) || !colores.length) return;
    colores.forEach(function (row) {
      const name = String((row && row.name) || "").trim().toUpperCase();
      const hex = resolvePieceColorHex((row && row.hex) || PIECE_COLOR_HEX[name] || "");
      if (name && hex) PIECE_COLOR_HEX[name] = hex;
    });
  }

  function applyPieceColorHex(hex) {
    if (!els.pieceTube) return;
    if (hex) els.pieceTube.style.setProperty("--piece-color", hex);
    else els.pieceTube.style.removeProperty("--piece-color");
  }

  function syncPieceColor(modeloId, colorOverride) {
    if (!els.pieceTube) return;
    let hex = resolvePieceColorHex(colorOverride);
    if (!hex) {
      const model = findModeloInCatalog(modeloId);
      if (model) {
        hex = resolvePieceColorHex(model.color_hex || model.color);
      }
    }
    applyPieceColorHex(hex);
  }

  function updatePieceVisual(state) {
    if (!els.pieceTube) return;
    const colorName = state && state.modelo_color;
    const colorHex = state && state.modelo_color_hex;
    if (colorName || colorHex) {
      applyPieceColorHex(resolvePieceColorHex(colorHex || colorName));
    } else {
      syncPieceColor(state && state.numero_modelo, "");
    }
    const len = Number(state && state.longitud_modelo_mm);
    const hasLen = Number.isFinite(len) && len > 0;
    let scale = 0.45;
    if (hasLen) {
      let maxLen = len;
      modelosCatalog.forEach(function (item) {
        const n = Number(item.longitud_mm);
        if (Number.isFinite(n) && n > maxLen) maxLen = n;
      });
      scale = Math.max(0.3, Math.min(1, len / Math.max(maxLen, 1)));
    }
    els.pieceTube.style.setProperty("--piece-scale", String(scale));
    els.pieceTube.classList.toggle("is-empty", !hasLen);
  }

  async function maybeRestoreModelFromLocal() {
    if (currentAppMode(latestProcessState) !== "develop") return;
    let saved = "";
    try {
      saved = localStorage.getItem(STORAGE_MODEL) || "";
    } catch (e) {
    }
    if (!saved) return;
    if (els.selectModelo && String(els.selectModelo.value || "").trim()) return;
    if (findModeloInCatalog(saved)) {
      await selectModelo(saved, true);
    }
  }

  function setEventsPanelVisible(visible) {
    eventsEnabled = visible;
    els.eventsPanel.hidden = !visible;
    els.toggleEventsPanel.checked = visible;
    try {
      localStorage.setItem(STORAGE_EVENTS, visible ? "1" : "0");
    } catch (e) {
    }
    if (visible) {
      renderProdLog(pendingProdLog);
    }
  }

  function getTheme() {
    const t = document.documentElement.getAttribute("data-theme");
    return t === "light" ? "light" : "dark";
  }

  function applyTheme(theme) {
    const next = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem(STORAGE_THEME, next);
    } catch (e) {
    }
    if (els.themeToggle) {
      els.themeToggle.setAttribute(
        "aria-label",
        next === "dark" ? "Activar modo claro" : "Activar modo oscuro"
      );
    }
  }

  function toggleTheme() {
    applyTheme(getTheme() === "dark" ? "light" : "dark");
  }

  function loadThemePreference() {
    try {
      const saved = localStorage.getItem(STORAGE_THEME);
      if (saved === "light" || saved === "dark") {
        applyTheme(saved);
        return;
      }
    } catch (e) {
    }
    applyTheme("light");
  }

  function loadEventsPreference() {
    let on = false;
    try {
      on = localStorage.getItem(STORAGE_EVENTS) === "1";
    } catch (e) {
      on = false;
    }
    setEventsPanelVisible(on);
  }

  function applyState(state, source) {
    if (!state) return;
    const processSession = typeof state.process_session === "string" ? state.process_session : "";
    if (processSession && processSession !== serverProcessSession) {
      if (retiredProcessSessions.has(processSession)) return;
      if (serverProcessSession) retiredProcessSessions.add(serverProcessSession);
      serverProcessSession = processSession;
      serverStopEpoch = null;
    }
    if (Number.isSafeInteger(state.stop_epoch) && state.stop_epoch >= 0) {
      if (serverStopEpoch != null && state.stop_epoch < serverStopEpoch) return;
      serverStopEpoch = state.stop_epoch;
    }
    if (source !== "poll") actionStateGeneration += 1;
    latestProcessState = state;

    if (!cycleParamsDirty && state.feed_sides) {
      const sidesSel = document.querySelector("[data-cycle-param='feed_sides']");
      if (sidesSel && document.activeElement !== sidesSel) {
        const want = String(state.feed_sides).trim().toUpperCase();
        if (sidesSel.value !== want) sidesSel.value = want;
      }
    }

    syncAndonCallButtons(state);

    const estado = state.estado || "idle";
    let bannerEstado = estado;
    const recNow = state.recovery || {};
    const recoveryErrorActive = !!recNow.active;
    const helperPurgeUi =
      String(state.rutina || "") === "purga" &&
      recoveryErrorActive &&
      String(recNow.step || "") !== "purga";
    const checklistPending = checklistBlocksStart(state);
    const checklistBanner =
      checklistPending &&
      !recoveryErrorActive &&
      estado !== "error" &&
      !state.rutina &&
      !state.rutina_manos &&
      !state.ciclo_en_curso &&
      !state.lote_activo &&
      (estado === "idle" || !estado);
    const loteTerminado = !!state.lote_terminado;
    const materialista =
      (recoveryErrorActive || estado === "error") && isMaterialistaState(state);
    if (state.rutina_manos) bannerEstado = "stopped";
    else if (state.rutina) bannerEstado = "manual";
    else if (materialista) bannerEstado = "materialista";
    else if (recoveryErrorActive || estado === "error") bannerEstado = "error";
    else if (loteTerminado) bannerEstado = "done";
    else if (checklistBanner) bannerEstado = "warning";
    els.statusBanner.className =
      "status-banner status-banner--full " +
      (bannerClassByEstado[bannerEstado] || bannerClassByEstado.idle);
    const showErrorLine =
      (recoveryErrorActive || estado === "error") && !helperPurgeUi;
    if (showErrorLine && materialista) {
      els.statusBannerLabel.textContent = "Materialista";
    } else if (showErrorLine) {
      const errCode = recNow.code || state.ciclo_error || "";
      const errMsg = recNow.mensaje || state.mensaje || "";
      const parsed = parseRecoveryError(errCode, errMsg);
      els.statusBannerLabel.textContent = formatErrorStandard(parsed, errCode);
    } else if (loteTerminado) {
      els.statusBannerLabel.textContent = "Lote terminado";
    } else if (checklistBanner) {
      els.statusBannerLabel.textContent = "Revisión de arranque pendiente";
    } else {
      els.statusBannerLabel.textContent = state.estado_label || "En espera";
    }
    if (els.statusBannerDetail) {
      const recoveryUi =
        recoveryErrorActive || estado === "error" || !!state.post_error_purga;
      const handsWarn =
        !!state.rutina_manos && !showErrorLine && !recoveryUi;
      let detail = "";
      if (handsWarn) {
        detail = "NO INTRODUCIR MANOS";
      } else if (showErrorLine && materialista) {
        const matCode = recNow.code || state.ciclo_error || "";
        detail = formatErrorStandard(
          parseRecoveryError(matCode, recNow.mensaje || state.mensaje || ""),
          matCode
        );
      } else if (!recoveryUi && checklistBanner) {
        detail = "Completa la revisión para poder iniciar el ciclo.";
      } else if (!recoveryUi && state.sin_material) {
        detail = "Sin material";
      } else if (
        recoveryUi &&
        state.mensaje &&
        recNow.mensaje &&
        String(state.mensaje) !== String(recNow.mensaje)
      ) {
        detail = String(state.mensaje);
      } else if (recoveryUi && state.mensaje && !recNow.mensaje) {
        detail = String(state.mensaje);
      } else if (!recoveryUi && resumeHintReady(state)) {
        detail = resumeHintText(state);
      }
      els.statusBannerDetail.textContent = detail;
      els.statusBannerDetail.classList.toggle(
        "is-warn",
        handsWarn || (!!state.sin_material && !loteTerminado)
      );
      els.statusBannerDetail.classList.toggle(
        "is-resume-hint",
        !handsWarn && !recoveryUi && resumeHintReady(state)
      );
    }
    const lowMatEl = document.getElementById("statusBannerLowMat");
    if (lowMatEl) {
      const recoveryUi =
        recoveryErrorActive || estado === "error" || !!state.post_error_purga;
      const catchup = String(state.catchup_side || "").toUpperCase();
      const side =
        catchup === "L" || catchup === "R"
          ? catchup
          : String(state.single_side_active || "").toUpperCase() === "L"
            ? "L"
            : String(state.single_side_active || "").toUpperCase() === "R"
              ? "R"
              : "";
      const showLow =
        !recoveryUi &&
        !!side &&
        !state.sin_material &&
        (!!state.catchup_side ||
          !!state.poco_material ||
          !!state.lote_activo ||
          !!state.ciclo_en_curso);
      lowMatEl.hidden = !showLow;
      if (catchup === "L" || catchup === "R") {
        lowMatEl.textContent =
          state.catchup_notice ||
          "Reponiendo lado " + catchup + " para empatar con " +
            (catchup === "R" ? "L" : "R");
      } else {
        lowMatEl.textContent = side
          ? "Producción con un solo lado · " + side + " activo"
          : "Trabajando con poco material";
      }
    }

    const pct = Math.min(100, Math.max(0, Number(state.progreso_pct) || 0));
    els.progressPct.textContent = Math.round(pct) + " %";
    els.progressFill.style.width = pct + "%";

    syncModelSelect(state.numero_modelo || "");
    syncModeloDesc(state);
    els.metricLongitud.textContent = formatMm(state.longitud_modelo_mm);
    if (els.metricTolerancia) {
      els.metricTolerancia.textContent = "±3";
    }
    const develop = currentAppMode(state) === "develop";
    setCantidadInput(
      state.cantidad,
      !develop ||
        !!state.ciclo_en_curso ||
        !!state.charola_llena ||
        !!state.lote_activo
    );
    syncOrdenStatus(state);
    setCutCompOutput(els.metricCutCompR, state.cut_comp_r_mm);
    setCutCompOutput(els.metricCutCompL, state.cut_comp_l_mm);
    updatePieceVisual(state);
    if (els.metricTiempoCiclo) {
      els.metricTiempoCiclo.textContent = formatSeconds(state.tiempo_ciclo_s);
    }
    const pcsCycle = piecesPerCycle(state);
    if (els.metricProdHora) {
      els.metricProdHora.textContent = formatProdRate(
        state.tiempo_ciclo_s,
        3600,
        pcsCycle
      );
    }
    if (els.metricProdMinuto) {
      els.metricProdMinuto.textContent = formatProdRate(
        state.tiempo_ciclo_s,
        60,
        pcsCycle
      );
    }
    if (els.metricPiezasProducidas) {
      els.metricPiezasProducidas.textContent = formatPiezasCount(
        state.piezas_producidas
      );
    }
    if (els.metricPiezasTotal) {
      const totalPiezas =
        state.piezas_total != null ? state.piezas_total : state.cantidad;
      els.metricPiezasTotal.textContent = formatPiezasCount(totalPiezas);
    }
    els.metricTiempoEstimado.textContent = formatSeconds(state.tiempo_estimado_s);
    els.metricTiempoCorriendo.textContent = formatSeconds(state.tiempo_corriendo_s);

    applyServerEvents(state, estado);

    syncProcessControls(state);
    syncCycleStepTestControls(state);
    if (state.plc_outputs && state.plc_outputs.known) {
      lastPlcOutputs = {
        known: true,
        holder: state.plc_outputs.holder === true,
        encoder: state.plc_outputs.encoder === true,
        gripper: state.plc_outputs.gripper === true,
        cutter_r: state.plc_outputs.cutter_r === true,
        cutter_l: state.plc_outputs.cutter_l === true,
      };
    }
    syncRoutine(state);
    if (typeof syncCalFeederBusy === "function") syncCalFeederBusy(state);
    syncRecovery(state);
    if (lastPlcOutputs) syncPlcHolderEncoderButton(lastPlcOutputs);
    syncChecklistBanner(state);
    renderCycleSteps(
      state.ciclo_paso_id || "",
      state.ciclo_paso_indice,
      state.ciclo_paralelo_id || ""
    );
    const pfCom = !!(state.prefeeder && state.prefeeder.com);
    applyActuatorsStatus(state.actuators);
    const actuatorsBusy =
      !!(state.actuators && state.actuators.state === "initializing");
    const checklistOpen = !!(els.checklistModal && !els.checklistModal.hidden);
    const checklistPaso = Number((state.checklist || {}).paso) || 0;
    const checklistPendingLoad =
      checklistOpen && (!lastChecklistState || !els.checklistBody || !els.checklistBody.childNodes.length);
    const checklistNeedsPoll =
      checklistOpen &&
      (checklistPendingLoad ||
        (!(state.checklist || {}).ok &&
          (checklistPaso === 2 ||
            checklistPaso === 3 ||
            checklistPaso === 5 ||
            actuatorsBusy)));
    setStatePoll(
      estado === "running" ||
        estado === "paused" ||
        estado === "error" ||
        !!state.ciclo_en_curso ||
        !!state.lote_activo ||
        !!state.rutina ||
        pfCom ||
        actuatorsBusy ||
        checklistNeedsPoll
    );
  }

  function mapActuatorStageKey(state, stageRaw) {
    const st = String(state || "offline").toLowerCase();
    if (st === "online") return "ready";
    if (st !== "initializing") return "";
    const stage = String(stageRaw || "").trim().toLowerCase();
    if (!stage) return "feeder";
    if (stage.indexOf("feeder") >= 0) return "feeder";
    if (stage.indexOf("lm") >= 0 && stage.indexOf("home") < 0) return "lmguide";
    if (stage.indexOf("home") >= 0) return "home";
    if (stage.indexOf("ready") >= 0 || stage.indexOf("listo") >= 0) return "ready";
    return "feeder";
  }

  function actuatorStageLabel(stageKey) {
    if (stageKey === "feeder") return "Feeder";
    if (stageKey === "lmguide") return "LM Guide";
    if (stageKey === "home") return "Home";
    if (stageKey === "ready") return "Listo";
    return "Offline";
  }

  function resolveActuatorsMode(actuators) {
    const act = actuators || {};
    const state = String(act.state || "offline").toLowerCase();
    let mode = "offline";
    let stageKey = "";
    if (state === "online") {
      mode = "online";
      stageKey = "ready";
    } else if (state === "initializing") {
      mode = "initializing";
      stageKey = mapActuatorStageKey(state, String(act.stage || "").trim());
    }
    return { mode: mode, stageKey: stageKey };
  }

  function paintActuatorStageList(root, mode, stageKey) {
    if (!root) return;
    const activeIdx = ACTUATOR_STAGE_ORDER.indexOf(stageKey);
    root.querySelectorAll("[data-stage]").forEach(function (el) {
      const key = el.getAttribute("data-stage");
      const idx = ACTUATOR_STAGE_ORDER.indexOf(key);
      el.classList.toggle(
        "is-active",
        mode === "initializing" && key === stageKey
      );
      el.classList.toggle(
        "is-done",
        mode === "online" || (activeIdx >= 0 && idx >= 0 && idx < activeIdx)
      );
    });
  }

  function applyActuatorsStatus(actuators) {
    const strip = els.actuatorsStrip;
    const label = els.actuatorsStatusLabel;
    const btn = els.btnInitActuators;
    const resolved = resolveActuatorsMode(actuators);
    const mode = resolved.mode;
    const stageKey = resolved.stageKey;
    const text =
      mode === "online"
        ? "Listo"
        : mode === "initializing"
          ? actuatorStageLabel(stageKey)
          : "Offline";
    if (strip && label) {
      strip.setAttribute("data-actuators-state", mode);
      strip.setAttribute("data-actuators-stage", stageKey);
      label.textContent = text;
      paintActuatorStageList(strip, mode, stageKey);
      if (btn) {
        btn.disabled = mode === "initializing";
        btn.title =
          mode === "initializing"
            ? "Inicialización en curso: " + text + "."
            : mode === "online"
              ? "Actuadores listos. Puedes volver a inicializar si hace falta."
              : "Inicializa feeder CAN y LM Guide (home).";
      }
    }
    syncChecklistInitStages(actuators, (lastChecklistState || {}).checklist);
  }

  function renderCycleSteps(activeId, activeIndex, parallelId) {
    if (!els.cycleStepsList) return;
    els.cycleStepsList.innerHTML = "";
    const steps = cycleStepsCatalog.length ? cycleStepsCatalog : [];
    steps.forEach(function (step, idx) {
      const li = document.createElement("li");
      li.className = "cycle-steps__item";
      li.dataset.stepId = step.id;
      if (step.id === activeId) {
        li.classList.add("is-active");
      }
      if (parallelId && step.id === parallelId) {
        li.classList.add("is-parallel");
        li.title = "Siguiente ciclo, en paralelo";
      }
      if (activeIndex != null && idx < activeIndex) {
        li.classList.add("is-done");
      }
      const idSpan = document.createElement("span");
      idSpan.className = "cycle-steps__id";
      idSpan.textContent = "Paso " + step.id;
      const labelSpan = document.createElement("span");
      labelSpan.className = "cycle-steps__label";
      labelSpan.textContent = step.label;
      const actorSpan = document.createElement("span");
      actorSpan.className = "cycle-steps__actor";
      actorSpan.textContent = step.actor;
      li.appendChild(idSpan);
      li.appendChild(labelSpan);
      li.appendChild(actorSpan);
      els.cycleStepsList.appendChild(li);
    });
  }

  function cycleParamInputs(root) {
    const scope = root || els.parametrosModal || document;
    return scope.querySelectorAll("[data-cycle-param]");
  }

  function applyCycleParamValue(input, val) {
    if (input.type === "checkbox") {
      input.checked = !!val && val !== 0 && val !== "0" && val !== "false";
      return;
    }
    if (val == null || val === "") {
      input.value = "";
      return;
    }
    const key = input.dataset.cycleParam || "";
    if (key.indexOf("_mm") >= 0 || key.indexOf("per_mm") >= 0) {
      input.value = formatCycleMm(val);
      return;
    }
    input.value = String(val);
  }

  function fillCycleParamsForm(params) {
    if (!params) return;
    if (cycleParamsDirty) return;
    const active = document.activeElement;
    const editing = !!(
      active &&
      ((els.cycleParamsForm && els.cycleParamsForm.contains(active)) ||
        (els.calibracionParamsForm && els.calibracionParamsForm.contains(active)))
    );
    if (editing) return;
    cycleParamInputs().forEach(function (input) {
      applyCycleParamValue(input, params[input.dataset.cycleParam]);
    });
  }

  async function loadCycleConfig() {
    try {
      const res = await fetch("/api/cycle");
      const data = await res.json();
      if (!data.ok) return;
      cycleStepsCatalog = data.steps || [];
      fillCycleParamsForm(data.params);
      if (data.state) applyState(data.state);
      else renderCycleSteps("", 0);
    } catch (err) {
      pushLocalEvent("No se pudo cargar la secuencia de ciclo.", "error");
    }
  }

  function collectCycleParamValues(root) {
    const params = {};
    cycleParamInputs(root).forEach(function (input) {
      const key = input.dataset.cycleParam;
      if (!key) return;
      if (input.type === "checkbox") {
        params[key] = !!input.checked;
        return;
      }
      const raw = input.value.trim();
      if (raw === "") {
        params[key] = null;
        return;
      }
      if (key === "feed_sides") {
        params[key] = raw.toUpperCase();
      } else if (key.indexOf("_mm") >= 0 || key.indexOf("per_mm") >= 0) {
        params[key] = parseFloat(raw);
      } else {
        params[key] = parseInt(raw, 10);
      }
    });
    return params;
  }

  async function postCycleParams(params, opts) {
    const options = opts || {};
    const quiet = !!options.quiet;
    const fromCal = !!options.fromCal;
    try {
      const res = await fetch("/api/cycle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ params: params }),
      });
      const data = await res.json();
      if (!data.ok) {
        pushLocalEvent(
          data.error ||
            (fromCal
              ? "No se guardaron las compensaciones."
              : "No se guardaron parámetros de ciclo."),
          "error"
        );
        return data;
      }
      cycleParamsDirty = false;
      if (data.params) {
        cycleParamInputs().forEach(function (input) {
          applyCycleParamValue(input, data.params[input.dataset.cycleParam]);
        });
      }
      if (data.state) applyState(data.state);
      if (data.tray_error) {
        pushLocalEvent(data.tray_error, "error");
      } else if (data.warn) {
        pushLocalEvent(data.warn, "warn");
      } else if (!quiet) {
        pushLocalEvent(
          fromCal ? "Compensaciones guardadas." : "Parámetros de ciclo guardados."
        );
      }
      return data;
    } catch (err) {
      pushLocalEvent(
        fromCal
          ? "Sin conexión al guardar compensaciones."
          : "Sin conexión al guardar ciclo.",
        "error"
      );
      return { ok: false, error: "Sin conexión al guardar ciclo." };
    }
  }

  async function saveCycleParams(ev) {
    if (ev) ev.preventDefault();
    const form =
      (ev && ev.target && ev.target.tagName === "FORM" && ev.target) ||
      els.cycleParamsForm;
    if (!form) return { ok: false, error: "Sin formulario de ciclo." };
    const fromCal = form === els.calibracionParamsForm;
    return await postCycleParams(collectCycleParamValues(form), { fromCal: fromCal });
  }

  /** Lo visible en UI es lo que corre: si hay cambios sin guardar, se aplican antes de mover. */
  async function flushCycleParamsIfDirty() {
    if (!cycleParamsDirty) return { ok: true };
    return await postCycleParams(collectCycleParamValues(), { quiet: true });
  }

  function setStatePoll(on) {
    if (statePollTimer) {
      window.clearInterval(statePollTimer);
      statePollTimer = null;
    }
    if (!on) return;
    statePollTimer = window.setInterval(fetchState, 400);
  }

  function getProcessPanel() {
    return document.querySelector('[data-block="proceso"]');
  }

  function resumeHintReady(state) {
    if (!state) return false;
    const estado = state.estado || "idle";
    const rec = state.recovery || {};
    if (estado !== "paused") return false;
    if (!(state.ciclo_en_curso || state.lote_activo)) return false;
    if (estado === "error" || state.ciclo_error) return false;
    if (rec.active || state.post_error_purga) return false;
    if (state.rutina) return false;
    if (state.charola_llena) return false;
    if (state.sin_material) return false;
    if (state.lote_terminado) return false;
    if (state.ciclo_paso_a_paso) return false;
    return true;
  }

  function resumeHintText(state) {
    const ready = "Listo para continuar. Pulsa Reanudar.";
    const msg = String((state && state.mensaje) || "").trim();
    if (!msg) return ready;
    if (/reanudar/i.test(msg)) return msg;
    return msg + " " + ready;
  }

  function setToggleLabel(btn, on) {
    if (!btn) return;
    if (btn.getAttribute("data-motion-op") === "lmguide_servo") {
      btn.textContent = on ? "Encendido" : "Apagado";
      return;
    }
    if (btn.getAttribute("data-motion-op") === "feeder_servo") {
      btn.textContent = on ? "Enable" : "Disable";
      return;
    }
    if (btn.hasAttribute("data-plc-op")) {
      if (
        btn.getAttribute("data-plc-name") === "holder_encoder" &&
        btn.hasAttribute("data-plc-keep-label")
      ) {
        btn.textContent = on ? "Liberar tubo" : "Bloquear tubo";
        btn.title = on
          ? "Bloqueados ahora — pulsa para liberar"
          : "Liberados ahora — pulsa para bloquear";
        return;
      }
      if (btn.hasAttribute("data-plc-keep-label")) return;
      btn.textContent = on ? "Encendido" : "Apagado";
    }
  }

  function plcHolderEncoderButton() {
    return document.querySelector(
      '#statusBannerActions [data-plc-name="holder_encoder"]'
    );
  }

  function recoveryHolderEncoderButton() {
    return (
      els.recoveryActions &&
      els.recoveryActions.querySelector('[data-recovery="helper_liberar"]')
    );
  }

  function plcHolderEncoderEngaged(status) {
    if (!status) return null;
    if (status.known === false) return null;
    const holderOn = status.holder === true;
    const encoderOn = status.encoder === true;
    const holderOff = status.holder === false;
    const encoderOff = status.encoder === false;
    if (holderOn || encoderOn) return true;
    if (holderOff && encoderOff) return false;
    return null;
  }

  function motionCuttersButton() {
    return document.querySelector(
      '#motionTuneForm [data-plc-name="cutters"]'
    );
  }

  function syncMotionCuttersButton(status) {
    const btn = motionCuttersButton();
    if (!btn || !status) return;
    if (
      typeof status.cutter_r !== "boolean" ||
      typeof status.cutter_l !== "boolean"
    ) {
      return;
    }
    setPlcPressed(btn, status.cutter_r && status.cutter_l);
  }

  function syncPlcHolderEncoderButton(status) {
    const engaged = plcHolderEncoderEngaged(status);
    if (engaged === null) return;
    const btn = plcHolderEncoderButton();
    if (btn && btn.dataset.plcBusy !== "1") setPlcPressed(btn, engaged);
    const recLib = recoveryHolderEncoderButton();
    if (recLib && recLib.dataset.plcBusy !== "1") setPlcPressed(recLib, engaged);
  }

  function setRecoverySensorEl(el, on, mode) {
    if (!el) return;
    const material = mode === "material";
    el.textContent = on === null ? "Sin lectura" : material
      ? on
        ? "Con material"
        : "Sin Material"
      : on
        ? "Encendido"
        : "Apagado";
    el.classList.toggle("is-on", on === true);
    el.classList.toggle("is-off", on === false);
  }

  function isLinkComError(code) {
    const c = String(code || "")
      .trim()
      .toUpperCase();
    return !!LINK_COM_ERROR_CODES[c];
  }

  function isMaterialistaState(state) {
    const rec = state.recovery || {};
    const code = String(state.ciclo_error || "").trim().toUpperCase();
    if (code) return !!MATERIALISTA_CODES[code];
    return !!rec.active && rec.kind === "material";
  }

  function stripLinkComSolution(desc) {
    return String(desc || "")
      .replace(/\s*Elígelo en Parámetros[^.]*\.?/gi, "")
      .replace(/\s*Revisa el puerto en Parámetros[^.]*\.?/gi, "")
      .replace(/\s*Revisa el cable, la placa[^.]*\.?/gi, "")
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  function stripErrorInstructions(desc) {
    return String(desc || "")
      .replace(/\s*Abre el aviso para continuar\.?/gi, "")
      .replace(/\s*Abre Purga para continuar\.?/gi, "")
      .replace(/\s*Recuperación de unión requerida\.?/gi, "")
      .replace(/\s*Recuperación de material requerida\.?/gi, "")
      .replace(/\s*\(usa Iniciar o revisa fallas\)\.?/gi, "")
      .replace(/\s*\(revisar drive o bus\)\.?/gi, "")
      .replace(/\s{2,}/g, " ")
      .replace(/\s+\./g, ".")
      .trim();
  }

  function parseRecoveryError(code, mensaje) {
    const raw = String(mensaje || "").trim();
    const fallbackCode = String(code || "").trim();
    const items = [];
    const re = /(?:Error\s+)?([A-Z]?\d+)\s+([^:]+):\s*/gi;
    const starts = [];
    let m;
    while ((m = re.exec(raw)) !== null) {
      starts.push({
        index: m.index,
        end: m.index + m[0].length,
        code: m[1],
        module: String(m[2] || "").trim(),
      });
    }
    if (starts.length) {
      for (let i = 0; i < starts.length; i++) {
        const cur = starts[i];
        const next = starts[i + 1];
        let desc = raw.slice(cur.end, next ? next.index : raw.length).trim();
        desc = desc.replace(/\s·\s*$/, "").trim();
        items.push({ code: cur.code, module: cur.module, desc: desc });
      }
    } else if (raw) {
      items.push({ code: fallbackCode, module: "", desc: raw });
    }

    const primary = items[0] || {
      code: fallbackCode,
      module: "",
      desc: "La máquina se detuvo.",
    };
    if (fallbackCode && !primary.code) primary.code = fallbackCode;

    const uniqueDescs = [];
    items.forEach(function (it) {
      if (it.desc && uniqueDescs.indexOf(it.desc) < 0) uniqueDescs.push(it.desc);
    });

    const desc =
      uniqueDescs.length > 1
        ? uniqueDescs.join(" ")
        : uniqueDescs[0] || primary.desc || "La máquina se detuvo.";

    return {
      code: primary.code || fallbackCode,
      module: primary.module,
      header: formatErrorStandard(
        {
          code: primary.code || fallbackCode,
          module: primary.module,
          desc: desc,
          items: items.length ? items : null,
        },
        fallbackCode
      ),
      desc: desc,
      items: items,
    };
  }

  function formatErrorStandard(parsed, fallbackCode) {
    function one(it) {
      const code = String((it && it.code) || fallbackCode || "").trim() || "E000";
      const moduleName = String((it && it.module) || "").trim() || "Main";
      let desc = String((it && it.desc) || "").trim();
      if (!desc) desc = "La máquina se detuvo.";
      desc = desc.replace(/^(?:Error\s+)?[A-Z]?\d+\s+[^:]+:\s*/i, "").trim() || desc;
      if (isLinkComError(code)) {
        desc = stripLinkComSolution(desc) || desc;
      }
      desc = stripErrorInstructions(desc) || desc;
      return code + " " + moduleName + ": " + desc;
    }
    const items = parsed && parsed.items && parsed.items.length ? parsed.items : null;
    if (items && items.length > 1) {
      const lines = [];
      items.forEach(function (it) {
        const line = one(it);
        if (lines.indexOf(line) >= 0) return;
        lines.push(line);
      });
      return lines.join(" · ");
    }
    return one({
      code: parsed && parsed.code,
      module: parsed && parsed.module,
      desc: parsed && parsed.desc,
    });
  }

  function openBannerTarget() {
    if (bannerOpenTarget === "checklist") {
      openChecklist();
      return;
    }
    if (bannerOpenTarget === "conexion" || isLinkComError(lastBannerErrorCode)) {
      closeRecoveryModal();
      openParametros("conexion");
      return;
    }
    openRecoveryModal();
  }

  function checklistBlocksStart(state) {
    return !!(state && state.checklist && !state.checklist.ok);
  }

  function syncChecklistBanner(state) {
    if (!els.btnOpenRecovery) return;
    const rec = state.recovery || {};
    const recoveryOwns =
      !!rec.active ||
      state.estado === "error" ||
      !!state.ciclo_error ||
      !!state.post_error_purga;
    if (recoveryOwns) return;
    if (!checklistBlocksStart(state)) {
      if (bannerOpenTarget === "checklist") {
        els.btnOpenRecovery.hidden = true;
        els.btnOpenRecovery.disabled = true;
        bannerOpenTarget = "recovery";
      }
      return;
    }
    const idleLike =
      (state.estado || "idle") === "idle" &&
      !state.ciclo_en_curso &&
      !state.lote_activo &&
      !state.rutina &&
      !state.rutina_manos;
    if (!idleLike) return;
    bannerOpenTarget = "checklist";
    els.btnOpenRecovery.hidden = false;
    els.btnOpenRecovery.disabled = false;
    els.btnOpenRecovery.textContent = "Abrir revisión";
  }

  function setRecoveryPoll(on) {
    if (on) {
      if (recoveryPollTimer) return;
      pollRecoverySensors();
      recoveryPollTimer = setInterval(pollRecoverySensors, 500);
      return;
    }
    if (recoveryPollTimer) {
      clearInterval(recoveryPollTimer);
      recoveryPollTimer = null;
    }
    recoveryMotionReading = null;
  }

  function readMotionStatus() {
    if (motionStatusRequest) return motionStatusRequest;
    const controller = new AbortController();
    const requestedAt = Date.now();
    const timeout = setTimeout(function () { controller.abort(); }, 2200);
    motionStatusRequest = fetch("/api/motion/status", { signal: controller.signal })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) { return data && Object.assign({}, data, { requestedAt: requestedAt }); })
      .catch(function () { return null; })
      .finally(function () {
        clearTimeout(timeout);
        motionStatusRequest = null;
      });
    return motionStatusRequest;
  }

  function validMotionEncoder(data) {
    return data && data.ok === true && data.sent === true && data.encoder
      ? { at: Number.isFinite(data.requestedAt) ? data.requestedAt : Date.now(), encoder: data.encoder }
      : null;
  }

  function readSensorValue(reading, side, key) {
    if (!reading || Date.now() - reading.at >= SENSOR_MAX_AGE_MS) return null;
    const block = reading.encoder[side];
    return block && typeof block[key] === "boolean" ? block[key] : null;
  }

  function recoveryLasersClear() {
    return readSensorValue(recoveryMotionReading, "R", "laser") === false &&
      readSensorValue(recoveryMotionReading, "L", "laser") === false;
  }

  async function pollRecoverySensors() {
    if (!els.recoveryModal || els.recoveryModal.hidden) return;
    const currentMode = String(els.recoveryModal.dataset.sensorMode || "");
    if (currentMode === "laser") syncRecoveryLaserReading();
    if (currentMode === "material") syncRecoveryMaterialReading();
    syncRecoveryStepLabel();
    if (recoveryPollBusy) return;
    recoveryPollBusy = true;
    try {
      const mode = String(els.recoveryModal.dataset.sensorMode || "");
      if (mode === "holgura") {
        await pollPrefeeder();
      } else if (mode === "laser" || mode === "material") {
        const viewKey = recoveryViewKey;
        const data = await readMotionStatus();
        if (els.recoveryModal.hidden ||
            els.recoveryModal.dataset.sensorMode !== mode ||
            viewKey !== recoveryViewKey) return;
        recoveryMotionReading = validMotionEncoder(data);
        if (mode === "laser") syncRecoveryLaserReading();
        if (mode === "material") syncRecoveryMaterialReading();
        syncRecoveryStepLabel();
      }
    } catch (e) {
    } finally {
      recoveryPollBusy = false;
    }
  }

  function recoveryMaterialAllowed(choice, right, left) {
    if (choice === "R") return right === true;
    if (choice === "L") return left === true;
    return choice === "LR" && right === true && left === true;
  }

  function syncRecoveryStepLabel() {
    const modal = els.recoveryModal;
    if (!modal || modal.hidden || !els.recoveryStepLabel) return;
    const kind = String(modal.dataset.recoveryKind || "");
    const step = String(modal.dataset.recoveryStep || "");
    const meta = recoveryStepMeta(kind, step);
    if (!meta) return;
    els.recoveryStepLabel.hidden = false;
    els.recoveryStepLabel.textContent = meta;
    const row = els.recoveryStepLabel.closest(".recovery-step-row");
    if (row) row.hidden = false;
  }

  function syncRecoveryMaterialReading() {
    const modal = els.recoveryModal;
    if (!modal || modal.hidden || modal.dataset.sensorMode !== "material") return false;
    const valid = recoveryMotionReading && recoveryMotionReading.at >= recoveryMaterialReadingSince
      ? recoveryMotionReading : null;
    const right = readSensorValue(valid, "R", "material");
    const left = readSensorValue(valid, "L", "material");
    setRecoverySensorEl(els.recoverySensorR, right, "material");
    setRecoverySensorEl(els.recoverySensorL, left, "material");
    const actions = els.recoveryActions;
    if (!actions) return false;
    const cont = actions.querySelector('[data-recovery="material_continue"]');
    const busy = modal.dataset.recoveryBusy === "1" || recoveryMaterialSubmitting;
    const sides = recoveryMaterialChoiceNow();
    const lasersOk = recoveryLasersClear();
    const ok =
      !busy &&
      modal.dataset.grippersOpened === "1" &&
      (sides === "R" || sides === "L" || sides === "LR") &&
      lasersOk;
    if (cont) cont.disabled = !ok;
    syncRecoveryStepLabel();
    return ok;
  }

  function syncRecoveryLaserReading() {
    const modal = els.recoveryModal;
    if (!modal || modal.hidden || modal.dataset.sensorMode !== "laser" ||
        !els.recoverySensors || els.recoverySensors.hidden) return;
    setRecoverySensorEl(els.recoverySensorR, readSensorValue(recoveryMotionReading, "R", "laser"), "laser");
    setRecoverySensorEl(els.recoverySensorL, readSensorValue(recoveryMotionReading, "L", "laser"), "laser");
    const clear = recoveryLasersClear();
    const btn = els.recoveryActions && els.recoveryActions.querySelector('[data-recovery="piezas"]');
    if (btn) {
      btn.disabled = modal.dataset.recoveryBusy === "1" ||
        modal.dataset.enError === "1" || !clear;
    }
    const liberarCont =
      els.recoveryActions &&
      els.recoveryActions.querySelector('[data-recovery="liberar_continue"]');
    if (liberarCont) {
      liberarCont.disabled =
        modal.dataset.recoveryBusy === "1" ||
        modal.dataset.grippersOpened !== "1" ||
        !clear;
    }
    syncRecoveryStepLabel();
  }

  function openRecoveryModal() {
    if (!els.recoveryModal) return;
    recoveryWantOpen = true;
    els.recoveryModal.hidden = false;
  }

  // Muestra el aviso del error/recuperación vigente en su paso actual.
  // Solo lee el estado ya recibido: nunca envía Reset ni cambia el paso.
  function showActiveError(state) {
    const st = state || latestProcessState;
    if (!st) return;
    const rec = st.recovery || {};
    const pending =
      !!rec.active || st.estado === "error" || !!st.ciclo_error || !!st.post_error_purga;
    if (!pending) return;
    if (!rec.active && isLinkComError(rec.code || st.ciclo_error || "")) return;
    if (String(st.rutina || "") === "purga" && String(rec.step || "") !== "purga") return;
    recoveryViewKey = "";
    openRecoveryModal();
    syncRecovery(st);
  }

  function closeRecoveryModal() {
    recoveryWantOpen = false;
    recoveryInspectConfirm = null;
    recoveryViewKey = "";
    setRecoveryPoll(false);
    releasePfManualHold();
    if (els.recoveryModal) els.recoveryModal.hidden = true;
  }

  function escapeHtml(text) {
    return String(text || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function recoveryInstructionListHtml(steps) {
    return (
      '<ol class="recovery-text__list">' +
      steps
        .map(function (step) {
          return "<li>" + escapeHtml(step) + "</li>";
        })
        .join("") +
      "</ol>"
    );
  }

  function recoveryInstructionBody(text) {
    const raw = String(text || "").trim();
    if (!raw) return "";

    const numbered = raw
      .split(/\s*(?=\d+\.\s)/)
      .map(function (part) {
        return part.replace(/^\d+\.\s*/, "").trim();
      })
      .filter(Boolean);
    if (/^\d+\.\s/.test(raw) && numbered.length >= 2) {
      return recoveryInstructionListHtml(numbered);
    }

    const sentences = raw
      .split(/\.\s+/)
      .map(function (part, idx, arr) {
        let s = part.trim();
        if (!s) return "";
        if (idx < arr.length - 1 && !/[.!?…]$/.test(s)) s += ".";
        return s;
      })
      .filter(Boolean);
    if (sentences.length >= 2) {
      return recoveryInstructionListHtml(sentences);
    }

    const arrows = raw
      .split(/\s*(?:→|->)\s*/)
      .map(function (part) {
        return part.trim();
      })
      .filter(Boolean);
    if (arrows.length >= 2) {
      return recoveryInstructionListHtml(arrows);
    }

    return (
      '<span class="recovery-text__body">' + escapeHtml(raw) + "</span>"
    );
  }

  function setChecklistStepHint(el, paso, total, items) {
    if (!el) return;
    const steps = (Array.isArray(items) ? items : [items])
      .map(function (item) {
        return String(item || "").trim();
      })
      .filter(Boolean);
    el.innerHTML =
      '<span class="checklist-hint__paso">Paso ' +
      Number(paso) +
      " de " +
      Number(total) +
      "</span>" +
      recoveryInstructionListHtml(steps.length ? steps : ["—"]);
  }

  function recoveryHolguraSides() {
    const modal = els.recoveryModal;
    const code = String(
      (modal && modal.dataset.recoveryCode) || lastBannerErrorCode || ""
    ).toUpperCase();
    if (code === "E099") return ["L"];
    if (code === "E100") return ["R"];
    const side = String(
      (modal && (modal.dataset.recoverySide || modal.dataset.selectedSides)) || ""
    ).toUpperCase();
    if (side === "R" || side === "L") return [side];
    return ["R", "L"];
  }

  function recoveryHolguraSidesOk() {
    const st = lastPrefeederStatus || {};
    return recoveryHolguraSides().every(function (side) {
      const block = st[side];
      return !!(block && block.online === true && block.sensors && block.sensors.holgura);
    });
  }

  function syncRecoveryHolguraConfirm() {
    const modal = els.recoveryModal;
    if (!modal || modal.hidden || modal.dataset.sensorMode !== "holgura") return;
    const btn =
      els.recoveryActions &&
      els.recoveryActions.querySelector(
        '[data-recovery="reset"][data-recovery-need="holgura"]'
      );
    if (!btn) return;
    btn.disabled =
      modal.dataset.recoveryBusy === "1" || !recoveryHolguraSidesOk();
  }

  function placeRecoveryActions(showHolguraGuide) {
    if (!els.recoveryActions || !els.recoveryHolguraSlot) return;
    if (showHolguraGuide) {
      const side = document.querySelector(
        "#recoveryHolguraIndicators .checklist-holgura__side"
      );
      if (side && els.recoveryActions.parentElement !== side) {
        side.appendChild(els.recoveryActions);
      }
      return;
    }
    if (els.recoveryActions.parentElement !== els.recoveryHolguraSlot.parentElement) {
      els.recoveryHolguraSlot.after(els.recoveryActions);
    }
  }

  function recoveryMaterialChoiceNow() {
    const valid =
      recoveryMotionReading && recoveryMotionReading.at >= recoveryMaterialReadingSince
        ? recoveryMotionReading
        : null;
    const right = readSensorValue(valid, "R", "material");
    const left = readSensorValue(valid, "L", "material");
    if (right !== true && right !== false) return "";
    if (left !== true && left !== false) return "";
    if (right && left) return "LR";
    if (right) return "R";
    if (left) return "L";
    return "NONE";
  }

  function recoveryNeedReplenish(step) {
    const modal = els.recoveryModal;
    if (modal && modal.dataset.needReplenish === "1") return true;
    if (step === "reponer") return true;
    if (step === "error" || step === "liberar" || step === "purga" || step === "purga_error") {
      return recoveryMaterialChoiceNow() === "NONE";
    }
    return false;
  }

  function recoveryStepMeta(kind, step) {
    const material = String(kind || "") === "material";
    const holgura = String(kind || "") === "holgura";
    if (material) {
      const replenish = recoveryNeedReplenish(step);
      const total = replenish ? 3 : 2;
      let num = 1;
      if (step === "reponer") num = 2;
      else if (step === "purga" || step === "purga_error") num = replenish ? 3 : 2;
      else if (step !== "error" && step !== "liberar") return "";
      return "Paso " + num + " de " + total;
    }
    const order = [
      ["error", holgura ? "Confirmar" : "Reset"],
      ["piezas", "Confirmar sensores"],
      ["manguera", "Confirmar sensores"],
      ["purga", "Purga"],
      ["purga_error", "Error de purga"],
    ];
    let idx = -1;
    for (let i = 0; i < order.length; i++) {
      if (order[i][0] === step) {
        idx = i;
        break;
      }
    }
    if (idx < 0) return "";
    const num =
      step === "error"
        ? 1
        : step === "piezas" || step === "manguera"
          ? 2
          : step === "purga" || step === "purga_error"
            ? 3
            : idx + 1;
    return "Paso " + num + " de 3";
  }

  function recoveryPrimaryButton(label, className, datasetKey) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn " + className;
    btn.textContent = label;
    btn.setAttribute("data-recovery", datasetKey);
    return btn;
  }

  function renderRecoveryInspectConfirm(focus, busy) {
    const pending = recoveryInspectConfirm;
    if (!pending || !els.recoveryActions) return;
    const side = String(pending.side || focus || "").toUpperCase();
    const label = String(pending.label || "");
    const required = recoveryActionsGroup(
      "required",
      side ? "Confirmar · lado " + side : "Confirmar inspección"
    );
    const prompt = document.createElement("p");
    prompt.className = "recovery-inspect-confirm__prompt";
    prompt.textContent =
      '¿Confirmas que la pieza del lado "' +
      side +
      '" está con "' +
      label +
      '"?';
    const field = document.createElement("label");
    field.className = "modal-field recovery-inspect-confirm__field";
    field.setAttribute("for", "recoveryInspectConfirmInput");
    field.textContent = 'Escribe "Listo"';
    const input = document.createElement("input");
    input.id = "recoveryInspectConfirmInput";
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.placeholder = "Listo";
    field.appendChild(input);
    const conf = recoveryPrimaryButton(
      "Confirmar",
      "btn-start",
      "inspect_confirm"
    );
    conf.setAttribute("data-side", side);
    conf.setAttribute("data-inspect-op", String(pending.op || ""));
    conf.disabled = true;
    const cancel = recoveryPrimaryButton(
      "Cancelar",
      "btn-secondary",
      "inspect_confirm_cancel"
    );
    cancel.disabled = !!busy || recoveryInspectionPending;
    const syncConfirm = function () {
      const typed = String(input.value || "").trim();
      conf.disabled =
        !!busy ||
        recoveryInspectionPending ||
        typed !== "Listo";
    };
    input.addEventListener("input", syncConfirm);
    input.addEventListener("keydown", function (ev) {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      if (!conf.disabled) conf.click();
    });
    required.appendChild(prompt);
    required.appendChild(field);
    required.appendChild(conf);
    required.appendChild(cancel);
    els.recoveryActions.appendChild(required);
    try {
      input.focus();
    } catch (err) {}
  }

  function recoverySkipAvailable(step, rutina) {
    const kind =
      (els.recoveryModal && els.recoveryModal.dataset.recoveryKind) || "";
    if (kind === "material") return false;
    if (
      step === "error" ||
      step === "liberar" ||
      step === "piezas" ||
      step === "manguera" ||
      step === "purga_error" ||
      step === "inspeccion" ||
      step === "seleccionar"
    ) {
      return true;
    }
    if (step === "purga" && String(rutina || "") !== "purga") return true;
    return false;
  }

  function syncRecoverySkipLink(step, rutina) {
    if (!els.recoverySkipLink) return;
    const show = recoverySkipAvailable(step, rutina);
    els.recoverySkipLink.hidden = !show;
    const row = els.recoverySkipLink.closest(".recovery-step-row");
    if (row) {
      const labelVisible =
        els.recoveryStepLabel && !els.recoveryStepLabel.hidden;
      row.hidden = !show && !labelVisible;
    }
  }

  function recoveryActionsGroup(kind, label) {
    const group = document.createElement("div");
    group.className = "recovery-actions__group recovery-actions__group--" + kind;
    if (label) {
      const title = document.createElement("p");
      title.className = "recovery-actions__label";
      title.textContent = label;
      group.appendChild(title);
    }
    return group;
  }

  function renderMaterialHelperGroup(busy, rutina) {
    const helpers = recoveryActionsGroup("meta", "Acciones de ayuda");
    const hint = document.createElement("p");
    hint.className = "recovery-actions__hint";
    hint.textContent =
      "Si necesitas acomodar el material, selecciona el lado que deseas alimentar. Usa Liberar para poder mover el material de ambos lados.";
    helpers.appendChild(hint);
    const sideRow = document.createElement("div");
    sideRow.className = "recovery-actions__select-row recovery-actions__side-pills";
    const sel = document.createElement("div");
    sel.className = "recovery-side-pills";
    sel.setAttribute("data-recovery-helper-side", "");
    sel.setAttribute("role", "group");
    sel.setAttribute("aria-label", "Lado a alimentar");
    const recSide = String(
      (els.recoveryModal && els.recoveryModal.dataset.recoverySide) || ""
    ).toUpperCase();
    const pref = recoveryHelperChoice || (recSide === "L" || recSide === "R" ? recSide : recSide === "RL" || recSide === "LR" ? "LR" : "");
    [
      ["L", "Izquierdo"],
      ["R", "Derecho"],
      ["LR", "Ambos"],
    ].forEach(function (opt) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-secondary recovery-side-pill";
      btn.textContent = opt[1];
      btn.setAttribute("data-helper-side", opt[0]);
      btn.disabled = !!busy;
      const on = pref === opt[0];
      btn.classList.toggle("is-selected", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.addEventListener("click", function () {
        if (btn.disabled) return;
        Array.prototype.forEach.call(
          sel.querySelectorAll("[data-helper-side]"),
          function (other) {
            other.classList.toggle("is-selected", other === btn);
            other.setAttribute("aria-pressed", other === btn ? "true" : "false");
          }
        );
        recoveryHelperChoice = opt[0];
      });
      sel.appendChild(btn);
    });
    sideRow.appendChild(sel);
    helpers.appendChild(sideRow);
    const expulsar = recoveryPrimaryButton(
      "Alimentar",
      "btn-manual",
      "helper_expulsar"
    );
    const liberarH = recoveryPrimaryButton(
      "Liberar",
      "btn-manual",
      "helper_all_off"
    );
    expulsar.disabled = !!busy;
    liberarH.disabled = !!busy;
    helpers.appendChild(expulsar);
    helpers.appendChild(liberarH);
    return helpers;
  }

  function appendRecoveryHelpSep() {
    const sep = document.createElement("hr");
    sep.className = "recovery-actions__sep";
    sep.setAttribute("aria-hidden", "true");
    els.recoveryActions.appendChild(sep);
  }

  function renderMaterialSelectActions(busy) {
    const cont = recoveryPrimaryButton("Continuar", "btn-start", "material_continue");
    cont.disabled = true;
    els.recoveryActions.appendChild(cont);
    appendRecoveryHelpSep();
    const rutina = (latestProcessState && latestProcessState.rutina) || "";
    els.recoveryActions.appendChild(renderMaterialHelperGroup(busy, rutina));
  }

  function renderRecoveryActions(step, rutina) {
    if (!els.recoveryActions) return;
    els.recoveryActions.innerHTML = "";
    syncRecoverySkipLink(step, rutina);
    const kind =
      (els.recoveryModal && els.recoveryModal.dataset.recoveryKind) || "";
    const busy = !!(
      els.recoveryModal && els.recoveryModal.dataset.recoveryBusy === "1"
    );
    const grippersOpened = !!(
      els.recoveryModal && els.recoveryModal.dataset.grippersOpened === "1"
    );
    const enError =
      els.recoveryModal && els.recoveryModal.dataset.enError === "1";
    if (step === "error" || step === "liberar") {
      if (kind === "material") {
        const required = recoveryActionsGroup("required", "Recuperación material");
        const openBtn = recoveryPrimaryButton(
          "Liberar piezas",
          "btn-reset",
          "liberar"
        );
        openBtn.disabled = !!busy || grippersOpened;
        const cont = recoveryPrimaryButton(
          "Continuar",
          "btn-start",
          "liberar_continue"
        );
        cont.disabled = true;
        required.appendChild(openBtn);
        required.appendChild(cont);
        els.recoveryActions.appendChild(required);
        appendRecoveryHelpSep();
        els.recoveryActions.appendChild(renderMaterialHelperGroup(busy, rutina));
        return;
      }
      if (kind === "holgura") {
        const required = recoveryActionsGroup("required", "Recuperación");
        const conf = recoveryPrimaryButton("Confirmar", "btn-start", "reset");
        conf.setAttribute("data-recovery-need", "holgura");
        conf.disabled = true;
        required.appendChild(conf);
        els.recoveryActions.appendChild(required);
        placeRecoveryActions(true);
        syncRecoveryHolguraConfirm();
        return;
      }
      const required = recoveryActionsGroup("required", "Recuperación");
      required.appendChild(
        recoveryPrimaryButton("Reset", "btn-reset", "reset")
      );
      els.recoveryActions.appendChild(required);
      return;
    }
    if (step === "inspeccion") {
      const clas =
        (els.recoveryModal && els.recoveryModal.dataset.classifiable) || "";
      const inspectR =
        (els.recoveryModal && els.recoveryModal.dataset.inspectR) || "";
      const inspectL =
        (els.recoveryModal && els.recoveryModal.dataset.inspectL) || "";
      const sides = [];
      if ((clas === "R" || clas === "RL") && !inspectR) sides.push("R");
      if ((clas === "L" || clas === "RL") && !inspectL) sides.push("L");
      const focus = sides[0] || "";
      if (
        recoveryInspectConfirm &&
        recoveryInspectConfirm.side &&
        recoveryInspectConfirm.side !== focus
      ) {
        recoveryInspectConfirm = null;
      }
      if (recoveryInspectConfirm && focus) {
        renderRecoveryInspectConfirm(focus, busy);
        return;
      }
      recoveryInspectConfirm = null;
      const required = recoveryActionsGroup(
        "required",
        focus ? "Inspección · lado " + focus : "Inspección"
      );
      const good = recoveryPrimaryButton(
        "Longitud correcta",
        "btn-start",
        "inspect_good"
      );
      const ng = recoveryPrimaryButton(
        "Longitud incorrecta",
        "btn-secondary",
        "inspect_ng"
      );
      if (focus) {
        good.setAttribute("data-side", focus);
        ng.setAttribute("data-side", focus);
      }
      good.disabled = recoveryInspectionPending || (busy || !focus);
      ng.disabled = recoveryInspectionPending || (busy || !focus);
      required.appendChild(good);
      required.appendChild(ng);
      els.recoveryActions.appendChild(required);
      return;
    }
    if (step === "reponer") {
      renderMaterialSelectActions(busy);
      return;
    }
    if (step === "piezas" || step === "manguera") {
      const required = recoveryActionsGroup("required", "Recuperación");
      const conf = recoveryPrimaryButton(
        "Confirmar sensores apagados",
        "btn-start",
        "piezas"
      );
      conf.disabled = true;
      required.appendChild(conf);
      els.recoveryActions.appendChild(required);
      return;
    }
    if (step === "purga") {
      if (recoverySkipAvailable(step, rutina)) {
      }
      els.recoveryActions.appendChild(
        recoveryPrimaryButton("Detener", "btn-stop", "purga_cancel")
      );
      return;
    }
    if (step === "purga_error") {
      if (kind === "material") {
        els.recoveryActions.appendChild(
          recoveryPrimaryButton("Reintentar", "btn-start", "purga_retry")
        );
        els.recoveryActions.appendChild(
          recoveryPrimaryButton("Detener", "btn-stop", "purga_cancel")
        );
        return;
      }
      const required = recoveryActionsGroup("required", "Reintentar");
      required.appendChild(
        recoveryPrimaryButton(
          "Volver a confirmar sensores",
          "btn-start",
          "purga_retry"
        )
      );
      els.recoveryActions.appendChild(required);
      return;
    }
  }

  function syncRecovery(state) {
    const rec = state.recovery || {};
    const active = !!rec.active;
    const step = String(rec.step || "");
    const recNeedsReset = active && (step === "error" || step === "");
    const enError = state.estado === "error" || !!state.ciclo_error || recNeedsReset;
    const code = rec.code || state.ciclo_error || "";
    const linkCom = isLinkComError(code);
    lastBannerErrorCode = String(code || "").trim().toUpperCase();
    bannerOpenTarget = linkCom ? "conexion" : "recovery";
    const showBtn = active || enError || !!state.post_error_purga;

    if (els.btnOpenRecovery) {
      els.btnOpenRecovery.hidden = !showBtn;
      els.btnOpenRecovery.disabled = !showBtn;
      if (linkCom) {
        els.btnOpenRecovery.textContent = "Abrir";
      } else if (enError) {
        els.btnOpenRecovery.textContent = "Abrir";
      } else {
        els.btnOpenRecovery.textContent = "Continuar recuperación";
      }
    }

    if (linkCom && enError) {
      setRecoveryPoll(false);
      if (!active) {
        recoveryWantOpen = false;
        if (els.recoveryModal && !els.recoveryModal.hidden) {
          closeRecoveryModal();
        }
        recoveryViewKey = "";
        recoveryAutoKey = "";
        return;
      }
    }

    if (!active && !enError && !state.post_error_purga) {
      recoveryMaterialChoice = "";
      recoveryMaterialReadingSince = 0;
      setRecoveryPoll(false);
      if (els.recoverySkipLink) els.recoverySkipLink.hidden = true;
      if (els.recoveryModal && !els.recoveryModal.hidden) {
        closeRecoveryModal();
      }
      recoveryViewKey = "";
      recoveryAutoKey = "";
      if (bannerOpenTarget !== "conexion") {
        bannerOpenTarget = "recovery";
        lastBannerErrorCode = "";
      }
      return;
    }

    const viewStep = step || (enError ? "error" : state.post_error_purga ? "piezas" : "");
    if (viewStep !== "inspeccion") recoveryInspectConfirm = null;
    const autoKey =
      (active ? "a" : "e") +
      "|" +
      String(code || "") +
      "|" +
      "x" +
      "|" +
      String(viewStep || "");
    if (autoKey !== recoveryAutoKey) {
      if (viewStep === "error" || rec.kind !== "material") recoveryMaterialChoice = "";
      recoveryAutoKey = autoKey;
      if (active && step && !linkCom) {
        const helperPurgeNow =
          String(state.rutina || "") === "purga" &&
          String(step || "") !== "purga";
        if (!helperPurgeNow) recoveryWantOpen = true;
      }
    }

    const rutina = String(state.rutina || "");
    const guideKey = String(rec.guide || "").slice(0, 80);
    const key =
      viewStep +
      "|" +
      code +
      "|" +
      "e" +
      "|" +
      String(rec.kind || "") +
      "|" +
      String(rec.side || "") +
      "|" +
      String(rec.healthy_side || "") +
      "|" +
      String(rec.origin || "") +
      "|" +
      String(rec.classifiable || "") +
      "|" +
      String(rec.inspect_R || "") +
      "|" +
      String(rec.inspect_L || "") +
      "|" +
      String(rec.selected_sides || "") +
      "|" +
      (rec.need_replenish ? "n" : "") +
      "|" +
      (rec.grippers_opened ? "g" : "") +
      "|" +
      (rec.sensors_confirmed ? "s" : "") +
      "|" +
      (enError ? "E" : "") +
      "|" +
      (recoveryWantOpen ? "1" : "0") +
      "|" +
      (rec.busy ? "b" : "") +
      "|" +
      (rec.lm_at_park ? "p" : "h") +
      "|" +
      rutina +
      "|" +
      guideKey;
    const modalOpen = els.recoveryModal && !els.recoveryModal.hidden;
    if (!modalOpen && !recoveryWantOpen) {
      setRecoveryPoll(false);
      return;
    }
    if (!modalOpen && recoveryWantOpen) {
      openRecoveryModal();
    }

    if (els.recoveryModalTitle) {
      els.recoveryModalTitle.textContent = "Recuperación";
    }

    const errorFixed = String(rec.mensaje || "").trim();
    const kind = String(rec.kind || "");
    const sensorGuide =
      "1. Retira el material hasta apagar ambos sensores láser. " +
      "2. Pulsa Confirmar. " +
      "3. No introduzcas las manos: la purga arranca sola.";
    const stepGuideRaw = String(rec.guide || "").trim();
    const stepGuide =
      (viewStep === "piezas" || viewStep === "manguera") && kind !== "material"
        ? sensorGuide
        : stepGuideRaw;
    const stepMeta = recoveryStepMeta(kind, viewStep);
    if (els.recoveryStepLabel) {
      if (stepMeta) {
        els.recoveryStepLabel.hidden = false;
        els.recoveryStepLabel.textContent = stepMeta;
        const row = els.recoveryStepLabel.closest(".recovery-step-row");
        if (row) row.hidden = false;
      } else {
        els.recoveryStepLabel.hidden = true;
        els.recoveryStepLabel.textContent = "";
      }
    }
    if (els.recoveryLead) {
      const showHandsWarn = viewStep === "purga";
      els.recoveryLead.hidden = !showHandsWarn;
      els.recoveryLead.textContent = showHandsWarn ? "NO INTRODUCIR MANOS" : "";
      els.recoveryLead.classList.toggle("is-hands-warn", showHandsWarn);
    }
    if (els.recoveryText) {
      if (!stepGuide || viewStep === "purga") {
        els.recoveryText.hidden = true;
        els.recoveryText.textContent = "";
        els.recoveryText.classList.remove("is-hands-warn", "is-checklist-style");
      } else {
        els.recoveryText.hidden = false;
        els.recoveryText.innerHTML =
          '<span class="recovery-text__label">Instrucciones</span>' +
          recoveryInstructionBody(stepGuide);
        els.recoveryText.classList.toggle("is-hands-warn", false);
        els.recoveryText.classList.add("is-checklist-style");
      }
    }
    if (els.recoveryModal) {
      const panel = els.recoveryModal.querySelector(".modal--recovery");
      if (panel) {
        panel.classList.toggle("is-hands-warn", viewStep === "purga");
        panel.classList.toggle(
          "is-holgura",
          kind === "holgura" && (viewStep === "error" || viewStep === "liberar")
        );
      }
    }

    const showErrorBox =
      viewStep === "error" ||
      viewStep === "liberar" ||
      viewStep === "reponer" ||
      viewStep === "purga_error" ||
      (viewStep === "piezas" && !!enError);
    const parsed = parseRecoveryError(code, errorFixed);
    const materialistaBox = isMaterialistaState(state);
    if (els.recoveryErrorBox) {
      els.recoveryErrorBox.hidden = !showErrorBox;
      els.recoveryErrorBox.classList.toggle("is-materialista", materialistaBox);
    }
    if (showErrorBox) {
      const standard = formatErrorStandard(parsed, code);
      if (els.recoveryCode) {
        els.recoveryCode.textContent = standard;
      }
      if (els.recoveryErrorDesc) {
        els.recoveryErrorDesc.textContent = materialistaBox
          ? "Materialista"
          : "Descripción del error";
      }
    }

    const materialLiberar =
      kind === "material" && (viewStep === "liberar" || viewStep === "error");
    const materialSelectSensors = kind === "material" && viewStep === "reponer";
    const nameR = document.getElementById("recoverySensorNameR");
    const nameL = document.getElementById("recoverySensorNameL");
    const sensorsTitle = document.getElementById("recoverySensorsTitle");
    if (nameR) {
      nameR.textContent = materialSelectSensors
        ? "Sensor material derecho"
        : "Sensor láser derecho";
    }
    if (nameL) {
      nameL.textContent = materialSelectSensors
        ? "Sensor material izquierdo"
        : "Sensor láser izquierdo";
    }
    if (sensorsTitle) {
      const materialKind = kind === "material";
      sensorsTitle.hidden = !materialKind;
      sensorsTitle.textContent = materialSelectSensors
        ? "Sensores de material"
        : "Sensores láser";
    }

    const showHolguraGuide =
      kind === "holgura" && (viewStep === "error" || viewStep === "liberar");
    const showSensors =
      !showHolguraGuide &&
      (((viewStep === "piezas" || viewStep === "manguera") &&
        kind !== "material") ||
        materialLiberar ||
        materialSelectSensors);
    const sensorMode = showHolguraGuide
      ? "holgura"
      : materialSelectSensors
        ? "material"
        : "laser";
    if (els.recoveryModal) {
      els.recoveryModal.dataset.sensorMode = sensorMode;
      els.recoveryModal.dataset.lmAtPark = rec.lm_at_park ? "1" : "";
      els.recoveryModal.dataset.recoveryBusy = rec.busy ? "1" : "";
      els.recoveryModal.dataset.recoveryKind = kind;
      els.recoveryModal.dataset.recoveryCode = String(code || rec.code || "");
      els.recoveryModal.dataset.recoverySide = String(rec.side || "");
      els.recoveryModal.dataset.healthySide = String(rec.healthy_side || "");
      els.recoveryModal.dataset.classifiable = String(rec.classifiable || "");
      els.recoveryModal.dataset.inspectR = String(rec.inspect_R || "");
      els.recoveryModal.dataset.inspectL = String(rec.inspect_L || "");
      els.recoveryModal.dataset.selectedSides = String(
        rec.selected_sides || ""
      );
      els.recoveryModal.dataset.needReplenish = rec.need_replenish ? "1" : "";
      els.recoveryModal.dataset.recoveryStep = String(viewStep || "");
      els.recoveryModal.dataset.grippersOpened = rec.grippers_opened ? "1" : "";
      els.recoveryModal.dataset.sensorsConfirmed = rec.sensors_confirmed
        ? "1"
        : "";
      els.recoveryModal.dataset.enError = enError ? "1" : "";
    }
    if (els.recoverySensors) {
      els.recoverySensors.hidden = !showSensors;
      els.recoverySensors.setAttribute(
        "data-mode",
        sensorMode === "material" ? "material" : "laser"
      );
    }
    if (els.recoveryHolguraSlot) {
      els.recoveryHolguraSlot.hidden = !showHolguraGuide;
      if (showHolguraGuide) {
        ensureRecoveryHolguraPanel(state.checklist_meta || {});
        syncChecklistHolguraIndicators(lastPrefeederStatus);
      }
    }
    if (!showHolguraGuide) placeRecoveryActions(false);
    setRecoveryPoll((showSensors || showHolguraGuide) && !!modalOpen);

    if (key !== recoveryViewKey) {
      const inspectKeep =
        recoveryInspectConfirm &&
        document.getElementById("recoveryInspectConfirmInput")
          ? String(
              document.getElementById("recoveryInspectConfirmInput").value || ""
            )
          : "";
      recoveryMotionReading = null;
      recoveryViewKey = key;
      renderRecoveryActions(viewStep, rutina);
      if (showHolguraGuide) placeRecoveryActions(true);
      syncRecoveryMaterialReading();
      if (inspectKeep) {
        const inspectInput = document.getElementById(
          "recoveryInspectConfirmInput"
        );
        if (inspectInput) {
          inspectInput.value = inspectKeep;
          inspectInput.dispatchEvent(new Event("input"));
        }
      }
      if (showSensors || showHolguraGuide) pollRecoverySensors();
    } else {
      syncRecoverySkipLink(viewStep, rutina);
      if (showHolguraGuide) placeRecoveryActions(true);
      if (showSensors || showHolguraGuide) pollRecoverySensors();
    }
  }

  function syncProcessControls(state) {
    const panel = getProcessPanel();
    if (!panel) return;

    const estado = state.estado || "idle";
    const enCurso = !!state.ciclo_en_curso;
    const rec = state.recovery || {};
    const recStep = String(rec.step || "");
    const recNeedsReset = !!(rec.active && (recStep === "error" || recStep === ""));
    const recActive = !!(rec.active && recStep !== "listo");
    const enError = estado === "error" || !!state.ciclo_error || recNeedsReset;
    const postErrorPurga = !!state.post_error_purga;
    const running = estado === "running";
    const paused = estado === "paused";
    const rutina = !!state.rutina;
    const purga = state.rutina === "purga";
    const ch = state.checklist || {};
    const checklistReady = !!ch.ok;

    const sidesEl = document.querySelector("[data-cycle-param='feed_sides']");
    const sidesRaw =
      state.feed_sides ||
      (sidesEl ? String(sidesEl.value || "").trim() : "") ||
      "";
    const sides = String(sidesRaw).trim().toUpperCase();
    const piezas = parseInt(String(state.cantidad), 10);
    const ambos =
      sides === "LR" || sides === "RL" || sides === "BOTH" || sides === "AMBOS";
    const cantidadImpar =
      ambos && (!Number.isFinite(piezas) || piezas < 2 || piezas % 2 !== 0);
    const pfCom = !!(state.prefeeder && state.prefeeder.com);

    const start = panel.querySelector('[data-action="start"]');
    const resume = panel.querySelector('[data-action="resume"]');
    const pause = panel.querySelector('[data-action="pause"]');
    const stop = panel.querySelector('[data-action="stop"]');
    const reset = panel.querySelector('[data-action="reset"]');

    panel.querySelectorAll("[data-action]").forEach(function (btn) {
      btn.classList.remove("is-active");
      btn.classList.remove("is-attention");
      btn.removeAttribute("aria-pressed");
    });

    const loteActivo = !!state.lote_activo || (!!enCurso && (running || paused || enError));
    const modeloOk = hasModeloSeleccionado(state);
    const orden = state.orden || {};
    const ordenBloquea =
      currentAppMode(state) !== "develop" &&
      (ordenRefreshing || !!orden.consultando || !!state.lote_terminado ||
        String(orden.status || "sin_orden") !== "cargada");
    // Con error o recuperación pendiente, Iniciar/Reanudar siguen clicables:
    // el click consulta el estado y muestra el aviso en su paso actual (no ejecuta nada).
    const errorBlocked = enError || postErrorPurga || recActive;
    if (start) {
      start.setAttribute("aria-disabled", errorBlocked ? "true" : "false");
      start.disabled =
        processStopInFlight || !!processActionInFlight ||
        (!errorBlocked && (
          readKanbanInput() === null ||
          !checklistReady ||
          !modeloOk ||
          ordenBloquea ||
          purga ||
          running ||
          (paused && enCurso) ||
          loteActivo ||
          cantidadImpar
        ));
      if (processStopInFlight) {
        start.title = "Espera la respuesta de Detener.";
      } else if (errorBlocked) {
        start.title = "Hay un error o recuperación pendiente. Pulsa para ver el aviso.";
      } else if (readKanbanInput() === null) {
        start.title = "Confirma el Kanban antes de iniciar.";
      } else if (!checklistReady) {
        start.title = "Completa la revisión de arranque.";
      } else if (!modeloOk) {
        start.title = "Selecciona un modelo antes de Iniciar.";
      } else if (ordenBloquea) {
        start.title = ordenRefreshing || orden.consultando
          ? "Espera a que termine la consulta de la orden."
          : state.lote_terminado
            ? "Espera a que termine el aviso de lote terminado."
            : "Carga una orden válida antes de Iniciar.";
      } else if (purga) {
        start.title = "Hay una purga en curso.";
      } else if (cantidadImpar) {
        start.title =
          "Con ambos lados la cantidad tiene que ser par y de al menos 2 piezas.";
      } else if (loteActivo) {
        start.title = "Hay un lote en curso. Reanuda o pulsa Detener.";
      } else if (running) {
        start.title = "El ciclo ya está en marcha.";
      } else {
        start.title = "";
      }
    }
    if (resume) {
      resume.setAttribute("aria-disabled", errorBlocked ? "true" : "false");
      resume.disabled =
        processStopInFlight || !!processActionInFlight ||
        (!errorBlocked && (
          !(enCurso || !!state.lote_activo) ||
          !paused ||
          purga ||
          !!state.charola_llena
        ));
      resume.title = errorBlocked
        ? "Hay un error o recuperación pendiente. Pulsa para ver el aviso."
        : resume.disabled
        ? enError
          ? "Abre el error y sigue la recuperación."
          : postErrorPurga
            ? "Completa la recuperación antes de Reanudar."
            : state.charola_llena
              ? "La charola está llena. Vacía y confirma, o pulsa Detener."
              : paused && !(enCurso || state.lote_activo)
                ? "No hay un ciclo pausado para reanudar."
                : ""
        : "Continúa el ciclo desde el inicio de la pieza actual.";
    }
    if (pause) {
      pause.disabled = (!running && !(enError && enCurso)) || rutina;
      pause.title = pause.disabled ? "Solo disponible con el ciclo en marcha." : "";
    }
    if (stop) {
      stop.disabled = processStopInFlight || !(
        processMotionPending() ||
        running ||
        paused ||
        enCurso ||
        rutina ||
        enError ||
        postErrorPurga ||
        pfCom
      );
      stop.title = stop.disabled
        ? ""
        : "Detiene el ciclo, la rutina o sale de la ruta post-error (cancela el lote).";
    }
    if (reset) {
      reset.disabled = !enError;
      reset.title = enError
        ? "Abre el error y pulsa Reset ahí, o pulsa Reset para soltar holder y pieza."
        : "Solo aplica cuando hay un error activo.";
    }

    if (enError && reset && !reset.disabled) {
      reset.classList.add("is-active");
      reset.setAttribute("aria-pressed", "true");
    } else if (paused && enCurso && resume && !resume.disabled && !errorBlocked && !state.charola_llena) {
      resume.classList.add("is-active");
      resume.setAttribute("aria-pressed", "true");
    }
    if (resume && !resume.disabled && !errorBlocked && !state.charola_llena && resumeHintReady(state)) {
      resume.classList.add("is-active");
      resume.classList.add("is-attention");
      resume.setAttribute("aria-pressed", "true");
    }

  }

  function flashButton(btn) {
    if (!btn) return;
    btn.classList.remove("btn--flash");
    void btn.offsetWidth;
    btn.classList.add("btn--flash");

    const latched =
      btn.classList.contains("is-active") ||
      btn.getAttribute("aria-pressed") === "true";

    if (!latched) {
      btn.classList.add("is-vivid");
      window.setTimeout(function () {
        if (
          !btn.classList.contains("is-active") &&
          btn.getAttribute("aria-pressed") !== "true"
        ) {
          btn.classList.remove("is-vivid");
        }
      }, 450);
    }

    btn.addEventListener(
      "animationend",
      function onEnd() {
        btn.classList.remove("btn--flash");
        btn.removeEventListener("animationend", onEnd);
      },
      { once: true }
    );
  }

  function setButtonBusy(btn, busy) {
    if (!btn) return;
    if (busy) {
      btn.disabled = true;
      btn.setAttribute("aria-busy", "true");
      btn.classList.add("is-busy");
    } else {
      btn.removeAttribute("aria-busy");
      btn.classList.remove("is-busy");
    }
  }

  function actionBusyKey(block, action) {
    return String(block || "") + ":" + String(action || "");
  }

  function isActionBusy(key) {
    return !!uiActionBusy[key];
  }

  function beginActionBusy(key) {
    if (!key || uiActionBusy[key]) return false;
    uiActionBusy[key] = true;
    return true;
  }

  function endActionBusy(key) {
    if (!key) return;
    delete uiActionBusy[key];
  }

  async function runBusyClick(btn, key, work) {
    if (key && isActionBusy(key)) return { ok: false, busy: true };
    if (btn && btn.getAttribute("aria-busy") === "true") return { ok: false, busy: true };
    flashButton(btn);
    setButtonBusy(btn, true);
    try {
      return await work();
    } finally {
      setButtonBusy(btn, false);
      if (latestProcessState) {
        syncRoutine(latestProcessState);
        refreshProcessGate();
      }
    }
  }

  function applyServerEvents(state, estado) {
    if (clearingLog) return;
    if (!Array.isArray(state.prod_log)) return;
    const rev = Number(state.prod_log_rev);
    const known = Number.isFinite(rev);
    if (known && rev < eventsRev) return;
    if (known && rev === eventsRev && !state.prod_log.length && pendingProdLog.length) {
      return;
    }
    if (known) eventsRev = rev;
    pendingProdLog = state.prod_log.slice();
    if (eventsEnabled) renderProdLog(pendingProdLog);
  }

  async function clearEventsLog() {
    if (!els.btnClearEvents || clearingLog) return;
    clearingLog = true;
    els.btnClearEvents.disabled = true;
    pendingProdLog = [];
    if (els.eventsLog) els.eventsLog.value = "";
    try {
      const res = await fetch("/api/events/clear", { method: "POST" });
      const data = await res.json().catch(function () { return {}; });
      if (!res.ok || !data.ok) {
        throw new Error(data.error || "No se pudo limpiar la vista.");
      }
      const rev = Number(data.prod_log_rev);
      if (Number.isFinite(rev)) eventsRev = rev;
      pendingProdLog = [];
      if (els.eventsLog) els.eventsLog.value = "";
    } catch (err) {
      clearingLog = false;
      if (els.eventsLog) {
        els.eventsLog.value = String(err.message || "No se pudo limpiar la vista.");
      }
    } finally {
      clearingLog = false;
      if (els.btnClearEvents) els.btnClearEvents.disabled = false;
    }
  }

  function renderProdLog(lines) {
    if (!eventsEnabled || !els.eventsLog) return;
    const next = (lines || []).join("\n");
    const box = els.eventsLog;
    if (box.value === next) return;
    const prev = box.value;
    const grewAtEnd = next.startsWith(prev);
    const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
    const start = box.selectionStart;
    const end = box.selectionEnd;
    const selecting = document.activeElement === box && start !== end;
    const scrollTop = box.scrollTop;
    box.value = next;
    if (selecting && grewAtEnd) {
      box.setSelectionRange(start, end);
      box.scrollTop = scrollTop;
    } else if (stick) {
      box.scrollTop = box.scrollHeight;
    } else {
      box.scrollTop = scrollTop;
    }
  }

  function pushLocalEvent(texto, tipo) {
    return;
  }

  let modelComboFilter = "";
  let modelComboActive = -1;
  let modelComboOpen = false;

  function syncModelSelect(modeloId) {
    if (!els.selectModelo) return;
    if (document.activeElement === els.selectModelo && modelComboOpen) return;
    syncingModelSelect = true;
    els.selectModelo.value = modeloId || "";
    syncingModelSelect = false;
    syncModeloDesc(modeloId);
  }

  function populateModelSelect(modelos, colores) {
    modelosCatalog = modelos || [];
    if (colores) ingestPieceColorCatalog(colores);
    const current = els.selectModelo ? String(els.selectModelo.value || "").trim() : "";
    if (current) {
      syncModelSelect(current);
    } else syncModeloDesc("");
    syncPieceColor(current);
    renderModelComboList(modelComboFilter, false);
  }

  function filteredModelos(query) {
    const q = String(query || "").trim().toLowerCase();
    if (!q) return modelosCatalog.slice();
    return modelosCatalog.filter(function (item) {
      const modelo = String(item.modelo || "").toLowerCase();
      const desc = String(item.desc || "").toLowerCase();
      return modelo.indexOf(q) >= 0 || desc.indexOf(q) >= 0;
    });
  }

  function setModelComboOpen(open) {
    modelComboOpen = !!open;
    if (els.selectModelo) els.selectModelo.setAttribute("aria-expanded", modelComboOpen ? "true" : "false");
    if (els.modelComboList) els.modelComboList.hidden = !modelComboOpen;
    if (!modelComboOpen) modelComboActive = -1;
  }

  function renderModelComboList(query, open) {
    if (!els.modelComboList) return;
    modelComboFilter = String(query || "");
    const items = filteredModelos(modelComboFilter);
    els.modelComboList.innerHTML = "";
    if (!items.length) {
      const empty = document.createElement("li");
      empty.className = "model-combo__empty";
      empty.textContent = "Sin coincidencias";
      els.modelComboList.appendChild(empty);
      modelComboActive = -1;
    } else {
      if (modelComboActive >= items.length) modelComboActive = items.length - 1;
      items.forEach(function (item, idx) {
        const li = document.createElement("li");
        li.setAttribute("role", "option");
        li.id = "modelComboOpt-" + idx;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "model-combo__option" + (idx === modelComboActive ? " is-active" : "");
        btn.textContent = item.modelo;
        btn.title = item.desc || item.modelo;
        btn.dataset.modelo = item.modelo;
        btn.addEventListener("mousedown", function (ev) {
          ev.preventDefault();
          pickModeloFromCombo(item.modelo);
        });
        li.appendChild(btn);
        els.modelComboList.appendChild(li);
      });
      if (els.selectModelo && modelComboActive >= 0) {
        els.selectModelo.setAttribute("aria-activedescendant", "modelComboOpt-" + modelComboActive);
      }
    }
    if (open) setModelComboOpen(true);
  }

  function clearModeloSelection(persist) {
    setModelComboOpen(false);
    syncingModelSelect = true;
    if (els.selectModelo) els.selectModelo.value = "";
    syncingModelSelect = false;
    syncModeloDesc("");
    if (persist === false) return;
    selectModelo("", true);
  }

  function pickModeloFromCombo(modeloId) {
    const mid = String(modeloId || "").trim();
    if (!mid || !findModeloInCatalog(mid)) {
      clearModeloSelection(true);
      return;
    }
    setModelComboOpen(false);
    syncingModelSelect = true;
    if (els.selectModelo) els.selectModelo.value = mid;
    syncingModelSelect = false;
    syncModeloDesc(mid);
    selectModelo(mid, true);
  }

  function hasModeloSeleccionado(state) {
    const mid = String(
      (state && state.numero_modelo) ||
        (els.selectModelo && els.selectModelo.value) ||
        ""
    ).trim();
    if (!mid) return false;
    if (findModeloInCatalog(mid)) return true;
    const len = Number(state && state.longitud_modelo_mm);
    return Number.isFinite(len) && len > 0;
  }

  async function loadModelos() {
    try {
      const res = await fetch("/api/modelos");
      const data = await res.json();
      if (!data.ok) return;
      populateModelSelect(data.modelos, data.colores);
    } catch (err) {
      pushLocalEvent("No se pudo cargar el catálogo de modelos.", "error");
    }
  }

  async function selectModelo(modeloId, persist) {
    if (persist === undefined) persist = true;
    try {
      const res = await fetch("/api/modelo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ modelo: modeloId || "", apply_qty: true }),
      });
      const data = await res.json();
      if (!data.ok) {
        pushLocalEvent(data.error || "No se pudo seleccionar el modelo.", "error");
        return;
      }
      if (persist) {
        try {
          const saved = (data.state && data.state.numero_modelo) || modeloId || "";
          if (saved) localStorage.setItem(STORAGE_MODEL, saved);
          else localStorage.removeItem(STORAGE_MODEL);
        } catch (e) {
        }
      }
      if (data.state) applyState(data.state);
    } catch (err) {
      pushLocalEvent("Error al guardar el modelo.", "error");
    }
  }

  function setByPath(obj, path, value) {
    const parts = path.split(".");
    let cur = obj;
    for (let i = 0; i < parts.length - 1; i++) {
      const key = parts[i];
      if (!cur[key] || typeof cur[key] !== "object") cur[key] = {};
      cur = cur[key];
    }
    cur[parts[parts.length - 1]] = value;
  }

  function getByPath(obj, path) {
    const parts = path.split(".");
    let cur = obj;
    for (let i = 0; i < parts.length; i++) {
      if (cur == null) return undefined;
      cur = cur[parts[i]];
    }
    return cur;
  }

  function motionRefreshCalScaleHint(data) {
    const hint = document.getElementById("lmCalScaleHint");
    if (!hint) return;
    const steps = Number((data && data.steps_per_mm) || motionStepsPerMm);
    if (!Number.isFinite(steps) || steps <= 0) {
      hint.textContent = "—";
      return;
    }
    hint.textContent = steps.toFixed(6);
  }

  function motionApplyScale(data) {
    if (!data) return;
    const steps = Number(data.steps_per_mm);
    if (Number.isFinite(steps) && steps > 0) motionStepsPerMm = steps;
    if (data.puu_sign === 1 || data.puu_sign === -1) motionPuuSign = data.puu_sign;
    const res = Number(data.mm_res);
    if (Number.isFinite(res) && res > 0) motionMmRes = res;
    const shaft = Number(data.feed_shaft_inc_per_rev);
    if (Number.isFinite(shaft) && shaft > 0) motionFeedShaftIncPerRev = shaft;
    motionRefreshCalScaleHint(data);
    motionRefreshPuuReadout();
    motionRefreshCalPuuReadout();
  }

  function feedRpmToPps(rpm) {
    return Math.round(Math.round(Number(rpm)) * motionFeedShaftIncPerRev / 60);
  }

  function feedPpsToRpmText(pps) {
    const rpm = Math.round((Number(pps) * 60) / (motionFeedShaftIncPerRev || 1));
    return String(Number.isFinite(rpm) ? rpm : 0);
  }

  function motionSnapMm(mm) {
    const res = motionMmRes || 0.1;
    const n = Number(mm);
    if (!Number.isFinite(n)) return NaN;
    return Math.round(n / res) * res;
  }

  function motionMmToPuu(mm) {
    const snapped = motionSnapMm(mm);
    if (!Number.isFinite(snapped)) return 0;
    return Math.round(motionPuuSign * snapped * motionStepsPerMm);
  }

  function motionRefreshPuuReadout() {
    const input = document.getElementById("lmMoveMm");
    const out = document.getElementById("lmMovePuu");
    if (!input || !out) return;
    const raw = input.value.trim();
    const mm = Number(raw);
    if (raw === "" || !Number.isFinite(mm)) {
      out.textContent = "—";
      return;
    }
    out.textContent = String(motionMmToPuu(mm));
  }

  function motionRefreshCalPuuReadout() {
    const input = document.getElementById("lmCalMm");
    const out = document.getElementById("lmCalPuu");
    if (!input || !out) return;
    const raw = input.value.trim();
    const mm = Number(raw);
    if (raw === "" || !Number.isFinite(mm)) {
      out.textContent = "—";
      return;
    }
    out.textContent = String(motionMmToPuu(mm));
  }

  function motionFormatMm(puu) {
    const mm = Math.abs(Number(puu)) / (motionStepsPerMm || 1);
    if (!Number.isFinite(mm)) return "";
    const snapped = motionSnapMm(mm);
    if (!Number.isFinite(snapped)) return "";
    return snapped.toFixed(1);
  }

  function motionFormFromTune(tune) {
    if (!els.motionTuneForm || !tune) return;
    if (motionTuneDirty) return;
    const active = document.activeElement;
    if (active && els.motionTuneForm.contains(active)) return;
    els.motionTuneForm.querySelectorAll("[data-motion-path]").forEach(function (input) {
      const path = input.getAttribute("data-motion-path");
      const val = getByPath(tune, path);
      if (val == null) return;
      if (input.type === "checkbox") {
        input.checked = !!val;
        return;
      }
      const unit = input.getAttribute("data-motion-unit");
      if (unit === "mm") {
        input.value = motionFormatMm(val);
        return;
      }
      if (unit === "feed_rpm") {
        input.value = feedPpsToRpmText(val);
        return;
      }
      input.value = String(val);
    });
    motionRefreshPuuReadout();
  }

  function motionTuneFromForm() {
    const tune = {
      feeder: { R: {}, L: {} },
      lmguide: {},
    };
    if (!els.motionTuneForm) return tune;
    els.motionTuneForm.querySelectorAll("[data-motion-path]").forEach(function (input) {
      const path = input.getAttribute("data-motion-path");
      if (input.type === "checkbox") {
        setByPath(tune, path, input.checked);
        return;
      }
      const raw = input.value.trim();
      if (raw === "") return;
      let num = Number(raw);
      if (!Number.isFinite(num)) {
        setByPath(tune, path, raw);
        return;
      }
      const unit = input.getAttribute("data-motion-unit");
      if (unit === "mm") {
        num = motionMmToPuu(motionSnapMm(num));
      }
      if (unit === "feed_rpm") num = feedRpmToPps(num);
      setByPath(tune, path, num);
    });
    return tune;
  }

  async function loadMotionTune() {
    try {
      const res = await fetch("/api/motion/tune");
      const data = await res.json();
      if (!data.ok) return;
      motionApplyScale(data);
      if (data.tune) motionFormFromTune(data.tune);
    } catch (err) {
      pushLocalEvent("No se pudo cargar ajustes Motion.", "error");
    }
  }

  function setMotionHint(text) {
    if (!els.motionEsp32Hint) return;
    els.motionEsp32Hint.hidden = !text;
    els.motionEsp32Hint.textContent = text || "";
  }

  function latchLmServo(on) {
    const btn = document.getElementById("lmServoToggle");
    if (!btn) return;
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.classList.toggle("is-active", !!on);
    setToggleLabel(btn, on);
  }

  function latchFeederServo(on) {
    const btn = document.getElementById("feederServoToggle");
    if (!btn) return;
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.classList.toggle("is-active", !!on);
    setToggleLabel(btn, on);
  }

  async function sendMotionOp(op, extra) {
    const urgent = op === "lmguide_stop";
    if (motionCommandInFlight && !urgent) {
      pushLocalEvent(
        "Motion está ejecutando otra orden. Usa Paro de emergencia o espera a que termine.",
        "error"
      );
      return null;
    }
    if (!urgent) motionCommandInFlight = true;
    const body = Object.assign({ op: op, tune: motionTuneFromForm() }, extra || {});
    try {
      const res = await fetch("/api/motion/cmd", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!data.ok) {
        pushLocalEvent(data.error || "No se armó la orden Motion.", "error");
        return null;
      }
      if (!data.sent) {
        if (op !== "set_tune") {
          pushLocalEvent(data.reason || "No se envió la orden Motion.", "error");
          return null;
        }
        return data;
      }
      if (data.command_ok === false) {
        pushLocalEvent(data.error || "El MCU Motion rechazó la orden: " + op, "error");
        return null;
      }
      motionApplyScale(data);
      if (data.tune) motionFormFromTune(data.tune);
      if (data.sent) {
        pushLocalEvent("Motion: orden enviada.");
        setMotionHint("Listo.");
      } else {
        const reason = data.reason || "No se envió al puerto.";
        pushLocalEvent(reason, "error");
        setMotionHint(reason);
      }
      return data;
    } catch (err) {
      pushLocalEvent("Error al enviar la orden Motion.", "error");
      return null;
    } finally {
      if (!urgent) motionCommandInFlight = false;
    }
  }

  function clampFeedSecondaryInForm() {
    if (!els.motionTuneForm) return;
    ["R", "L"].forEach(function (side) {
      const pri = els.motionTuneForm.querySelector(
        '[data-motion-path="feeder.' + side + '.profile_velocity_pps"]'
      );
      const sec = els.motionTuneForm.querySelector(
        '[data-motion-path="feeder.' + side + '.secondary_velocity_pps"]'
      );
      if (!pri || !sec) return;
      const p = Number(pri.value);
      const s = Number(sec.value);
      if (!Number.isFinite(p) || !Number.isFinite(s)) return;
      if (s > p) sec.value = String(p);
      if (p > 3000) pri.value = "3000";
      if (Number(sec.value) > 3000) sec.value = "3000";
      if (p < 0) pri.value = "0";
      if (Number(sec.value) < 0) sec.value = "0";
    });
    ["R", "L"].forEach(function (side) {
      const sw = els.motionTuneForm.querySelector(
        '[data-motion-path="feeder.' + side + '.speed_switch_ms"]'
      );
      if (!sw) return;
      let ms = Number(sw.value);
      if (!Number.isFinite(ms) || ms < 0) sw.value = "0";
      else if (ms > 15000) sw.value = "15000";
    });
  }

  async function saveMotionTune(ev) {
    if (ev && ev.preventDefault) ev.preventDefault();
    const lmInput = document.getElementById("lmMoveMm");
    if (lmInput && lmInput.value.trim() !== "") {
      const snapped = motionSnapMm(lmInput.value.trim());
      if (Number.isFinite(snapped)) {
        lmInput.value = snapped.toFixed(1);
        motionRefreshPuuReadout();
      }
    }
    clampFeedSecondaryInForm();
    const tune = motionTuneFromForm();
    try {
      const res = await fetch("/api/motion/tune", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tune: tune }),
      });
      const data = await res.json();
      if (!data.ok) {
        pushLocalEvent(data.error || "No se guardaron ajustes Motion.", "error");
        return;
      }
      motionTuneDirty = false;
      motionApplyScale(data);
      if (data.tune) motionFormFromTune(data.tune);
      pushLocalEvent("Ajustes Motion guardados.");
      const pushed = await sendMotionOp("set_tune", { tune: data.tune });
      if (pushed && pushed.sent === false) {
        setMotionHint(pushed.reason || "Guardado en disco; sin puerto Motion para enviar al MCU.");
      } else if (pushed && pushed.command_ok === false) {
        pushLocalEvent(
          "Guardado en disco, pero Motion no aplicó set_tune (drives). El debounce se reenvía en cada alimentación.",
          "error"
        );
        setMotionHint("Disco OK; MCU no confirmó set_tune.");
      }
    } catch (err) {
      pushLocalEvent("Sin conexión al guardar ajustes Motion.", "error");
    }
  }

  async function runMotionButton(btn) {
    if (parametrosCalibOnly && btn.closest("#calScaleBlock, #calFeedersBlock")) return;
    const op = btn.getAttribute("data-motion-op");
    if (!op) return;
    flashButton(btn);
    const extra = {};
    if (op === "lmguide_servo") {
      const on = btn.getAttribute("aria-pressed") !== "true";
      extra.on = on;
      const data = await sendMotionOp(op, extra);
      if (data && data.command_ok === true) latchLmServo(on);
      return;
    }
    if (op === "lmguide_alarm_reset") {
      const data = await sendMotionOp(op);
      if (data && data.command_ok === true) latchLmServo(false);
      return;
    }
    if (op === "feeder_servo") {
      const on = btn.getAttribute("aria-pressed") !== "true";
      extra.on = on;
      const data = await sendMotionOp(op, extra);
      if (data && data.command_ok === true) latchFeederServo(on);
      return;
    }
    if (op === "lmguide_init") {
      const data = await sendMotionOp(op);
      if (data && data.command_ok === true) latchLmServo(true);
      return;
    }
    if (op === "motion_hw_init") {
      if (motionCommandInFlight) {
        await sendMotionOp(op);
        return;
      }
      applyActuatorsStatus({ state: "initializing", stage: "feeder" });
      const data = await sendMotionOp(op);
      if (data && data.command_ok === true) {
        latchLmServo(true);
        latchFeederServo(true);
        applyActuatorsStatus({ state: "online", stage: "ready" });
      } else if (data && data.command_ok === false) {
        applyActuatorsStatus({ state: "offline", stage: "" });
      }
      fetchState();
      return;
    }
    if (op === "lmguide_move" || op === "lmguide_move_home") {
      const forCutAttr = btn.getAttribute("data-for-cut");
      if (forCutAttr != null) {
        extra.for_cut = forCutAttr === "1" || forCutAttr === "true";
      }
    }
    if (op === "lmguide_move") {
      const mmInputId = btn.getAttribute("data-mm-input") || "lmMoveMm";
      const input = document.getElementById(mmInputId);
      const raw = (input && input.value) || "";
      const mm = motionSnapMm(String(raw).trim());
      if (!Number.isFinite(mm)) {
        pushLocalEvent("Escribe la posición del LM Guide en mm.", "error");
        return;
      }
      extra.mm = mm;
      if (input) {
        input.value = mm.toFixed(1);
        if (mmInputId === "lmCalMm") motionRefreshCalPuuReadout();
        else motionRefreshPuuReadout();
      }
    }
    if (op === "feeder_test") {
      extra.side = btn.getAttribute("data-motion-side") || "R";
      const data = await sendMotionOp(op, extra);
      if (data) pollEncoder();
      return;
    }
    if (op === "lmguide_jog") {
      const mm = Math.abs(Number(btn.getAttribute("data-jog-mm") || 0));
      if (!Number.isFinite(mm) || mm === 0) {
        pushLocalEvent("Paso de jog no válido.", "error");
        return;
      }
      extra.jog_mm = mm;
      extra.dir = Number(btn.getAttribute("data-motion-dir") || 1);
    }
    await sendMotionOp(op, extra);
  }

  function motionShowSensorLed(led, side, name, on) {
    if (!led) return;
    const state = led.querySelector(".motion-laser__state");
    const label = on ? "Detectado" : "Sin detección";
    led.classList.toggle("is-on", on);
    if (state && state.textContent !== label) state.textContent = label;
    led.setAttribute("aria-label", name + " lado " + side + (on ? " detectado" : " sin detección"));
  }

  function motionShowEncoder(encoder) {
    ["R", "L"].forEach(function (side) {
      const laserLed = document.getElementById(side === "R" ? "laserLedR" : "laserLedL");
      const materialLed = document.getElementById(
        side === "R" ? "materialLedR" : "materialLedL"
      );
      const sideData = encoder && encoder[side];
      motionShowSensorLed(laserLed, side, "Láser", !!(sideData && sideData.laser === true));
      if (materialLed) {
        const matOn = !!(sideData && sideData.material === true);
        const stateEl = materialLed.querySelector(".motion-laser__state");
        const label = matOn ? "Presente" : "Ausente";
        materialLed.classList.toggle("is-on", matOn);
        if (stateEl && stateEl.textContent !== label) stateEl.textContent = label;
        materialLed.setAttribute(
          "aria-label",
          "Material lado " + side + (matOn ? " presente" : " ausente")
        );
      }
    });
  }

  async function pollEncoder() {
    if (document.getElementById("checklistHolguraIndicators")) {
      syncChecklistHolguraIndicators(lastPrefeederStatus);
    }
    if (motionEncPollBusy || motionCommandInFlight) return;
    motionEncPollBusy = true;
    try {
      const data = await readMotionStatus();
      checklistMotionReading = validMotionEncoder(data);
      if (document.getElementById("checklistHolguraIndicators")) {
        syncChecklistHolguraIndicators(lastPrefeederStatus);
      }
      if (data && data.ok && data.sent) {
        lastMotionSnap = {
          lm_homed: data.lm_homed,
          encoder: data.encoder || null,
        };
        motionShowEncoder(data.encoder);
        if (typeof data.lm_servo_on === "boolean") latchLmServo(data.lm_servo_on);
        if (data.feeder_servo_on) {
          const rOn = data.feeder_servo_on.R === true;
          const lOn = data.feeder_servo_on.L === true;
          if (data.feeder_servo_on.R != null || data.feeder_servo_on.L != null) {
            latchFeederServo(rOn && lOn);
          }
        }
        if (data.actuators) applyActuatorsStatus(data.actuators);
      } else {
        motionShowEncoder(null);
      }
    } catch (err) {
      checklistMotionReading = null;
      motionShowEncoder(null);
      if (document.getElementById("checklistHolguraIndicators")) {
        syncChecklistHolguraIndicators(lastPrefeederStatus);
      }
    } finally {
      motionEncPollBusy = false;
    }
  }

  function setEncoderPoll(on) {
    if (on && motionEncPollTimer) return;
    if (motionEncPollTimer) {
      window.clearInterval(motionEncPollTimer);
      motionEncPollTimer = null;
    }
    if (!on) return;
    pollEncoder();
    motionEncPollTimer = window.setInterval(pollEncoder, 400);
  }

  function setCalibMachineBlocksLocked(locked) {
    ["calScaleBlock", "calFeedersBlock"].forEach(function (id) {
      const block = document.getElementById(id);
      if (!block) return;
      block.classList.toggle("is-locked", locked);
      if (locked) {
        block.setAttribute("inert", "");
        block.setAttribute("aria-disabled", "true");
        block.title = "Disponible desde Parámetros";
      } else {
        block.removeAttribute("inert");
        block.removeAttribute("aria-disabled");
        block.removeAttribute("title");
      }
      block.querySelectorAll("button, input, select, textarea").forEach(function (el) {
        el.disabled = locked;
      });
    });
    if (!locked && latestProcessState && typeof syncCalFeederBusy === "function") {
      syncCalFeederBusy(latestProcessState);
    }
  }

  function setParametrosCalibOnly(on) {
    parametrosCalibOnly = !!on;
    els.settingsTabs.forEach(function (btn) {
      const isCal = btn.dataset.tab === "calibracion";
      btn.disabled = parametrosCalibOnly && !isCal;
      btn.setAttribute("aria-disabled", btn.disabled ? "true" : "false");
    });
    if (els.parametrosModalTitle) {
      els.parametrosModalTitle.textContent = parametrosCalibOnly
        ? "Calibración de parámetros"
        : "Parámetros";
    }
    if (els.parametrosModalBack) {
      els.parametrosModalBack.setAttribute(
        "aria-label",
        parametrosCalibOnly ? "Volver" : "Volver a configuración"
      );
    }
    setCalibMachineBlocksLocked(parametrosCalibOnly);
  }

  function activateSettingsTab(tabId) {
    if (parametrosCalibOnly && tabId !== "calibracion") {
      tabId = "calibracion";
    }
    els.settingsTabs.forEach(function (btn) {
      const active = btn.dataset.tab === tabId;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    els.settingsTabPanels.forEach(function (panel) {
      const active = panel.dataset.tabPanel === tabId;
      panel.classList.toggle("is-active", active);
      panel.hidden = !active;
    });
    setEncoderPoll(tabId === "motion");
    setPlcPoll(tabId === "plc");
    setPrefeederPoll(tabId === "prefeeder");
    if (tabId === "conexion") {
      loadSerialPorts();
    }
    if (tabId === "cycle" || tabId === "calibracion") {
      loadCycleConfig();
    }
    if (tabId === "motion" || tabId === "calibracion") {
      loadMotionTune();
    }
    if (tabId === "plc") {
      restorePlcBlowerMs();
    }
    if (tabId === "prefeeder") {
      loadPrefeederTune();
    }
  }

  function checklistModalOpen() {
    return !!(els.checklistModal && !els.checklistModal.hidden);
  }

  function checklistBodyEmpty() {
    return !els.checklistBody || !els.checklistBody.childNodes.length;
  }

  function renderChecklistLoading() {
    if (!els.checklistBody || !checklistModalOpen()) return;
    if (!checklistBodyEmpty() && lastChecklistState) return;
    els.checklistBody.innerHTML = "";
    const hint = document.createElement("p");
    hint.className = "modal__hint";
    hint.textContent = "Cargando revisión de arranque…";
    els.checklistBody.appendChild(hint);
  }

  function scheduleChecklistReload() {
    if (!checklistModalOpen()) return;
    if (checklistLoadRetryTimer) return;
    checklistLoadRetryTimer = window.setTimeout(function () {
      checklistLoadRetryTimer = null;
      if (!checklistModalOpen()) return;
      fetchState().then(function () {
        if (!checklistModalOpen()) return;
        if (lastChecklistState) {
          renderChecklist(lastChecklistState);
          return;
        }
        renderChecklistLoading();
        scheduleChecklistReload();
      });
    }, 400);
  }

  async function fetchState() {
    if (stateFetchInFlight) return stateFetchInFlight;
    const generation = actionStateGeneration;
    const pollId = ++requestedStatePoll;
    stateFetchInFlight = (async function () {
      try {
        const res = await fetch("/api/state");
        const data = await res.json();
        if (data && data.ok && generation === actionStateGeneration && pollId > appliedStatePoll) {
          appliedStatePoll = pollId;
          applyState(data, "poll");
          return data;
        }
        if (checklistModalOpen()) {
          if (lastChecklistState) renderChecklist(lastChecklistState);
          else {
            renderChecklistLoading();
            scheduleChecklistReload();
          }
        }
        return lastChecklistState || latestProcessState || null;
      } catch (err) {
        if (generation === actionStateGeneration && pollId > appliedStatePoll) {
          pushLocalEvent("No se pudo leer el estado de la máquina.", "error");
        }
        if (checklistModalOpen()) {
          if (lastChecklistState) renderChecklist(lastChecklistState);
          else {
            renderChecklistLoading();
            scheduleChecklistReload();
          }
        }
        return lastChecklistState || latestProcessState || null;
      } finally {
        stateFetchInFlight = null;
      }
    })();
    return stateFetchInFlight;
  }

  function labelForAction(action) {
    const labels = {
      start: "Iniciar",
      step_start: "Prueba paso a paso",
      step_next: "Siguiente paso",
      resume: "Reanudar",
      pause: "Pausa",
      stop: "Detener",
      reset: "Reset",
      parametros: "Parámetros",
      calibracion_parametros: "Calibración de parámetros",
      mantenimiento: "Mantenimiento",
      develop: "Develop",
      checklist: "Checklist",
      gross: "Ingeniería",
      purga: "Purga",
      purga_alimentar: "Alimentar",
      purga_limpiar: "Expulsar",
      purga_limpiar_r: "Expulsar R",
      purga_limpiar_l: "Expulsar L",
      purga_continuar: "Continuar",
      purga_terminar: "Terminar",
      purga_detener: "Detener",
      cal_feeder_revisar: "Revisar piezas",
      habilitar_lado: "Seleccionar lado",
      posicion_inicial: "Posición inicial",
      charola_abrir: "Abrir charola",
      charola_vacia: "Charola vacía",
      recovery_confirm_piezas: "Confirmar sensores apagados",
      recovery_confirm_manguera: "Confirmar sensores apagados",
      recovery_invalidate_sensors: "Invalidar sensores",
      recovery_purga_start: "Purgar",
      recovery_retry_purga: "Reintentar sensores",
      recovery_cancel_purga: "Detener purga",
      recovery_skip: "SKIP recuperación",
      recovery_done: "Volver y reanudar",
      recovery_material_liberar: "Liberar piezas",
      recovery_material_liberar_continue: "Continuar",
      recovery_material_expulsar: "Expulsar",
      recovery_material_liberar_helper: "Liberar",
      materialista: "Materialista",
      tecnico: "Técnico",
      jefe: "Jefe de grupo",
      mute_buzzer: "Mute Buzzer",
    };
    return labels[action] || action;
  }

  function syncAndonCallButtons(state) {
    const call = String((state && state.andon_call) || "");
    document.querySelectorAll("[data-andon-call]").forEach(function (btn) {
      const name = btn.getAttribute("data-andon-call") || "";
      const on = !!name && name === call;
      const base =
        btn.getAttribute("data-andon-label") ||
        labelForAction(name) ||
        name;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      if (!on) btn.classList.remove("is-vivid");
      btn.textContent = base;
      btn.title = on
        ? "Clic para apagar llamada " + base
        : "Clic para encender llamada " + base;
    });
    const muted = !!(state && state.andon_buzzer_muted);
    document.querySelectorAll("[data-andon-mute-buzzer]").forEach(function (btn) {
      btn.classList.toggle("is-active", muted);
      btn.setAttribute("aria-pressed", muted ? "true" : "false");
      if (!muted) btn.classList.remove("is-vivid");
      btn.textContent = muted ? "Unmute Buzzer" : "Mute Buzzer";
    });
  }

  function syncCycleStepTestControls(state) {
    const stepMode = !!state.ciclo_paso_a_paso;
    const estado = state.estado || "idle";
    const enCurso = !!state.ciclo_en_curso;
    const rec = state.recovery || {};
    const recStep = String(rec.step || "");
    const recNeedsReset = !!(rec.active && (recStep === "error" || recStep === ""));
    const enError = estado === "error" || !!state.ciclo_error || recNeedsReset;
    const postErrorPurga = !!state.post_error_purga;
    const running = estado === "running";
    const paused = estado === "paused";
    const rutina = !!state.rutina;
    const ch = state.checklist || {};
    const checklistReady = !!ch.ok;

    if (els.cycleStepStart) {
      const modeloOk = hasModeloSeleccionado(state);
      const ordenStep = state.orden || {};
      const ordenStepBloquea =
        currentAppMode(state) !== "develop" &&
        (ordenRefreshing || !!ordenStep.consultando || !!state.lote_terminado ||
          String(ordenStep.status || "sin_orden") !== "cargada");
      els.cycleStepStart.disabled =
        processStopInFlight || !!processActionInFlight ||
        !checklistReady ||
        !modeloOk ||
        ordenStepBloquea ||
        rutina ||
        running ||
        (paused && enCurso) ||
        enError ||
        postErrorPurga;
      els.cycleStepStart.title = !checklistReady
        ? "Completa la revisión de arranque."
        : !modeloOk
          ? "Selecciona un modelo antes de Iniciar."
          : running || (paused && enCurso)
            ? "Hay un ciclo en curso."
            : enError
              ? "Corrige el error y pulsa Reset."
              : postErrorPurga
                ? "Tras un error debes completar la purga."
                : "Inicia una pieza y pausa al terminar cada paso.";
    }
    if (els.cycleStepNext) {
      const canNext =
        !processStopInFlight && !processActionInFlight &&
        stepMode && paused && enCurso && !enError && !rutina && !postErrorPurga;
      els.cycleStepNext.disabled = !canNext;
      els.cycleStepNext.title = canNext
        ? "Ejecuta el siguiente paso y vuelve a pausar."
        : stepMode && running
          ? "Espera a que termine el paso en curso."
          : postErrorPurga
            ? "Tras un error debes completar la purga."
            : "Solo en pausa durante la prueba paso a paso.";
    }
    if (els.cycleStepStop) {
      els.cycleStepStop.disabled = processStopInFlight || !(
        processMotionPending() ||
        (stepMode && (running || paused || enCurso || enError || postErrorPurga))
      );
      els.cycleStepStop.title = els.cycleStepStop.disabled
        ? ""
        : "Detiene la prueba paso a paso.";
    }
    if (els.cycleStepTestHint) {
      if (stepMode && running) {
        els.cycleStepTestHint.textContent =
          state.mensaje || "Ejecutando paso…";
      } else if (stepMode && paused && enCurso && !postErrorPurga) {
        els.cycleStepTestHint.textContent =
          state.mensaje || "Paso listo. Pulsa «Siguiente paso».";
      } else if (stepMode && enError) {
        els.cycleStepTestHint.textContent =
          state.ciclo_error || state.mensaje || "Error en la prueba.";
      } else if (stepMode && postErrorPurga) {
        els.cycleStepTestHint.textContent =
          state.mensaje || "Completa la purga para continuar la prueba.";
      } else {
        els.cycleStepTestHint.textContent =
          "Ejecuta una pieza y se detiene al completar cada paso. Usa «Siguiente paso» para continuar.";
      }
    }
  }

  function processMotionPending() {
    const a = processActionInFlight && processActionInFlight.action;
    return a === "start" || a === "resume" || a === "step_start" || a === "step_next";
  }

  async function sendAction(block, action, extra) {
    const process = block === "proceso";
    const isStop = process && action === "stop";
    const canMove = process && ["start", "resume", "step_start", "step_next"].includes(action);
    const isProcessGate = canMove || (process && action === "reset");
    const busyKey = actionBusyKey(block, action);
    if (isStop) {
      if (processStopInFlight) return { ok: false, busy: true };
      processStopInFlight = true;
      processStopGeneration += 1;
      processActionInFlight = null;
    } else if (isProcessGate && (processStopInFlight || processActionInFlight)) {
      return { ok: false, busy: true };
    } else if (!isProcessGate && isActionBusy(busyKey)) {
      return { ok: false, busy: true };
    }
    if (process && action === "start") {
      if (kanbanUnconfirmed && !kanbanSaving) submitKanbanInput();
      if (kanbanSaving) await kanbanSaveRun;
      if (kanbanStartBlocked()) {
        const kanbanErr = "Confirma el Kanban antes de iniciar.";
        pushLocalEvent(kanbanErr, "error");
        return {ok: false, error: kanbanErr};
      }
    }
    if (canMove) {
      const flushed = await flushCycleParamsIfDirty();
      if (!flushed || flushed.ok !== true) {
        return (
          flushed || {
            ok: false,
            error: "Guarda los parámetros de ciclo antes de continuar.",
          }
        );
      }
    }
    const generation = processStopGeneration;
    const token = isProcessGate ? { action: action } : null;
    if (token) processActionInFlight = token;
    if (!isStop && !isProcessGate) beginActionBusy(busyKey);
    if (isStop || token) refreshProcessGate();
    const payload = Object.assign({ block: block, action: action }, extra || {});
    if (canMove && payload.stop_epoch == null && serverStopEpoch != null) {
      payload.stop_epoch = serverStopEpoch;
    }
    if (canMove && payload.process_session == null && serverProcessSession) {
      payload.process_session = serverProcessSession;
    }
    if (process && action === "start" && payload.expected_cantidad == null) {
      const qty = readKanbanInput();
      if (qty !== null) payload.expected_cantidad = qty;
    }
    try {
      const res = await fetch("/api/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (generation !== processStopGeneration) return { ok: false, obsolete: true };
      if (!res.ok || !data || data.ok !== true) {
        if (!data) throw new Error("Respuesta vacía.");
        if (
          data.need_confirm_side &&
          (action === "start" ||
            action === "resume" ||
            action === "recovery_done")
        ) {
          const side = String(data.need_confirm_side || "").toUpperCase();
          const okSide = window.confirm(
            "¿Continuar solo con el lado " + side + "?"
          );
          if (okSide) {
            if (processActionInFlight === token) processActionInFlight = null;
            if (!isProcessGate) endActionBusy(busyKey);
            return await sendAction(
              block,
              action,
              Object.assign({}, payload, { confirm_single_side: side })
            );
          }
          if (data.state) applyState(data.state);
          return data;
        }
        const errorText = data.error || "Error al registrar acción.";
        pushLocalEvent(errorText, "error");
        if (data.state) applyState(data.state);
        if (canMove && data.state) showActiveError(data.state);
        return data;
      }
      pushLocalEvent("[" + block + "] " + labelForAction(action));
      if (block === "proceso" && PROCESS_ACTIONS.has(action)) {
        lastProcessAction = action;
      }
      if (data.state) applyState(data.state);
      if (
        action === "reset" &&
        data.state &&
        data.state.recovery &&
        data.state.recovery.active &&
        data.state.recovery.step === "piezas"
      ) {
        openRecoveryModal();
      }
      return data;
    } catch (err) {
      if (generation !== processStopGeneration) return { ok: false, obsolete: true };
      pushLocalEvent("Sin conexión con el servidor.", "error");
      return { ok: false, error: "Sin conexión con el servidor." };
    } finally {
      if (token && processActionInFlight === token) processActionInFlight = null;
      if (isStop) processStopInFlight = false;
      if (!isStop && !isProcessGate) endActionBusy(busyKey);
      if (isStop || token) refreshProcessGate();
    }
  }

  function openParametrosUnlocked(tabId, calibOnly) {
    setParametrosCalibOnly(!!calibOnly);
    els.settingsModal.hidden = true;
    els.parametrosModal.hidden = false;
    activateSettingsTab(tabId || (calibOnly ? "calibracion" : "cycle"));
    if (els.parametrosModalClose) els.parametrosModalClose.focus();
  }

  function openParametros(tabId) {
    askParamsPassword(function () {
      openParametrosUnlocked(tabId || "cycle", false);
    });
  }

  function openParametrosCalibracion() {
    openParametrosUnlocked("calibracion", true);
  }

  function closeParametros(reopenSettings) {
    const fromCalibracion = parametrosCalibOnly;
    setEncoderPoll(false);
    setPlcPoll(false);
    setPrefeederPoll(false);
    setParametrosCalibOnly(false);
    els.parametrosModal.hidden = true;
    if (reopenSettings && !fromCalibracion) {
      els.settingsModal.hidden = false;
      els.settingsModalClose.focus();
    } else if (els.btnAppSettings) {
      els.btnAppSettings.focus();
    }
  }

  function clearParamsPasswordError() {
    if (!els.paramsPasswordError) return;
    els.paramsPasswordError.hidden = true;
    els.paramsPasswordError.textContent = "";
  }

  function askParamsPassword(done) {
    paramsPasswordWait = done;
    if (!els.paramsPasswordModal) {
      if (done) done();
      return;
    }
    if (els.paramsPasswordInput) els.paramsPasswordInput.value = "";
    clearParamsPasswordError();
    els.paramsPasswordModal.hidden = false;
    requestAnimationFrame(function () {
      if (els.paramsPasswordInput && els.paramsPasswordModal && !els.paramsPasswordModal.hidden) {
        els.paramsPasswordInput.focus();
        try {
          els.paramsPasswordInput.select();
        } catch (e) {}
      }
    });
  }

  function closeParamsPassword() {
    paramsPasswordWait = null;
    clearParamsPasswordError();
    if (els.paramsPasswordModal) els.paramsPasswordModal.hidden = true;
  }

  function confirmParamsPassword() {
    const typed = els.paramsPasswordInput ? String(els.paramsPasswordInput.value || "") : "";
    if (typed !== PARAMS_PASSWORD) {
      if (els.paramsPasswordError) {
        els.paramsPasswordError.hidden = false;
        els.paramsPasswordError.textContent = "Contraseña incorrecta.";
      }
      if (els.paramsPasswordInput) {
        els.paramsPasswordInput.focus();
        try {
          els.paramsPasswordInput.select();
        } catch (e) {}
      }
      return;
    }
    const done = paramsPasswordWait;
    paramsPasswordWait = null;
    clearParamsPasswordError();
    if (els.paramsPasswordModal) els.paramsPasswordModal.hidden = true;
    if (done) done();
  }

  let serialSyncing = false;
  let serialSaveSeq = 0;
  const serialTesting = {};

  const serialUi = {
    ports: [],
    assign: { motion: "", plc: "", andon: "", prefeeder: "" },
    online: {},
  };

  const SERIAL_MODULES = [
    {
      key: "motion",
      name: "Motion",
      select: function () { return els.selectMotionPort; },
      status: function () { return els.serialMotionStatus; },
      badge: function () { return els.serialMotionBadge; },
      button: function () { return els.btnMotionTest; },
      required: true,
    },
    {
      key: "plc",
      name: "PLC",
      select: function () { return els.selectPlcPort; },
      status: function () { return els.serialPlcStatus; },
      badge: function () { return els.serialPlcBadge; },
      button: function () { return els.btnPlcTest; },
      required: true,
    },
    {
      key: "andon",
      name: "Andon",
      select: function () { return els.selectAndonPort; },
      status: function () { return els.serialAndonStatus; },
      badge: function () { return els.serialAndonBadge; },
      button: function () { return els.btnAndonTest; },
      required: true,
    },
    {
      key: "prefeeder",
      name: "PreAlimentador",
      select: function () { return els.selectPrefeederPort; },
      status: function () { return els.serialPrefeederStatus; },
      badge: function () { return els.serialPrefeederBadge; },
      button: function () { return els.btnPrefeederTest; },
      required: false,
    },
  ];

  function setLinkStatus(el, text, ok) {
    if (!el) return;
    el.textContent = text;
    el.title = text;
    el.classList.toggle("is-error", ok === false);
    el.classList.toggle("is-ok", ok === true);
    el.classList.toggle("is-offline", ok == null);
  }

  function shortComStatus(state, message) {
    const linkState =
      state === "online" || state === "error" || state === "testing"
        ? state
        : "offline";
    const raw = String(message || "").trim();
    if (linkState === "online") return raw && /E\d{3}/.test(raw) ? raw : "Online";
    if (linkState === "testing") return "Probando…";
    if (linkState === "offline") return "Offline";
    if (/E\d{3}/.test(raw) || (raw && raw.indexOf(":") >= 0 && raw.length > 8)) {
      return raw;
    }
    const msg = raw.toLowerCase();
    if (!msg || msg.indexOf("sin puerto") >= 0) return "Error — sin puerto";
    if (msg.indexOf("ausente") >= 0) return "Error — puerto ausente";
    if (
      msg.indexOf("timeout") >= 0 ||
      msg.indexOf("agotado") >= 0 ||
      msg.indexOf("espera") >= 0 ||
      msg.indexOf("no responde") >= 0 ||
      msg.indexOf("sin respuesta") >= 0
    ) {
      return "Error — tiempo de espera agotado";
    }
    if (msg.indexOf("ocupado") >= 0 || msg.indexOf("busy") >= 0) {
      return "Error — ocupado";
    }
    if (
      msg.indexOf("incorrecto") >= 0 ||
      msg.indexOf("respondió como") >= 0 ||
      msg.indexOf("wrong") >= 0
    ) {
      return "Error — módulo incorrecto";
    }
    if (msg.indexOf("abrir") >= 0 || msg.indexOf("open") >= 0) {
      return "Error — al abrir el puerto";
    }
    if (msg.indexOf("pánico") >= 0 || msg.indexOf("guru") >= 0) {
      return "Error — pánico del MCU";
    }
    if (msg.indexOf("firmware") >= 0 || msg.indexOf("flash") >= 0) {
      return "Error — firmware inválido";
    }
    return raw || "Error";
  }

  function setModuleLinkState(mod, state, detail) {
    const card = document.querySelector(
      '.conexion-module[data-serial-module="' + mod.key + '"]'
    );
    const badge = mod.badge ? mod.badge() : null;
    const linkState = state === "online" || state === "error" || state === "testing"
      ? state
      : "offline";
    if (card) card.setAttribute("data-link-state", linkState);
    if (badge) {
      badge.textContent =
        linkState === "online"
          ? "Online"
          : linkState === "error"
            ? "Error"
            : linkState === "testing"
              ? "Probando"
              : "Offline";
    }
    const text = shortComStatus(linkState, detail);
    const ok =
      linkState === "online" ? true : linkState === "error" ? false : null;
    setLinkStatus(mod.status(), text, ok);
    const statusEl = mod.status();
    if (statusEl) statusEl.title = text;
  }

  function showComErrorInBanner(message) {
    if (!message || !els.statusBanner) return;
    const text = String(message || "").trim();
    els.statusBanner.className =
      "status-banner status-banner--full status-banner--error";
    const parsed = parseRecoveryError("", text);
    const code = String(parsed.code || "").trim().toUpperCase();
    lastBannerErrorCode = code;
    bannerOpenTarget = "conexion";
    const standard = formatErrorStandard(parsed, parsed.code);
    if (els.statusBannerLabel) els.statusBannerLabel.textContent = standard;
    if (els.statusBannerDetail) {
      els.statusBannerDetail.textContent = "";
      els.statusBannerDetail.classList.remove("is-warn");
      els.statusBannerDetail.classList.remove("is-resume-hint");
    }
    if (els.btnOpenRecovery) {
      els.btnOpenRecovery.hidden = false;
      els.btnOpenRecovery.disabled = false;
      els.btnOpenRecovery.textContent = "Abrir";
    }
    pushLocalEvent(text, "error");
  }

  function portsForModule(moduleKey) {
    const mine = serialUi.assign[moduleKey] || "";
    const taken = {};
    SERIAL_MODULES.forEach(function (mod) {
      const port = serialUi.assign[mod.key] || "";
      if (!port || mod.key === moduleKey) return;
      taken[port] = mod.name;
    });
    const out = [];
    const seen = {};
    (serialUi.ports || []).forEach(function (port) {
      if (!port || !port.device || seen[port.device]) return;
      seen[port.device] = true;
      if (taken[port.device] && port.device !== mine) return;
      const online = serialUi.online[moduleKey];
      let label = port.description ? port.device + " — " + port.description : port.device;
      if (mine === port.device && online && online.ok && online.port === port.device) {
        label += " · en línea";
      }
      out.push({ device: port.device, label: label });
    });
    return out;
  }

  function fillOnePortSelect(mod) {
    const select = mod.select();
    if (!select) return;
    const current = serialUi.assign[mod.key] || "";
    select.innerHTML = "";
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "Sin puerto";
    select.appendChild(none);
    portsForModule(mod.key).forEach(function (port) {
      const opt = document.createElement("option");
      opt.value = port.device;
      opt.textContent = port.label;
      select.appendChild(opt);
    });
    if (current && !portIsPresent(current)) {
      const ghost = document.createElement("option");
      ghost.value = current;
      ghost.textContent = current + " — ausente";
      select.appendChild(ghost);
    }
    select.value = current;
    if (select.value !== current) select.value = "";
  }

  function rebuildAllPortSelects() {
    serialSyncing = true;
    try {
      SERIAL_MODULES.forEach(fillOnePortSelect);
    } finally {
      serialSyncing = false;
    }
  }

  function portIsPresent(device) {
    if (!device) return false;
    const want = String(device).toUpperCase();
    return (serialUi.ports || []).some(function (port) {
      return port && String(port.device || "").toUpperCase() === want;
    });
  }

  function paintModuleStatus(mod) {
    if (!mod.status()) return;
    if (serialTesting[mod.key]) {
      setModuleLinkState(mod, "testing");
      return;
    }
    const assign = serialUi.assign[mod.key] || "";
    if (!assign) {
      if (mod.required || mod.key === "prefeeder") {
        const missing = {
          motion: "E041 Motion: No hay puerto seleccionado.",
          plc: "E017 PLC: No hay puerto seleccionado.",
          andon: "E070 Andon: No hay puerto seleccionado.",
          prefeeder: "E090 PreAlimentador: No hay puerto seleccionado.",
        };
        setModuleLinkState(mod, "error", missing[mod.key] || "sin puerto");
      } else {
        setModuleLinkState(mod, "offline");
      }
      return;
    }
    if (!portIsPresent(assign)) {
      const online = serialUi.online[mod.key];
      setModuleLinkState(
        mod,
        "error",
        (online && online.message) || "puerto ausente"
      );
      return;
    }
    const online = serialUi.online[mod.key];
    if (online && online.port === assign) {
      if (online.ok) {
        setModuleLinkState(mod, "online");
      } else {
        setModuleLinkState(mod, "error", online.message || "Error");
      }
      return;
    }
    setModuleLinkState(mod, "offline");
  }

  function paintAllModuleStatus() {
    SERIAL_MODULES.forEach(paintModuleStatus);
  }

  function applyOnlineMap(online) {
    serialUi.online = {};
    if (!online || typeof online !== "object") return;
    Object.keys(online).forEach(function (key) {
      const item = online[key];
      if (!item || typeof item !== "object") return;
      serialUi.online[key] = {
        port: String(item.port || ""),
        ok: !!item.ok,
        message: String(item.message || ""),
      };
    });
  }

  function applySerialPayload(data) {
    if (!data) return;
    if (Array.isArray(data.ports)) serialUi.ports = data.ports;
    serialUi.assign.motion = data.motion || "";
    serialUi.assign.plc = data.plc || "";
    serialUi.assign.prefeeder = data.prefeeder || "";
    serialUi.assign.andon = data.andon || "";
    if (data.online) applyOnlineMap(data.online);
    rebuildAllPortSelects();
    paintAllModuleStatus();
  }

  async function loadSerialPorts() {
    if (!els.selectMotionPort || !els.selectPlcPort || !els.selectAndonPort) return;
    serialSyncing = true;
    try {
      const res = await fetch("/api/serial");
      const data = await res.json();
      applySerialPayload(data);
    } catch (err) {
      if (els.serialMotionStatus) {
        setLinkStatus(els.serialMotionStatus, "No se pudo leer la lista de puertos.", false);
      }
    } finally {
      serialSyncing = false;
    }
  }

  async function saveSerialPorts() {
    if (serialSyncing || !els.selectMotionPort || !els.selectPlcPort || !els.selectAndonPort) return;
    const seq = ++serialSaveSeq;
    const payload = {
      motion: els.selectMotionPort.value,
      plc: els.selectPlcPort.value,
      andon: els.selectAndonPort.value,
      prefeeder: els.selectPrefeederPort ? els.selectPrefeederPort.value : "",
    };
    const prev = {
      motion: serialUi.assign.motion,
      plc: serialUi.assign.plc,
      andon: serialUi.assign.andon,
      prefeeder: serialUi.assign.prefeeder,
    };
    serialUi.assign.motion = payload.motion;
    serialUi.assign.plc = payload.plc;
    serialUi.assign.andon = payload.andon;
    serialUi.assign.prefeeder = payload.prefeeder;
    ["motion", "plc", "andon", "prefeeder"].forEach(function (key) {
      if (prev[key] !== serialUi.assign[key]) delete serialUi.online[key];
    });
    rebuildAllPortSelects();
    paintAllModuleStatus();
    try {
      const res = await fetch("/api/serial", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (seq !== serialSaveSeq) return;
      if (!data.ok) {
        showComErrorInBanner(data.error || "No se pudo guardar el puerto.");
        serialUi.assign.motion = prev.motion;
        serialUi.assign.plc = prev.plc;
        serialUi.assign.andon = prev.andon;
        serialUi.assign.prefeeder = prev.prefeeder;
        rebuildAllPortSelects();
        paintAllModuleStatus();
        return;
      }
      serialUi.assign.motion = data.motion || "";
      serialUi.assign.plc = data.plc || "";
      serialUi.assign.prefeeder = data.prefeeder || "";
      serialUi.assign.andon = data.andon || "";
      if (data.online) applyOnlineMap(data.online);
      rebuildAllPortSelects();
      paintAllModuleStatus();
    } catch (err) {
      if (seq !== serialSaveSeq) return;
      showComErrorInBanner("Sin conexión con el servidor.");
      serialUi.assign.motion = prev.motion;
      serialUi.assign.plc = prev.plc;
      serialUi.assign.andon = prev.andon;
      serialUi.assign.prefeeder = prev.prefeeder;
      rebuildAllPortSelects();
      paintAllModuleStatus();
    }
  }

  function openSettings() {
    els.parametrosModal.hidden = true;
    if (els.mantenimientoModal) els.mantenimientoModal.hidden = true;
    if (els.developModal) els.developModal.hidden = true;
    els.settingsModal.hidden = false;
    syncModeButtons(latestProcessState);
    els.settingsModalClose.focus();
  }

  function closeSettings(opts) {
    els.settingsModal.hidden = true;
    if (opts && opts.skipFocus) return;
    if (els.btnAppSettings) els.btnAppSettings.focus();
  }

  if (els.selectMotionPort) els.selectMotionPort.addEventListener("change", saveSerialPorts);
  if (els.selectPlcPort) els.selectPlcPort.addEventListener("change", saveSerialPorts);
  if (els.selectAndonPort) els.selectAndonPort.addEventListener("change", saveSerialPorts);
  if (els.selectPrefeederPort) els.selectPrefeederPort.addEventListener("change", saveSerialPorts);

  const MOTION_COM_TEST_MS = 22000;
  const DEFAULT_COM_TEST_MS = 16000;

  async function testModuleCom(moduleName) {
    const mod = SERIAL_MODULES.find(function (item) { return item.key === moduleName; });
    if (!mod) return;
    const statusEl = mod.status();
    const button = mod.button();
    if (serialTesting[moduleName]) return;
    serialTesting[moduleName] = true;
    if (button) button.disabled = true;
    setLinkStatus(statusEl, "Probando…", null);
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timeoutMs =
      moduleName === "motion" ? MOTION_COM_TEST_MS : DEFAULT_COM_TEST_MS;
    const timer = controller
      ? setTimeout(function () { controller.abort(); }, timeoutMs)
      : null;
    try {
      const res = await fetch("/api/serial/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ module: moduleName }),
        signal: controller ? controller.signal : undefined,
      });
      const data = await res.json();
      if (data.online) applyOnlineMap(data.online);
      if (data.ok) {
        serialUi.online[moduleName] = {
          port: data.port || serialUi.assign[moduleName] || "",
          ok: true,
          message: data.message || moduleName.toUpperCase() + " en línea.",
        };
        rebuildAllPortSelects();
        paintAllModuleStatus();
        fetchState();
      } else {
        const errMsg =
          data.error ||
          data.detail ||
          (data.diag === "absent"
            ? "COM ausente."
            : data.diag === "busy"
              ? "Puerto ocupado."
              : data.diag === "open_error"
                ? "Error al abrir el puerto."
                : data.diag === "wrong_mcu"
                  ? "MCU incorrecto."
                  : data.diag === "timeout"
                    ? "Timeout de respuesta."
                    : "Sin respuesta.");
        serialUi.online[moduleName] = {
          port: serialUi.assign[moduleName] || "",
          ok: false,
          message: errMsg,
        };
        showComErrorInBanner(errMsg);
        paintAllModuleStatus();
      }
    } catch (err) {
      const aborted = err && err.name === "AbortError";
      const msg = aborted
        ? "Tiempo agotado al probar el puerto."
        : "Sin conexión con el servidor.";
      serialUi.online[moduleName] = {
        port: serialUi.assign[moduleName] || "",
        ok: false,
        message: msg,
      };
      showComErrorInBanner(msg);
      paintAllModuleStatus();
    } finally {
      if (timer) clearTimeout(timer);
      serialTesting[moduleName] = false;
      if (button) button.disabled = false;
      paintModuleStatus(mod);
    }
  }

  let serialTestAllBusy = false;

  async function testAllModuleCom() {
    if (serialTestAllBusy) return;
    serialTestAllBusy = true;
    if (els.btnTestAllPorts) els.btnTestAllPorts.disabled = true;
    try {
      for (let i = 0; i < SERIAL_MODULES.length; i++) {
        const mod = SERIAL_MODULES[i];
        const assign = serialUi.assign[mod.key] || "";
        if (!assign) {
          paintModuleStatus(mod);
          continue;
        }
        await testModuleCom(mod.key);
      }
      pushLocalEvent("Prueba de puertos terminada.");
    } finally {
      serialTestAllBusy = false;
      if (els.btnTestAllPorts) els.btnTestAllPorts.disabled = false;
    }
  }

  if (els.btnRefreshPorts) els.btnRefreshPorts.addEventListener("click", loadSerialPorts);
  if (els.btnTestAllPorts) {
    els.btnTestAllPorts.addEventListener("click", function () {
      testAllModuleCom();
    });
  }
  if (els.btnMotionTest) {
    els.btnMotionTest.addEventListener("click", function () {
      testModuleCom("motion");
    });
  }
  if (els.btnPlcTest) {
    els.btnPlcTest.addEventListener("click", function () {
      testModuleCom("plc");
    });
  }
  if (els.btnAndonTest) {
    els.btnAndonTest.addEventListener("click", function () {
      testModuleCom("andon");
    });
  }
  if (els.btnPrefeederTest) {
    els.btnPrefeederTest.addEventListener("click", function () {
      testModuleCom("prefeeder");
    });
  }
  if (els.btnStopPrefeeder) {
    els.btnStopPrefeeder.addEventListener("click", stopPrefeederOnly);
  }
  if (els.prefeederTuneReload) {
    els.prefeederTuneReload.addEventListener("click", function () {
      prefeederDirty.L = false;
      prefeederDirty.R = false;
      loadPrefeederTune(true);
    });
  }
  if (els.prefeederStatusRefresh) {
    els.prefeederStatusRefresh.addEventListener("click", pollPrefeeder);
  }
  if (els.prefeederTuneForm) {
    els.prefeederTuneForm.querySelectorAll("[data-pf-save]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        const side = btn.getAttribute("data-pf-save");
        if (side === "L" || side === "R") savePrefeederSide(side);
      });
    });
  }

  els.btnAppSettings.addEventListener("click", openSettings);
  els.settingsModalClose.addEventListener("click", closeSettings);
  els.parametrosModalClose.addEventListener("click", function () {
    closeParametros(false);
  });
  els.parametrosModalBack.addEventListener("click", function () {
    closeParametros(true);
  });
  els.settingsModal.addEventListener("click", function (e) {
    if (e.target === els.settingsModal) closeSettings();
  });
  els.parametrosModal.addEventListener("click", function (e) {
    if (e.target === els.parametrosModal) closeParametros(false);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    if (els.recoveryModal && !els.recoveryModal.hidden) {
      closeRecoveryModal();
      return;
    }
    if (els.charolaModal && !els.charolaModal.hidden) {
      closeCharolaModal();
      return;
    }
    if (els.empleadoModal && !els.empleadoModal.hidden) {
      closeEmpleado();
      return;
    }
    if (els.paramsPasswordModal && !els.paramsPasswordModal.hidden) {
      closeParamsPassword();
      return;
    }
    if (els.checklistModal && !els.checklistModal.hidden) {
      closeChecklist();
      return;
    }
    if (els.grossModal && !els.grossModal.hidden) {
      closeGrossModal();
      return;
    }
    if (els.mantenimientoModal && !els.mantenimientoModal.hidden) {
      closeMantenimiento(true);
      return;
    }
    if (els.developModal && !els.developModal.hidden) {
      closeDevelop(true);
      return;
    }
    if (!els.parametrosModal.hidden) {
      closeParametros(true);
      return;
    }
    if (!els.settingsModal.hidden) closeSettings();
  });

  if (els.btnOpenRecovery) {
    els.btnOpenRecovery.addEventListener("click", function () {
      openBannerTarget();
      if (bannerOpenTarget !== "conexion" && !isLinkComError(lastBannerErrorCode)) {
        fetchState();
      }
    });
  }
  if (els.recoveryModalClose) {
    els.recoveryModalClose.addEventListener("click", closeRecoveryModal);
  }
  if (els.recoveryModal) {
    els.recoveryModal.addEventListener("click", function (e) {
      if (e.target === els.recoveryModal) closeRecoveryModal();
    });
  }
  async function submitRecoveryInspection(op, btn) {
    if (recoveryInspectionPending) return;
    recoveryInspectionPending = true;
    const choices = els.recoveryActions ? Array.from(els.recoveryActions.querySelectorAll(
      '[data-recovery="inspect_good"], [data-recovery="inspect_ng"], [data-recovery="inspect_confirm"], [data-recovery="inspect_confirm_cancel"]'
    )).filter(function (choice) { return !choice.disabled; }) : [];
    const confirmInput = document.getElementById("recoveryInspectConfirmInput");
    if (confirmInput) confirmInput.disabled = true;
    choices.forEach(function (choice) { choice.disabled = true; });
    const side = String((btn && btn.getAttribute("data-side")) || "").toUpperCase();
    let applied = false;
    try {
      const response = await sendAction("operacion_manual", "recovery_material_inspect", {
        result: op === "inspect_good" ? "good" : "ng",
        side: side,
      });
      applied = !!(response && response.ok === true);
      if (applied) {
        recoveryInspectConfirm = null;
        recoveryWantOpen = true;
        openRecoveryModal();
      }
      fetchState();
    } finally {
      recoveryInspectionPending = false;
      if (!applied) {
        choices.forEach(function (choice) {
          if (choice.isConnected) choice.disabled = false;
        });
        if (confirmInput && confirmInput.isConnected) {
          confirmInput.disabled = false;
          const confBtn =
            els.recoveryActions &&
            els.recoveryActions.querySelector('[data-recovery="inspect_confirm"]');
          if (confBtn) {
            confBtn.disabled =
              String(confirmInput.value || "").trim() !== "Listo";
          }
        }
      }
      if (latestProcessState && els.recoveryModal && !els.recoveryModal.hidden) {
        recoveryViewKey = "";
        syncRecovery(latestProcessState);
      }
    }
  }

  async function onRecoveryAction(op, btn) {
    if (op === "salir") {
      closeRecoveryModal();
      return;
    }
    if (op === "helper_liberar") {
      await runPlcButton(btn);
      return;
    }
    const markBusy = function () {
      setButtonBusy(btn, true);
    };
    const clearBusy = function () {
      if (btn && btn.isConnected) setButtonBusy(btn, false);
    };
    if (op === "helper_expulsar") {
      markBusy();
      recoveryWantOpen = true;
      const helperSel = els.recoveryActions &&
        els.recoveryActions.querySelector("[data-recovery-helper-side] .is-selected[data-helper-side]");
      const helperSides = String(
        (helperSel && helperSel.getAttribute("data-helper-side")) ||
          recoveryHelperChoice ||
          ""
      ).toUpperCase();
      try {
        await sendAction("operacion_manual", "recovery_material_expulsar", {
          helper_sides: helperSides,
        });
      } finally {
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
        clearBusy();
      }
      return;
    }
    if (op === "helper_all_off") {
      markBusy();
      recoveryWantOpen = true;
      try {
        await sendAction(
          "operacion_manual",
          "recovery_material_liberar_helper"
        );
      } finally {
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
        clearBusy();
      }
      return;
    }
    if (op === "helper_detener") {
      markBusy();
      recoveryWantOpen = true;
      try {
        await sendAction("operacion_manual", "purga_detener");
      } finally {
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
        clearBusy();
      }
      return;
    }
    if (op === "reset") {
      const needHolgura =
        btn && btn.getAttribute("data-recovery-need") === "holgura";
      if (needHolgura && !recoveryHolguraSidesOk()) {
        syncRecoveryHolguraConfirm();
        pushLocalEvent("Holgura sin detección en R/L.", "error");
        return;
      }
      markBusy();
      recoveryWantOpen = true;
      try {
        await sendAction("proceso", "reset");
      } finally {
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
        if (needHolgura) syncRecoveryHolguraConfirm();
        clearBusy();
      }
      return;
    }
    if (op === "liberar") {
      markBusy();
      recoveryWantOpen = true;
      try {
        await sendAction("operacion_manual", "recovery_material_liberar");
      } finally {
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
        clearBusy();
      }
      return;
    }
    if (op === "liberar_continue") {
      if (recoveryMaterialSubmitting) return;
      const liberarCont =
        els.recoveryActions &&
        els.recoveryActions.querySelector('[data-recovery="liberar_continue"]');
      if (liberarCont && liberarCont.disabled) {
        syncRecoveryLaserReading();
        return;
      }
      recoveryMaterialSubmitting = true;
      markBusy();
      recoveryWantOpen = true;
      try {
        await sendAction(
          "operacion_manual",
          "recovery_material_liberar_continue"
        );
      } finally {
        recoveryMaterialSubmitting = false;
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
        clearBusy();
      }
      return;
    }
    if (op === "inspect_confirm_cancel") {
      recoveryInspectConfirm = null;
      if (latestProcessState) {
        recoveryViewKey = "";
        syncRecovery(latestProcessState);
      }
      return;
    }
    if (op === "inspect_confirm") {
      const confirmOp = String(
        (btn && btn.getAttribute("data-inspect-op")) || ""
      );
      if (confirmOp !== "inspect_good" && confirmOp !== "inspect_ng") return;
      const input = document.getElementById("recoveryInspectConfirmInput");
      if (!input || String(input.value || "").trim() !== "Listo") {
        pushLocalEvent('Escribe "Listo" para continuar.', "error");
        return;
      }
      recoveryInspectConfirm = null;
      await submitRecoveryInspection(confirmOp, btn);
      return;
    }
    if (op === "inspect_good" || op === "inspect_ng") {
      const side = String((btn && btn.getAttribute("data-side")) || "").toUpperCase();
      if (!side) {
        pushLocalEvent("Indica el lado a clasificar (R o L).", "error");
        return;
      }
      recoveryInspectConfirm = {
        op: op,
        side: side,
        label:
          op === "inspect_good" ? "Longitud correcta" : "Longitud incorrecta",
      };
      if (latestProcessState && els.recoveryModal && !els.recoveryModal.hidden) {
        recoveryViewKey = "";
        syncRecovery(latestProcessState);
      } else {
        renderRecoveryActions("inspeccion", "");
      }
      return;
    }
    if (op === "material_continue") {
      if (recoveryMaterialSubmitting || !syncRecoveryMaterialReading()) return;
      recoveryMaterialSubmitting = true;
      markBusy();
      syncRecoveryMaterialReading();
      try {
        await sendAction("operacion_manual", "recovery_material_continue");
      } finally {
        recoveryMaterialSubmitting = false;
        clearBusy();
      }
      recoveryMaterialReadingSince = Date.now();
      recoveryMotionReading = null;
      syncRecoveryMaterialReading();
      recoveryWantOpen = true;
      openRecoveryModal();
      await fetchState();
      pollRecoverySensors();
      return;
    }
    if (op === "piezas") {
      if (!els.recoveryModal || els.recoveryModal.dataset.sensorMode !== "laser" ||
          !recoveryLasersClear()) {
        syncRecoveryLaserReading();
        return;
      }
      markBusy();
      try {
        await sendAction("operacion_manual", "recovery_confirm_piezas");
        recoveryWantOpen = true;
        openRecoveryModal();
        await fetchState();
      } finally {
        clearBusy();
      }
      return;
    }
    if (op === "manguera") {
      markBusy();
      try {
        await sendAction("operacion_manual", "recovery_confirm_manguera");
        recoveryWantOpen = true;
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
      } finally {
        clearBusy();
      }
      return;
    }
    if (op === "purga_start") {
      markBusy();
      try {
        await sendAction("operacion_manual", "recovery_purga_start");
        recoveryWantOpen = true;
        recoveryViewKey = "";
        openRecoveryModal();
        await fetchState();
      } finally {
        clearBusy();
      }
      return;
    }
    if (op === "purga_retry") {
      markBusy();
      try {
        await sendAction("operacion_manual", "recovery_retry_purga");
        recoveryWantOpen = true;
        openRecoveryModal();
        await fetchState();
      } finally {
        clearBusy();
      }
      return;
    }
    if (op === "purga_cancel") {
      markBusy();
      try {
        await sendAction("operacion_manual", "recovery_cancel_purga");
        recoveryWantOpen = true;
        openRecoveryModal();
        await fetchState();
      } finally {
        clearBusy();
      }
      return;
    }
    if (op === "skip") {
      askEmpleado(function (empleado) {
        return sendAction("operacion_manual", "recovery_skip", {
          empleado: empleado,
        }).then(function () {
          closeRecoveryModal();
          return fetchState();
        });
      });
      return;
    }
    if (op === "listo") {
      markBusy();
      try {
        const data = await sendAction("operacion_manual", "recovery_done");
        if (data && data.ok === false) {
          recoveryWantOpen = true;
          openRecoveryModal();
          await fetchState();
          return;
        }
        closeRecoveryModal();
        await fetchState();
      } finally {
        clearBusy();
      }
      return;
    }
  }

  if (els.recoverySkipLink) {
    els.recoverySkipLink.addEventListener("click", function () {
      if (els.recoverySkipLink.hidden) return;
      onRecoveryAction("skip", els.recoverySkipLink);
    });
  }
  if (els.recoveryActions) {
    els.recoveryActions.addEventListener("click", function (e) {
      const btn = e.target.closest("[data-recovery]");
      if (!btn || btn.disabled || btn.getAttribute("aria-busy") === "true") return;
      const op = btn.getAttribute("data-recovery");
      flashButton(btn);
      onRecoveryAction(op, btn);
    });
  }

  if (els.checklistModalClose) els.checklistModalClose.addEventListener("click", closeChecklist);
  if (els.checklistModal) {
    els.checklistModal.addEventListener("click", function (e) {
      if (e.target === els.checklistModal) closeChecklist();
    });
  }
  let grossOverlayGuardUntil = 0;
  if (els.grossModalClose) els.grossModalClose.addEventListener("click", closeGrossModal);
  if (els.grossModal) {
    els.grossModal.addEventListener("click", function (e) {
      if (Date.now() < grossOverlayGuardUntil) return;
      if (e.target === els.grossModal) closeGrossModal();
    });
  }
  if (els.mantenimientoModalClose) {
    els.mantenimientoModalClose.addEventListener("click", function () {
      closeMantenimiento(false);
    });
  }
  if (els.mantenimientoModalBack) {
    els.mantenimientoModalBack.addEventListener("click", function () {
      closeMantenimiento(true);
    });
  }
  if (els.mantenimientoModal) {
    els.mantenimientoModal.addEventListener("click", function (e) {
      if (e.target === els.mantenimientoModal) closeMantenimiento(false);
    });
  }
  if (els.developModalClose) {
    els.developModalClose.addEventListener("click", function () {
      closeDevelop(false);
    });
  }
  if (els.developModalBack) {
    els.developModalBack.addEventListener("click", function () {
      closeDevelop(true);
    });
  }
  if (els.developModal) {
    els.developModal.addEventListener("click", function (e) {
      if (e.target === els.developModal) closeDevelop(false);
    });
  }
  if (els.grossRefreshBtn) {
    els.grossRefreshBtn.addEventListener("click", function () {
      loadGrossLog();
    });
  }
  if (els.checklistBody) {
    els.checklistBody.addEventListener("click", function (e) {
      if (e.target.closest("[data-check-pf-hold]")) return;
      const btn = e.target.closest("[data-check]");
      if (!btn || btn.disabled) return;
      const op = btn.getAttribute("data-check");
      if (op === "checklist_detener") {
        flashButton(btn);
        sendAction("proceso", "stop");
        return;
      }
      if (op === "checklist_holgura" &&
          !checklistHolguraReady(freshChecklistPrefeeder(lastPrefeederStatus))) {
        syncChecklistHolguraIndicators(lastPrefeederStatus);
        return;
      }
      const extra = {};
      if (op === "checklist_empezar") {
        const input = document.getElementById("checkEmpleado");
        extra.empleado = input ? input.value.trim() : "";
      }
      if (op === "checklist_medicion") {
        const left = document.getElementById("checkMmL");
        const right = document.getElementById("checkMmR");
        extra.mm_l = left ? left.value : "";
        extra.mm_r = right ? right.value : "";
      }
      if (op === "checklist_com_init") {
        applyActuatorsStatus({ state: "initializing", stage: "feeder" });
        setStatePoll(true);
        if (lastChecklistState) {
          lastChecklistState = Object.assign({}, lastChecklistState, {
            actuators: { state: "initializing", stage: "feeder" },
          });
          checklistViewKey = "";
          renderChecklist(lastChecklistState);
        }
      }
      if (op === "checklist_com_probar") {
        btn.disabled = true;
        const live = document.getElementById("checklistLive");
        if (live) live.textContent = "Probando conexión…";
      }
      if (op === "checklist_aire") {
        runChecklistAirTest(btn, extra);
        return;
      }
      const actionPromise = sendAction("checklist", op, extra);
      if (op === "checklist_com_probar") {
        Promise.resolve(actionPromise).finally(function () {
          if (!btn.isConnected) return;
          const rutina = !!(lastChecklistState && lastChecklistState.rutina);
          btn.disabled = rutina;
        });
      }
    });

  }
  if (els.mantBody) {
    els.mantBody.addEventListener("click", function (e) {
      const btn = e.target.closest("[data-mant]");
      if (!btn || btn.disabled) return;
      const op = btn.getAttribute("data-mant");
      if (op === "reset_side") {
        const side = String(btn.getAttribute("data-side") || "").toUpperCase();
        if (side !== "R" && side !== "L") return;
        mantResetSide = side;
        mantViewKey = "";
        fetchState();
        return;
      }
      if (op === "cancel_reset") {
        mantResetSide = "";
        mantViewKey = "";
        fetchState();
        return;
      }
      if (op === "confirm_reset") {
        const input = document.getElementById("mantEmpleado");
        const empleado = input ? input.value.trim() : "";
        if (!/^\d{5}$/.test(empleado)) {
          pushLocalEvent("El número de empleado son cinco dígitos.", "error");
          return;
        }
        if (mantResetSide !== "R" && mantResetSide !== "L") {
          pushLocalEvent("Indica el lado a resetear (R o L).", "error");
          return;
        }
        const side = mantResetSide;
        (async function () {
          try {
            const res = await fetch("/api/action", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                block: "mantenimiento",
                action: "mantenimiento_reset",
                empleado: empleado,
                side: side,
              }),
            });
            const data = await res.json();
            if (!data.ok) {
              pushLocalEvent(data.error || "No se pudo resetear el contador.", "error");
              if (data.state) applyState(data.state);
              return;
            }
            mantResetSide = "";
            mantViewKey = "";
            pushLocalEvent("[mantenimiento] Contador " + side + " en cero.");
            if (data.state) applyState(data.state);
            else fetchState();
          } catch (err) {
            pushLocalEvent("Sin conexión con el servidor.", "error");
          }
        })();
      }
    });
    els.mantBody.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      if (!e.target || e.target.id !== "mantEmpleado") return;
      e.preventDefault();
      const confirmBtn = els.mantBody.querySelector('[data-mant="confirm_reset"]');
      if (confirmBtn) confirmBtn.click();
    });
  }
  if (els.charolaModalClose) els.charolaModalClose.addEventListener("click", closeCharolaModal);
  if (els.charolaContinuar) els.charolaContinuar.addEventListener("click", confirmCharolaVacia);
  if (els.charolaListoInput) {
    els.charolaListoInput.addEventListener("input", syncCharolaContinuar);
    els.charolaListoInput.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      e.preventDefault();
      if (els.charolaContinuar && !els.charolaContinuar.disabled) {
        confirmCharolaVacia();
      }
    });
  }
  if (els.charolaModal) {
    els.charolaModal.addEventListener("click", function (e) {
      if (e.target === els.charolaModal) closeCharolaModal();
    });
  }
  if (els.empleadoModalClose) els.empleadoModalClose.addEventListener("click", closeEmpleado);
  if (els.empleadoConfirm) els.empleadoConfirm.addEventListener("click", confirmEmpleado);
  if (els.paramsPasswordModalClose) {
    els.paramsPasswordModalClose.addEventListener("click", closeParamsPassword);
  }
  if (els.paramsPasswordConfirm) {
    els.paramsPasswordConfirm.addEventListener("click", confirmParamsPassword);
  }
  if (els.paramsPasswordInput) {
    els.paramsPasswordInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        confirmParamsPassword();
      }
    });
  }
  if (els.paramsPasswordModal) {
    els.paramsPasswordModal.addEventListener("click", function (e) {
      if (e.target === els.paramsPasswordModal) closeParamsPassword();
    });
  }
  if (els.empleadoInput) {
    els.empleadoInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        confirmEmpleado();
      }
    });
  }
  if (els.empleadoModal) {
    els.empleadoModal.addEventListener("click", function (e) {
      if (e.target === els.empleadoModal) closeEmpleado();
    });
  }

  if (els.btnClearEvents) els.btnClearEvents.addEventListener("click", clearEventsLog);

  els.toggleEventsPanel.addEventListener("change", function () {
    setEventsPanelVisible(els.toggleEventsPanel.checked);
  });

  els.settingsTabs.forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.disabled || (parametrosCalibOnly && btn.dataset.tab !== "calibracion")) return;
      activateSettingsTab(btn.dataset.tab);
    });
  });

  if (els.motionTuneForm) {
    els.motionTuneForm.addEventListener("submit", saveMotionTune);
    function markMotionTuneDirty(ev) {
      const t = ev.target;
      if (t && t.hasAttribute && t.hasAttribute("data-motion-path")) {
        motionTuneDirty = true;
      }
    }
    els.motionTuneForm.addEventListener("input", markMotionTuneDirty);
    els.motionTuneForm.addEventListener("change", markMotionTuneDirty);
  }
  if (els.motionTuneReload) {
    els.motionTuneReload.addEventListener("click", function () {
      motionTuneDirty = false;
      loadMotionTune();
    });
  }
  if (els.motionStatusRefresh) {
    els.motionStatusRefresh.addEventListener("click", pollEncoder);
  }
  function bindCycleParamDirty(form) {
    if (!form) return;
    form.addEventListener("submit", saveCycleParams);
    form.addEventListener("input", function (ev) {
      const t = ev.target;
      if (t && t.hasAttribute && t.hasAttribute("data-cycle-param")) {
        cycleParamsDirty = true;
      }
    });
    form.addEventListener("change", function (ev) {
      const t = ev.target;
      if (t && t.hasAttribute && t.hasAttribute("data-cycle-param")) {
        cycleParamsDirty = true;
      }
    });
  }
  bindCycleParamDirty(els.cycleParamsForm);
  bindCycleParamDirty(els.calibracionParamsForm);
  if (els.prefeederTuneForm) {
    els.prefeederTuneForm.addEventListener("input", function (ev) {
      const t = ev.target;
      if (!t || !t.getAttribute) return;
      const side = t.getAttribute("data-pf-side");
      if (side === "L" || side === "R") prefeederDirty[side] = true;
    });
  }
  if (els.plcBlowerMs) {
    els.plcBlowerMs.addEventListener("change", persistPlcBlowerMs);
    els.plcBlowerMs.addEventListener("blur", persistPlcBlowerMs);
  }
  if (els.cycleStepStart) {
    els.cycleStepStart.addEventListener("click", function () {
      sendAction("proceso", "step_start");
    });
  }
  if (els.cycleStepNext) {
    els.cycleStepNext.addEventListener("click", function () {
      sendAction("proceso", "step_next");
    });
  }
  if (els.cycleStepStop) {
    els.cycleStepStop.addEventListener("click", function () {
      sendAction("proceso", "stop");
    });
  }

  const lmMoveMm = document.getElementById("lmMoveMm");
  if (lmMoveMm) {
    lmMoveMm.addEventListener("input", motionRefreshPuuReadout);
    lmMoveMm.addEventListener("change", function () {
      const raw = lmMoveMm.value.trim();
      if (raw === "") return;
      const snapped = motionSnapMm(raw);
      if (!Number.isFinite(snapped)) return;
      lmMoveMm.value = snapped.toFixed(1);
      motionRefreshPuuReadout();
    });
  }

  const lmCalMm = document.getElementById("lmCalMm");
  if (lmCalMm) {
    lmCalMm.addEventListener("input", motionRefreshCalPuuReadout);
    lmCalMm.addEventListener("change", function () {
      const raw = lmCalMm.value.trim();
      if (raw === "") return;
      const snapped = motionSnapMm(raw);
      if (!Number.isFinite(snapped)) return;
      lmCalMm.value = snapped.toFixed(1);
      motionRefreshCalPuuReadout();
    });
  }

  const lmCalibrateBtn = document.getElementById("lmCalibrateBtn");
  if (lmCalibrateBtn) {
    lmCalibrateBtn.addEventListener("click", async function () {
      if (parametrosCalibOnly || lmCalibrateBtn.disabled) return;
      flashButton(lmCalibrateBtn);
      const cmdInput = document.getElementById("lmCalMm");
      const realInput = document.getElementById("lmCalRealMm");
      const mmCmd = motionSnapMm(String((cmdInput && cmdInput.value) || "").trim());
      const mmReal = Number(String((realInput && realInput.value) || "").trim());
      if (!Number.isFinite(mmCmd) || mmCmd < 1) {
        pushLocalEvent("Escribe el mm pedido (mover) para calibrar.", "error");
        return;
      }
      if (!Number.isFinite(mmReal) || mmReal < 1) {
        pushLocalEvent("Escribe el mm real medido para calibrar.", "error");
        return;
      }
      if (motionCommandInFlight) {
        pushLocalEvent(
          "Motion está ejecutando otra orden. Espera a que termine.",
          "error"
        );
        return;
      }
      motionCommandInFlight = true;
      try {
        const res = await fetch("/api/motion/cmd", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            op: "lmguide_calibrate",
            mm_cmd: mmCmd,
            mm_real: mmReal,
          }),
        });
        const data = await res.json();
        if (!data.ok) {
          pushLocalEvent(data.error || "No se pudo calibrar el LM Guide.", "error");
          return;
        }
        motionApplyScale(data);
        if (data.tune) motionFormFromTune(data.tune);
        const oldK = Number(data.steps_per_mm_old);
        const newK = Number(data.steps_per_mm);
        pushLocalEvent(
          "LM Guide calibrado: " +
            mmCmd.toFixed(1) +
            " mm pedido → " +
            mmReal.toFixed(2) +
            " mm real. Escala " +
            (Number.isFinite(oldK) ? oldK.toFixed(6) : "?") +
            " → " +
            (Number.isFinite(newK) ? newK.toFixed(6) : "?") +
            " PUU/mm."
        );
        setMotionHint("Escala LM Guide actualizada.");
      } catch (err) {
        pushLocalEvent("Error al calibrar el LM Guide.", "error");
      } finally {
        motionCommandInFlight = false;
      }
    });
  }

  document
    .querySelectorAll(
      "#motionTuneForm [data-motion-op], #tabPanelCalibracion [data-motion-op]"
    )
    .forEach(function (btn) {
      btn.addEventListener("click", function () {
        runMotionButton(btn);
      });
    });
  if (els.btnInitActuators) {
    els.btnInitActuators.addEventListener("click", function () {
      runMotionButton(els.btnInitActuators);
    });
  }

  const CAL_FEED_IDEAL_MM = 55.0;
  const CAL_FEED_TOL_MM = 0.5;

  function calFeedOkEl(side) {
    return document.querySelector('[data-cal-purge-ok="' + side + '"]');
  }

  function setCalFeedOk(side, status) {
    const el = calFeedOkEl(side);
    if (!el) return;
    el.classList.toggle("is-ok", status === "ok");
    el.classList.toggle("is-bad", status === "bad");
    if (status === "ok") el.textContent = "OK";
    else if (status === "bad") el.textContent = "Fuera";
    else el.textContent = "Pendiente";
  }

  function validateCalFeedMeasured(side) {
    const input = document.getElementById(side === "L" ? "calPurgeMmL" : "calPurgeMmR");
    if (!input) return;
    const raw = String(input.value || "").trim();
    if (raw === "") {
      setCalFeedOk(side, "");
      return;
    }
    const mm = Number(raw);
    if (!Number.isFinite(mm) || mm < 0) {
      setCalFeedOk(side, "bad");
      return;
    }
    const ok = Math.abs(mm - CAL_FEED_IDEAL_MM) <= CAL_FEED_TOL_MM + 1e-9;
    setCalFeedOk(side, ok ? "ok" : "bad");
  }

  ["R", "L"].forEach(function (side) {
    const input = document.getElementById(side === "L" ? "calPurgeMmL" : "calPurgeMmR");
    if (!input) return;
    input.addEventListener("input", function () {
      validateCalFeedMeasured(side);
    });
    input.addEventListener("change", function () {
      const raw = String(input.value || "").trim();
      if (raw === "") return;
      const mm = Number(raw);
      if (!Number.isFinite(mm)) return;
      input.value = (Math.round(mm * 10) / 10).toFixed(1);
      validateCalFeedMeasured(side);
    });
  });

  const calPurgeRevisarBtn = document.getElementById("calPurgeRevisarBtn");
  if (calPurgeRevisarBtn) {
    calPurgeRevisarBtn.addEventListener("click", function () {
      if (parametrosCalibOnly || calPurgeRevisarBtn.disabled) return;
      flashButton(calPurgeRevisarBtn);
      sendAction("calibracion", "cal_feeder_revisar");
    });
  }

  function syncCalFeederBusy(state) {
    const busy =
      !!motionCommandInFlight ||
      state.estado === "running" ||
      !!state.rutina ||
      !!state.rutina_manos;
    ["calPurgeBtnR", "calPurgeBtnL", "calPurgeRevisarBtn"].forEach(function (id) {
      const btn = document.getElementById(id);
      if (btn) btn.disabled = parametrosCalibOnly || busy;
    });
  }

  function plcButton(name) {
    if (!els.plcManualForm) return null;
    return els.plcManualForm.querySelector('[data-plc-name="' + name + '"]');
  }

  function setPlcPressed(btn, on) {
    if (!btn) return;
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.classList.toggle("is-active", !!on);
    if (!on) btn.classList.remove("is-vivid");
    setToggleLabel(btn, on);
  }

  function setPlcHint(text) {
    if (!els.plcEsp32Hint) return;
    els.plcEsp32Hint.hidden = !text;
    els.plcEsp32Hint.textContent = text || "";
  }

  function applyPlcStatus(status) {
    if (!status) return;
    PLC_FAULTS.forEach(function (pair) {
      const el = document.getElementById(pair[0]);
      if (el) el.classList.toggle("is-on", status[pair[1]] === true);
    });
    if (els.plcGraceNote) els.plcGraceNote.hidden = status.boot_grace !== true;
    const blowerBtn = els.plcManualForm
      ? els.plcManualForm.querySelector('[data-plc-op="blower"]')
      : null;
    if (typeof status.blower === "boolean") setPlcPressed(blowerBtn, status.blower);
    PLC_OUTPUTS.forEach(function (pair) {
      if (typeof status[pair[0]] === "boolean") setPlcPressed(plcButton(pair[1]), status[pair[0]]);
    });
    if (
      typeof status.holder === "boolean" &&
      typeof status.encoder === "boolean"
    ) {
      lastPlcOutputs = {
        known: true,
        holder: status.holder,
        encoder: status.encoder,
        gripper: status.gripper === true,
        cutter_r: status.cutter_r === true,
        cutter_l: status.cutter_l === true,
        fault_holder: status.fault_holder === true,
        fault_encoder: status.fault_encoder === true,
        fault_gripper: status.fault_gripper === true,
        fault_cutter: status.fault_cutter === true,
      };
    }
    syncPlcHolderEncoderButton(status);
    syncMotionCuttersButton(status);
    if (document.getElementById("checklistAirIndicators")) {
      const base = lastChecklistState || {};
      syncChecklistAirIndicators(
        Object.assign({}, base, {
          plc_outputs: Object.assign({}, lastPlcOutputs || {}, status, {
            known: true,
          }),
        })
      );
    }
  }

  async function sendPlcOp(op, extra) {
    const body = Object.assign({ op: op }, extra || {});
    try {
      const res = await fetch("/api/plc/cmd", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!data.ok) {
        pushLocalEvent(data.error || "No se armó la orden PLC.", "error");
        return null;
      }
      if (!data.sent) {
        pushLocalEvent(data.reason || "No se envió la orden PLC.", "error");
        return null;
      }
      if (data.command_ok !== true) {
        pushLocalEvent("El MCU PLC no confirmó la orden: " + op, "error");
        return null;
      }
      if (data.sent) {
        pushLocalEvent("PLC: orden enviada.");
        setPlcHint("Listo.");
      } else {
        const reason = data.reason || "No se envió al puerto.";
        pushLocalEvent(reason, "error");
        setPlcHint(reason);
      }
      if (data.status) applyPlcStatus(data.status);
      return data;
    } catch (err) {
      pushLocalEvent("Error al enviar la orden PLC.", "error");
      return null;
    }
  }

  async function runPlcButton(btn) {
    const op = btn.getAttribute("data-plc-op");
    if (!op) return;
    if (btn.dataset.plcBusy === "1") return;
    flashButton(btn);
    if (op === "valve") {
      const name = btn.getAttribute("data-plc-name");
      let on = btn.getAttribute("aria-pressed") !== "true";
      if (name === "holder_encoder") {
        const engaged = plcHolderEncoderEngaged(lastPlcOutputs);
        if (engaged !== null) on = !engaged;
      }
      btn.dataset.plcBusy = "1";
      setPlcPressed(btn, on);
      const data = await sendPlcOp("valve", { name: name, on: on });
      btn.dataset.plcBusy = "0";
      if (!data || data.command_ok !== true) {
        setPlcPressed(btn, !on);
      } else if (data.status) {
        syncPlcHolderEncoderButton(data.status);
      }
      return;
    }
    if (op === "blower") {
      const on = btn.getAttribute("aria-pressed") !== "true";
      btn.dataset.plcBusy = "1";
      if (!on) {
        setPlcPressed(btn, false);
        const dataOff = await sendPlcOp("blower_off");
        btn.dataset.plcBusy = "0";
        if (!dataOff || dataOff.command_ok !== true) setPlcPressed(btn, true);
        return;
      }
      persistPlcBlowerMs();
      const raw = els.plcBlowerMs ? String(els.plcBlowerMs.value).trim() : "";
      let saved = "";
      try {
        saved = localStorage.getItem(STORAGE_PLC_BLOWER_MS) || "";
      } catch (err) {
        saved = "";
      }
      const ms = Number(raw !== "" ? raw : saved || "2000");
      if (!Number.isFinite(ms)) {
        btn.dataset.plcBusy = "0";
        pushLocalEvent("El tiempo del blower tiene que ser un número.", "error");
        return;
      }
      if (els.plcBlowerMs) els.plcBlowerMs.value = String(Math.round(ms));
      persistPlcBlowerMs();
      setPlcPressed(btn, true);
      const dataOn = await sendPlcOp("blower_on", { ms: ms });
      btn.dataset.plcBusy = "0";
      if (!dataOn || dataOn.command_ok !== true) setPlcPressed(btn, false);
      return;
    }
    if (op === "all_off" || op === "reset") {
      await sendPlcOp(op);
    }
  }

  async function pollPlc() {
    try {
      const res = await fetch("/api/plc/status");
      const data = await res.json();
      if (data.ok && data.status) applyPlcStatus(data.status);
    } catch (err) {
    }
  }

  function setPlcPoll(on) {
    if (plcPollTimer) {
      window.clearInterval(plcPollTimer);
      plcPollTimer = null;
    }
    if (!on) return;
    pollPlc();
    plcPollTimer = window.setInterval(pollPlc, 400);
  }

  function setPfHint(text) {
    if (!els.prefeederEsp32Hint) return;
    els.prefeederEsp32Hint.hidden = !text;
    els.prefeederEsp32Hint.textContent = text || "";
  }

  function prefeederStopViewFromPayload(data) {
    if (data && data.prefeeder_stop && typeof data.prefeeder_stop === "object") {
      return data.prefeeder_stop;
    }
    const pf = data && data.state && data.state.prefeeder;
    if (!pf || typeof pf !== "object") return null;
    return {
      confirmed: pf.stop_confirmed === true,
      label: pf.stop_label,
      missing: pf.stop_missing,
    };
  }

  function prefeederStopNoteText(stopView, fallback, allowDetenido) {
    const view = stopView || {};
    const confirmed = view.confirmed === true;
    if (allowDetenido && confirmed) return "Detenido";
    if (typeof view.label === "string" && view.label.trim() && view.label.trim() !== "Detenido") {
      return view.label.trim();
    }
    if (typeof fallback === "string" && fallback.trim() && fallback.trim() !== "Detenido") {
      const text = fallback.trim();
      return text.indexOf("Paro sin confirmar") === 0 ? text : "Paro sin confirmar. " + text;
    }
    if (Array.isArray(view.missing) && view.missing.length) {
      return "Paro sin confirmar. Falta confirmar lado " + view.missing.join("/") + ".";
    }
    return "Paro sin confirmar.";
  }

  async function stopPrefeederOnly() {
    if (pfStopPending) return;
    pfStopPending = true;
    const btn = els.btnStopPrefeeder;
    btn.disabled = true;
    releasePfManualHold();
    try {
      const res = await fetch("/api/prefeeder/cmd", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ op: "stop_prefeeder" }),
      });
      const data = await res.json();
      const stopView = prefeederStopViewFromPayload(data);
      if (data && data.state) applyState(data.state);
      const confirmed = !!(res.ok && data && data.ok === true);
      if (!confirmed) {
        const message = prefeederStopNoteText(
          stopView,
          (data && (data.error || data.message)) || "Paro sin confirmar.",
          false
        );
        pushLocalEvent(message, "error");
        return;
      }
      pushLocalEvent(data.message || "Detenido");
    } catch (err) {
      const message = prefeederStopNoteText(
        null,
        err && err.message ? err.message : "Paro sin confirmar. Sin lectura.",
        false
      );
      pushLocalEvent(message, "error");
    } finally {
      btn.disabled = false;
      pfStopPending = false;
    }
  }

  function prefeederFormFromTune(tune, force) {
    if (!els.prefeederTuneForm || !tune) return;
    const active = document.activeElement;
    const editing = !!(active && els.prefeederTuneForm.contains(active));
    els.prefeederTuneForm.querySelectorAll("[data-pf-side][data-pf-key]").forEach(function (input) {
      const side = input.getAttribute("data-pf-side");
      const key = input.getAttribute("data-pf-key");
      if (!force && (prefeederDirty[side] || (editing && active === input))) return;
      const block = tune[side];
      if (!block || block[key] == null) return;
      input.value = String(block[key]);
    });
  }

  function prefeederSideFromForm(side) {
    const out = {};
    if (!els.prefeederTuneForm) return out;
    els.prefeederTuneForm.querySelectorAll('[data-pf-side="' + side + '"][data-pf-key]').forEach(function (input) {
      const key = input.getAttribute("data-pf-key");
      const raw = input.value.trim();
      if (raw === "") return;
      const num = Number(raw);
      if (!Number.isFinite(num)) return;
      out[key] = num;
    });
    return out;
  }

  function pfPaintBanner(el, sideData, status) {
    if (!el) return;
    if (!sideData || !sideData.online) {
      if (!sideData) {
        el.textContent = "—";
        return;
      }
      const wifi = status && status.wifi;
      const left = status && status.L;
      const right = status && status.R;
      const bothOff = (!left || left.online !== true) && (!right || right.online !== true);
      if (wifi === false) el.textContent = "Maestro sin WiFi";
      else if (bothOff && wifi !== true) el.textContent = "Maestro sin enlace";
      else el.textContent = "Esclavo sin enlace";
      return;
    }
    if (sideData.state === "error" || Number(sideData.fault || 0) > 0) {
      const name = String(sideData.error || "").trim();
      el.textContent = name || "Error";
      return;
    }
    if (sideData.state === "busy") {
      el.textContent = "Busy";
      return;
    }
    el.textContent = "Idle";
  }

  function pfPaintSensor(ledEl, on, faultStyle) {
    if (!ledEl) return;
    const state = ledEl.querySelector(".motion-laser__state, .pf-sensor__state");
    const label = on ? (faultStyle ? "Activo" : "OK") : "—";
    ledEl.classList.toggle("is-on", !!on && !faultStyle);
    ledEl.classList.toggle("is-fault", !!(on && faultStyle));
    if (state) state.textContent = label;
  }

  let lastPrefeederStatusAt = 0;
  let prefeederPollBusy = false;

  function freshChecklistPrefeeder(status) {
    return Date.now() - lastPrefeederStatusAt < SENSOR_MAX_AGE_MS ? status : null;
  }

  function applyPrefeederStatus(status) {
    if (!status) return;
    lastPrefeederStatusAt = Date.now();
    lastPrefeederStatus = status;
    const tuneFromMaster = {};
    ["L", "R"].forEach(function (side) {
      const block = status[side];
      pfPaintBanner(side === "L" ? els.pfBanL : els.pfBanR, block, status);
      const sen = (block && block.sensors) || {};
      pfPaintSensor(document.getElementById("pfCyl" + side), !!sen.cylinder, true);
      pfPaintSensor(document.getElementById("pfHolg" + side), !!sen.holgura, false);
      pfPaintSensor(document.getElementById("pfTens" + side), !!sen.tension, true);
      if (block && block.cfg) tuneFromMaster[side] = block.cfg;
    });
    if (els.prefeederTuneForm && Object.keys(tuneFromMaster).length) {
      prefeederFormFromTune(tuneFromMaster);
    }
    if (
      document.getElementById("checklistHolguraIndicators") ||
      document.getElementById("recoveryHolguraIndicators")
    ) {
      syncChecklistHolguraIndicators(status);
    }
    if (document.getElementById("checklistComResults")) {
      syncChecklistComPrefeederSides(status);
    }
  }

  async function loadPrefeederTune(force) {
    try {
      const res = await fetch("/api/prefeeder/tune");
      const data = await res.json();
      if (data.ok && data.tune) prefeederFormFromTune(data.tune, !!force);
    } catch (err) {
      pushLocalEvent("No se pudo cargar parámetros del PreAlimentador.", "error");
    }
    await pollPrefeeder();
  }

  async function savePrefeederSide(side) {
    const patch = {};
    patch[side] = prefeederSideFromForm(side);
    try {
      const res = await fetch("/api/prefeeder/tune", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tune: patch }),
      });
      const data = await res.json();
      if (!data.ok) {
        pushLocalEvent(data.error || "No se guardó el lado " + side + ".", "error");
        return;
      }
      prefeederDirty[side] = false;
      if (data.tune) prefeederFormFromTune(data.tune, true);
      const pushed = data.pushed && data.pushed[side];
      const applied = data.applied && data.applied[side];
      if (applied === false) {
        setPfHint("No quedó aplicado en el maestro (revisa COM). Los valores no se guardaron en el ESP32.");
        pushLocalEvent(
          "PreAlimentador " + side + ": el maestro no refleja los parámetros guardados.",
          "error"
        );
      } else if (!pushed) {
        setPfHint("Sin respuesta del maestro por serial; no se guardó en el ESP32.");
        pushLocalEvent("No se confirmó el envío al maestro (" + side + ").", "error");
      } else {
        setPfHint("Guardado en el maestro. Solo cambiará con otro Guardar desde el HMI.");
        pushLocalEvent("PreAlimentador " + side + " guardado en el maestro.");
      }
      await pollPrefeeder();
    } catch (err) {
      pushLocalEvent("Error al guardar PreAlimentador " + side + ".", "error");
    }
  }

  function restorePlcBlowerMs() {
    if (!els.plcBlowerMs) return;
    let saved = "";
    try {
      saved = localStorage.getItem(STORAGE_PLC_BLOWER_MS) || "";
    } catch (err) {
      saved = "";
    }
    if (!saved) return;
    const ms = Number(saved);
    if (!Number.isFinite(ms) || ms < 200) return;
    els.plcBlowerMs.value = String(Math.round(ms));
  }

  function persistPlcBlowerMs() {
    if (!els.plcBlowerMs) return;
    const raw = String(els.plcBlowerMs.value).trim();
    const ms = Number(raw);
    if (!Number.isFinite(ms) || ms < 200) return;
    try {
      localStorage.setItem(STORAGE_PLC_BLOWER_MS, String(Math.round(ms)));
    } catch (err) {
    }
  }

  async function pollPrefeeder() {
    if (prefeederPollBusy) return;
    prefeederPollBusy = true;
    try {
      const res = await fetch("/api/prefeeder/status?force=1");
      const data = await res.json();
      if (data.ok === true && data.sent === true && data.status) {
        applyPrefeederStatus(data.status);
      } else {
        lastPrefeederStatusAt = 0;
      }
    } catch (err) {
      lastPrefeederStatusAt = 0;
    } finally {
      prefeederPollBusy = false;
      if (document.getElementById("checklistHolguraIndicators")) {
        syncChecklistHolguraIndicators(lastPrefeederStatus);
      }
    }
  }

  function setPrefeederPoll(on) {
    if (on && pfPollTimer) return;
    if (pfPollTimer) {
      window.clearInterval(pfPollTimer);
      pfPollTimer = null;
    }
    if (!on) return;
    pollPrefeeder();
    pfPollTimer = window.setInterval(pollPrefeeder, 700);
  }

  if (els.plcManualForm) {
    els.plcManualForm.addEventListener("submit", function (ev) {
      ev.preventDefault();
    });
    els.plcManualForm.querySelectorAll("[data-plc-op]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        runPlcButton(btn);
      });
    });
  }

  if (els.motionTuneForm) {
    els.motionTuneForm.querySelectorAll("[data-plc-op]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        runPlcButton(btn);
      });
    });
  }

  if (els.statusBannerActions) {
    els.statusBannerActions.querySelectorAll("[data-plc-op]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        runPlcButton(btn);
      });
    });
  }

  function isOrdenSetupLocked() {
    return true;
  }

  if (els.selectModelo) {
    els.selectModelo.addEventListener("focus", function () {
      if (syncingModelSelect || isOrdenSetupLocked()) return;
      modelComboActive = -1;
      try {
        els.selectModelo.select();
      } catch (e) {
      }
      renderModelComboList("", true);
    });
    els.selectModelo.addEventListener("input", function () {
      if (syncingModelSelect || isOrdenSetupLocked()) return;
      modelComboActive = 0;
      renderModelComboList(els.selectModelo.value, true);
      const hit = findModeloInCatalog(els.selectModelo.value);
      if (hit) syncModeloDesc(hit.modelo);
      else if (els.metricModeloDesc) {
        els.metricModeloDesc.textContent = "";
        els.metricModeloDesc.title = "";
        els.metricModeloDesc.hidden = true;
      }
    });
    els.selectModelo.addEventListener("keydown", function (ev) {
      if (syncingModelSelect || isOrdenSetupLocked()) return;
      const filter = modelComboOpen ? modelComboFilter : els.selectModelo.value;
      const items = filteredModelos(filter);
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        if (!modelComboOpen) renderModelComboList(els.selectModelo.value, true);
        modelComboActive = Math.min(items.length - 1, modelComboActive + 1);
        if (modelComboActive < 0 && items.length) modelComboActive = 0;
        renderModelComboList(filter, true);
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        if (!modelComboOpen) renderModelComboList(els.selectModelo.value, true);
        modelComboActive = Math.max(0, modelComboActive - 1);
        renderModelComboList(filter, true);
      } else if (ev.key === "Enter") {
        ev.preventDefault();
        if (modelComboOpen && modelComboActive >= 0 && items[modelComboActive]) {
          pickModeloFromCombo(items[modelComboActive].modelo);
        } else {
          const typed = String(els.selectModelo.value || "").trim();
          const hit = findModeloInCatalog(typed);
          if (hit) {
            pickModeloFromCombo(hit.modelo);
            return;
          }
          const current = String(
            (latestProcessState && latestProcessState.numero_modelo) || ""
          ).trim();
          if (typed && typed === current) {
            setModelComboOpen(false);
            syncModeloDesc(latestProcessState);
            return;
          }
          clearModeloSelection(true);
        }
      } else if (ev.key === "Escape") {
        setModelComboOpen(false);
      }
    });
    els.selectModelo.addEventListener("blur", function () {
      window.setTimeout(function () {
        if (!els.modelCombo || els.modelCombo.contains(document.activeElement)) return;
        setModelComboOpen(false);
        if (syncingModelSelect || isOrdenSetupLocked()) return;
        const typed = String(els.selectModelo.value || "").trim();
        const hit = findModeloInCatalog(typed);
        if (hit) {
          pickModeloFromCombo(hit.modelo);
          return;
        }
        const current = String(
          (latestProcessState && latestProcessState.numero_modelo) || ""
        ).trim();
        if (typed && typed === current) {
          syncModeloDesc(latestProcessState);
          return;
        }
        clearModeloSelection(true);
      }, 120);
    });
  }

  document.addEventListener("mousedown", function (ev) {
    if (!modelComboOpen || !els.modelCombo) return;
    if (els.modelCombo.contains(ev.target)) return;
    setModelComboOpen(false);
  });

  if (els.metricCantidad) {
    els.metricCantidad.addEventListener("input", function () {
      kanbanEditRevision += 1;
      kanbanUnconfirmed = true;
      setKanbanFeedback("");
      refreshProcessGate();
    });
    els.metricCantidad.addEventListener("change", submitKanbanInput);
    els.metricCantidad.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" || els.metricCantidad.disabled) return;
      e.preventDefault();
      submitKanbanInput();
    });
  }

  if (els.btnActualizarOrden) {
    els.btnActualizarOrden.addEventListener("click", function () {
      refreshWorkOrder();
    });
  }

  if (els.btnModeProduccion) {
    els.btnModeProduccion.addEventListener("click", function () {
      setAppMode("produccion");
    });
  }
  if (els.btnModeDevelop) {
    els.btnModeDevelop.addEventListener("click", function () {
      setAppMode("develop");
    });
  }

  if (els.metricLongitudInput) {
    els.metricLongitudInput.addEventListener("input", function () {
      lengthUnconfirmed = true;
      els.metricLongitudInput.removeAttribute("aria-invalid");
      els.metricLongitudInput.title = "";
    });
    els.metricLongitudInput.addEventListener("change", saveLongitudInput);
    els.metricLongitudInput.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" || els.metricLongitudInput.disabled) return;
      e.preventDefault();
      saveLongitudInput();
    });
  }

  if (els.themeToggle) {
    els.themeToggle.addEventListener("click", toggleTheme);
  }

  function actionButton(action) {
    return document.querySelector('[data-action="' + action + '"]');
  }

  function setButtonOn(btn, on) {
    if (!btn) return;
    btn.classList.toggle("is-active", !!on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.classList.remove("is-vivid");
  }

  function purgeSidesMask(state) {
    const raw = String(
      (state && state.purga_sides) ||
        (state && state.feed_sides) ||
        purgeLaserSides ||
        "LR"
    )
      .trim()
      .toUpperCase()
      .replace(/\s+/g, "")
      .replace(/\+/g, "");
    if (raw === "R" || raw === "L") return raw;
    return "LR";
  }

  function purgeLasersReady(sides) {
    const mask = String(sides || purgeLaserSides || "LR").toUpperCase();
    const needR = mask !== "L";
    const needL = mask !== "R";
    const r = readSensorValue(purgeLaserReading, "R", "laser");
    const l = readSensorValue(purgeLaserReading, "L", "laser");
    if (needR && r !== true) return false;
    if (needL && l !== true) return false;
    return true;
  }

  function syncPurgeContinuarButton() {
    const btn = actionButton("purga_continuar");
    if (!btn || btn.hidden) return;
    const ready = purgeLasersReady(purgeLaserSides);
    const busy =
      purgeActionBusy ||
      isActionBusy(actionBusyKey("operacion_manual", "purga_continuar"));
    btn.disabled = !ready || busy;
    btn.title = busy
      ? "Procesando…"
      : ready
        ? ""
        : purgeLaserSides === "R"
          ? "Alimenta o confirma material en el láser derecho."
          : purgeLaserSides === "L"
            ? "Alimenta o confirma material en el láser izquierdo."
            : "Alimenta o confirma material en ambos láseres.";
  }

  async function pollPurgeLasers() {
    if (purgeLaserPollBusy) {
      syncPurgeContinuarButton();
      return;
    }
    purgeLaserPollBusy = true;
    try {
      const data = await readMotionStatus();
      purgeLaserReading = validMotionEncoder(data);
      syncPurgeContinuarButton();
    } catch (e) {
      purgeLaserReading = null;
      syncPurgeContinuarButton();
    } finally {
      purgeLaserPollBusy = false;
    }
  }

  function setPurgeLaserPoll(on, sides) {
    if (sides) purgeLaserSides = String(sides).toUpperCase();
    if (on) {
      if (!purgeLaserPollTimer) {
        pollPurgeLasers();
        purgeLaserPollTimer = setInterval(pollPurgeLasers, 500);
      } else {
        syncPurgeContinuarButton();
      }
      return;
    }
    if (purgeLaserPollTimer) {
      clearInterval(purgeLaserPollTimer);
      purgeLaserPollTimer = null;
    }
    purgeLaserReading = null;
  }

  function syncRoutine(state) {
    const rutina = state.rutina || "";
    const fase = state.rutina_fase || "";
    const purga = rutina === "purga";
    const rec = state.recovery || {};
    const recStep = String(rec.step || "");
    const recNeedsReset = !!(rec.active && (recStep === "error" || recStep === ""));
    const postErrorPurga = !!state.post_error_purga;
    const recPending = !!((rec.active && recStep !== "listo") || postErrorPurga);
    const enError = state.estado === "error" || !!state.ciclo_error || recNeedsReset;
    const cicloCorriendo = state.estado === "running";
    const purgaBtn = actionButton("purga");
    if (purgaBtn) {
      purgaBtn.disabled = cicloCorriendo || enError || !!rutina;
      setButtonOn(purgaBtn, purga || (postErrorPurga && !enError && !purga));
      purgaBtn.title = enError
        ? "Abre el error y pulsa Reset antes de la purga."
        : postErrorPurga && !purga
          ? "La recuperación guiada hace la purga sola. También puedes hacerla aquí."
          : "";
      if (postErrorPurga && !enError && !purga && !purgaBtn.disabled) {
        purgaBtn.classList.add("is-active");
        purgaBtn.setAttribute("aria-pressed", "true");
      }
    }
    const home = actionButton("posicion_inicial");
    if (home) {
      home.disabled = !!state.rutina_manos || cicloCorriendo || enError ||
        (recPending && !purga) ||
        (!!rutina && (!purga || fase !== "espera"));
      home.title = enError
        ? "Limpia el error con Reset antes de la posición inicial."
        : recPending && !purga
          ? "Completa la recuperación antes de la posición inicial."
          : purga && fase !== "espera"
            ? "La purga todavía se está moviendo."
            : "";
      setButtonOn(home, rutina === "posicion_inicial");
    }
    if (els.statusBannerActions) {
      const singleSide = String(state.single_side_active || "")
        .trim()
        .toUpperCase();
      const recoveryStep = String((state.recovery && state.recovery.step) || "");
      const recoveryActiveUi = !!(
        state.recovery &&
        state.recovery.active &&
        recoveryStep !== "listo"
      );
      const recoveryOwnsPurge = recoveryActiveUi && recoveryStep === "purga";
      const showEnableSide =
        ((singleSide === "R" || singleSide === "L") || !!state.sin_material) &&
        !purga &&
        !enError &&
        !recoveryActiveUi;
      const purgeIdle = purga && fase === "espera";
      const purgeBusy =
        purga &&
        (fase === "segura" ||
          fase === "alimentar" ||
          fase === "limpiar" ||
          fase === "corte");
      purgeLaserSides = purgeSidesMask(state);
      setPurgeLaserPoll(!!(purga && purgeIdle && !recoveryOwnsPurge), purgeLaserSides);
      const showPurge = purga && !recoveryOwnsPurge;
      const showTray = !!state.charola_llena;
      syncCharolaModal(state);
      const habilitarGroup = els.statusBannerActions.querySelector(
        '[data-banner-group="habilitar"]'
      );
      const habilitarOpen = els.statusBannerActions.querySelector(
        '[data-action="habilitar_lado_open"]'
      );
      const habilitarOpenVisible =
        showEnableSide && !(habilitarGroup && !habilitarGroup.hidden);
      els.statusBannerActions.hidden = !(
        showPurge ||
        showTray ||
        showEnableSide
      );
      const helpersGroup = els.statusBannerActions.querySelector(
        '[data-banner-group="helpers"]'
      );
      const bannerSep = els.statusBannerActions.querySelector("[data-banner-sep]");
      if (helpersGroup) helpersGroup.hidden = !showPurge;
      if (bannerSep) bannerSep.hidden = !showPurge;
      if (habilitarOpen) {
        habilitarOpen.hidden = !showEnableSide || (habilitarGroup && !habilitarGroup.hidden);
        habilitarOpen.disabled = !showEnableSide;
      }
      if (habilitarGroup && !showEnableSide) {
        habilitarGroup.hidden = true;
      }
      if (els.statusBannerClose) {
        els.statusBannerClose.hidden = !showPurge;
        els.statusBannerClose.disabled = !purgeIdle;
      }
      els.statusBannerActions
        .querySelectorAll("[data-action], [data-plc-op]")
        .forEach(function (btn) {
          const action = btn.dataset.action || "";
          const trayBtn = action === "charola_abrir";
          const stopBtn = action === "purga_detener";
          const continuarBtn = action === "purga_continuar";
          const alimentarBtn = action === "purga_alimentar";
          const liberarBtn = btn.dataset.plcOp === "valve";
          const enableOpenBtn = action === "habilitar_lado_open";
          const enableApplyBtn = action === "habilitar_lado_apply";
          let show = false;
          if (trayBtn) show = showTray;
          else if (enableOpenBtn) show = showEnableSide && habilitarOpenVisible;
          else if (enableApplyBtn) show = showEnableSide && habilitarGroup && !habilitarGroup.hidden;
          else if (continuarBtn || stopBtn || alimentarBtn || liberarBtn) show = showPurge;
          else show = showPurge;
          btn.hidden = !show;
          if (!show) {
            btn.disabled = true;
            return;
          }
          if (enableApplyBtn) {
            syncBannerSideOptions();
          } else if (trayBtn || enableOpenBtn) {
            btn.disabled = false;
          } else if (stopBtn) {
            btn.disabled = !purgeBusy;
          } else if (liberarBtn) {
            btn.disabled = false;
          } else if (continuarBtn) {
            const contBusy =
              purgeActionBusy ||
              isActionBusy(actionBusyKey("operacion_manual", "purga_continuar"));
            btn.disabled =
              !purgeIdle || !purgeLasersReady(purgeLaserSides) || contBusy;
            if (purgeIdle) syncPurgeContinuarButton();
          } else {
            const actBusy = isActionBusy(
              actionBusyKey("operacion_manual", action)
            );
            btn.disabled = !purgeIdle || actBusy;
          }
        });
      const outs = state.plc_outputs;
      if (outs && outs.known) {
        lastPlcOutputs = {
          known: true,
          holder: outs.holder === true,
          encoder: outs.encoder === true,
          gripper: outs.gripper === true,
          cutter_r: outs.cutter_r === true,
          cutter_l: outs.cutter_l === true,
        };
        syncPlcHolderEncoderButton(lastPlcOutputs);
      }
      setBannerSidePoll(!!(showEnableSide && habilitarGroup && !habilitarGroup.hidden));
    }
    lastChecklistState = state;
    renderChecklist(state);
    renderMantenimiento(state);
  }

  function checkButton(label, op, disabled) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-config";
    btn.textContent = label;
    btn.setAttribute("data-check", op);
    btn.disabled = !!disabled;
    return btn;
  }

  function checklistSection(title) {
    const section = document.createElement("section");
    section.className = "checklist-section";
    const h = document.createElement("h3");
    h.className = "checklist-section__title";
    h.textContent = title;
    section.appendChild(h);
    return section;
  }

  function renderChecklistLog(state) {
    const section = checklistSection("Últimas revisiones");
    const rows = Array.isArray(state.checklist_log) ? state.checklist_log.slice() : [];
    rows.reverse();
    const latest = rows.slice(0, 5);
    if (!latest.length) {
      const empty = document.createElement("p");
      empty.className = "checklist-log-empty";
      empty.textContent = "Sin revisiones registradas todavía.";
      section.appendChild(empty);
      return section;
    }
    const table = document.createElement("div");
    table.className = "checklist-log-table";
    table.setAttribute("role", "table");
    const head = document.createElement("div");
    head.className = "checklist-log-row checklist-log-row--head";
    head.setAttribute("role", "row");
    ["Fecha y hora", "Empleado", "Ciclos R", "Ciclos L"].forEach(function (label) {
      const cell = document.createElement("span");
      cell.className = "checklist-log-cell";
      cell.setAttribute("role", "columnheader");
      cell.textContent = label;
      head.appendChild(cell);
    });
    table.appendChild(head);
    latest.forEach(function (row) {
      const item = document.createElement("div");
      item.className = "checklist-log-row";
      item.setAttribute("role", "row");
      const fecha = document.createElement("span");
      fecha.className = "checklist-log-cell";
      fecha.setAttribute("role", "cell");
      fecha.textContent = row && row.fecha ? String(row.fecha) : "—";
      const emp = document.createElement("span");
      emp.className = "checklist-log-cell";
      emp.setAttribute("role", "cell");
      emp.textContent = row && row.empleado ? String(row.empleado) : "—";
      const cicR = document.createElement("span");
      cicR.className = "checklist-log-cell checklist-log-cell--num";
      cicR.setAttribute("role", "cell");
      const nR = Number(
        row && (row.ciclos_mant_r != null ? row.ciclos_mant_r : row.ciclos_r)
      );
      cicR.textContent = Number.isFinite(nR) ? String(Math.max(0, Math.round(nR))) : "—";
      const cicL = document.createElement("span");
      cicL.className = "checklist-log-cell checklist-log-cell--num";
      cicL.setAttribute("role", "cell");
      const nL = Number(
        row && (row.ciclos_mant_l != null ? row.ciclos_mant_l : row.ciclos_l)
      );
      cicL.textContent = Number.isFinite(nL) ? String(Math.max(0, Math.round(nL))) : "—";
      item.appendChild(fecha);
      item.appendChild(emp);
      item.appendChild(cicR);
      item.appendChild(cicL);
      table.appendChild(item);
    });
    section.appendChild(table);
    return section;
  }

  function renderChecklistSideCounts(state) {
    const section = checklistSection("Revisión de ciclos");
    const grid = document.createElement("div");
    grid.className = "checklist-side-counts";
    [
      { side: "R", label: "Derecho (R)", value: state.ciclos_mant_r },
      { side: "L", label: "Izquierdo (L)", value: state.ciclos_mant_l },
    ].forEach(function (item) {
      const card = document.createElement("div");
      card.className = "checklist-side-count";
      const sideEl = document.createElement("span");
      sideEl.className = "checklist-side-count__side";
      sideEl.textContent = item.label;
      const valueEl = document.createElement("span");
      valueEl.className = "checklist-side-count__value";
      const n = Number(item.value);
      valueEl.textContent = Number.isFinite(n) ? String(Math.max(0, Math.round(n))) : "0";
      card.appendChild(sideEl);
      card.appendChild(valueEl);
      grid.appendChild(card);
    });
    section.appendChild(grid);
    const note = document.createElement("p");
    note.className = "modal__hint checklist-cycles-note";
    note.textContent =
      "A los 10 000 ciclos por lado hay que cambiar la navaja y resetear el contador en Parámetros → Ciclo (Mtto).";
    section.appendChild(note);
    return section;
  }

  function checklistAirSample(view) {
    const ch = (view && view.checklist) || {};
    const sample = ch.aire_sample;
    const outs = (view && view.plc_outputs) || {};
    if (outs && outs.known && (outs.holder === true || outs.encoder === true)) {
      return outs;
    }
    if (sample && typeof sample === "object") return sample;
    if (outs && outs.known) return outs;
    return null;
  }

  function renderChecklistAirIndicators(view) {
    const wrap = document.createElement("div");
    wrap.className = "checklist-air";
    wrap.id = "checklistAirIndicators";

    function row(name, outId, faultId) {
      const r = document.createElement("div");
      r.className = "checklist-air__row";
      const label = document.createElement("span");
      label.className = "checklist-air__name";
      label.textContent = name;
      const out = document.createElement("span");
      out.className = "motion-laser checklist-air__out";
      out.id = outId;
      out.setAttribute("role", "status");
      out.innerHTML =
        '<span class="motion-laser__led" aria-hidden="true"></span>' +
        '<span class="checklist-air__tag">Salida</span>';
      const fault = document.createElement("span");
      fault.className = "motion-laser plc-fault checklist-air__fault";
      fault.id = faultId;
      fault.setAttribute("role", "status");
      fault.innerHTML =
        '<span class="motion-laser__led" aria-hidden="true"></span>' +
        '<span class="checklist-air__tag">Falla</span>';
      r.appendChild(label);
      r.appendChild(out);
      r.appendChild(fault);
      return r;
    }

    wrap.appendChild(row("Holder", "checkAirHolder", "checkAirFaultHolder"));
    wrap.appendChild(row("Encoder", "checkAirEncoder", "checkAirFaultEncoder"));
    return wrap;
  }

  function syncChecklistAirIndicators(view) {
    const sample = checklistAirSample(view) || {};
    const holderOn = sample.holder === true;
    const encoderOn = sample.encoder === true;
    const faultH = sample.fault_holder === true;
    const faultE = sample.fault_encoder === true;
    const elH = document.getElementById("checkAirHolder");
    const elE = document.getElementById("checkAirEncoder");
    const elFH = document.getElementById("checkAirFaultHolder");
    const elFE = document.getElementById("checkAirFaultEncoder");
    if (elH) {
      elH.classList.toggle("is-on", holderOn);
      const tag = elH.querySelector(".checklist-air__tag");
      if (tag) tag.textContent = holderOn ? "Encendido" : "Apagado";
    }
    if (elE) {
      elE.classList.toggle("is-on", encoderOn);
      const tag = elE.querySelector(".checklist-air__tag");
      if (tag) tag.textContent = encoderOn ? "Encendido" : "Apagado";
    }
    if (elFH) elFH.classList.toggle("is-on", faultH);
    if (elFE) elFE.classList.toggle("is-on", faultE);
  }

  function checklistTabPollActive(tabId) {
    const tab = document.querySelector('.modal-tab[data-tab="' + tabId + '"]');
    return !!(tab && tab.classList.contains("is-active"));
  }

  function syncChecklistStepPolls(paso) {
    const wantPlc = paso === 3;
    const wantPf = paso === 2 || paso === 4;
    const wantMotion = paso === 2 || paso === 4 || paso === 5;
    if (wantPlc) setPlcPoll(true);
    else if (!checklistTabPollActive("plc")) setPlcPoll(false);
    if (wantPf) setPrefeederPoll(true);
    else if (!checklistTabPollActive("prefeeder")) setPrefeederPoll(false);
    if (wantMotion) setEncoderPoll(true);
    else if (!checklistTabPollActive("motion")) setEncoderPoll(false);
    if (paso === 2 || paso === 3) setStatePoll(true);
  }

  function paintChecklistLed(el, on, onText, offText) {
    if (!el) return;
    el.classList.toggle("is-on", !!on);
    const tag = el.querySelector(".checklist-sensors__tag, .checklist-air__tag");
    if (tag) tag.textContent = on === null ? "Sin lectura" : on ? onText : offText;
  }

  function renderChecklistSensorRow(name, ledId) {
    const row = document.createElement("div");
    row.className = "checklist-sensors__row";
    const label = document.createElement("span");
    label.className = "checklist-sensors__name";
    label.textContent = name;
    const led = document.createElement("span");
    led.className = "motion-laser checklist-sensors__led";
    led.id = ledId;
    led.setAttribute("role", "status");
    led.innerHTML =
      '<span class="motion-laser__led" aria-hidden="true"></span>' +
      '<span class="checklist-sensors__tag">—</span>';
    row.appendChild(label);
    row.appendChild(led);
    return row;
  }

  function checklistHolguraReady(status) {
    const st = status || {};
    return ["R", "L"].every(function (side) {
      const block = st[side];
      return !!(block && block.online === true && block.sensors &&
        block.sensors.holgura === true &&
        readSensorValue(checklistMotionReading, side, "material") === true);
    });
  }

  function renderHolguraGuidePanel(meta, opts) {
    const options = opts || {};
    const idPrefix = options.idPrefix || "checkHolg";
    const wrapId = options.wrapId || "checklistHolguraIndicators";
    const wrap = document.createElement("div");
    wrap.className = "checklist-sensors checklist-holgura";
    wrap.id = wrapId;
    const layout = document.createElement("div");
    layout.className = "checklist-holgura__layout";
    const ref = document.createElement("figure");
    ref.className = "checklist-holgura__ref";
    const img = document.createElement("img");
    img.src = "/static/img/checklist-holgura.jpg?v=2";
    img.alt = "Límite de holgura: 17 cm sobre el piso (Prefeeder R/L)";
    img.loading = "eager";
    img.decoding = "async";
    const cap = document.createElement("figcaption");
    const lim =
      meta && meta.holgura_limit_cm != null ? meta.holgura_limit_cm : 17;
    cap.textContent =
      "Límite " + lim + " cm desde el piso (R/L).";
    ref.appendChild(img);
    ref.appendChild(cap);
    const sideCol = document.createElement("div");
    sideCol.className = "checklist-holgura__side";
    const sides = document.createElement("div");
    sides.className =
      "checklist-holgura__sides" +
      (options.showInlet ? " checklist-holgura__sides--inlet" : "");
    ["R", "L"].forEach(function (side) {
      const col = document.createElement("div");
      col.className = "checklist-holgura__col";
      col.setAttribute("data-side", side);
      const title = document.createElement("div");
      title.className = "checklist-holgura__col-title";
      title.textContent = "Lado " + side;
      col.appendChild(title);
      col.appendChild(renderChecklistSensorRow("Holgura", idPrefix + side));
      if (options.showInlet) {
        col.appendChild(
          renderChecklistSensorRow("Entrada de material", "checkMaterial" + side)
        );
      }
      const jog = document.createElement("div");
      jog.className = "checklist-jogs checklist-jogs--side";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-feeder";
      btn.setAttribute("data-check-pf-hold", side);
      btn.title = "Mantén pulsado para prealimentar " + side;
      btn.textContent = "Prealimentar";
      paintPfManualButton(btn);
      jog.appendChild(btn);
      col.appendChild(jog);
      sides.appendChild(col);
    });
    sideCol.appendChild(sides);
    layout.appendChild(ref);
    layout.appendChild(sideCol);
    wrap.appendChild(layout);
    return wrap;
  }

  function renderChecklistHolguraPanel(meta) {
    return renderHolguraGuidePanel(meta, {
      wrapId: "checklistHolguraIndicators",
      idPrefix: "checkHolg",
      showInlet: true,
    });
  }

  function ensureRecoveryHolguraPanel(meta) {
    if (!els.recoveryHolguraSlot) return null;
    let panel = document.getElementById("recoveryHolguraIndicators");
    if (!panel) {
      panel = renderHolguraGuidePanel(meta || {}, {
        wrapId: "recoveryHolguraIndicators",
        idPrefix: "recHolg",
      });
      els.recoveryHolguraSlot.innerHTML = "";
      els.recoveryHolguraSlot.appendChild(panel);
    }
    return panel;
  }

  function checklistMotionComOk(ch) {
    const item = ch && ch.com_results && ch.com_results.motion;
    return !!(item && item.ok && !item.skipped);
  }

  function checklistPrefeederLinksOk(ch) {
    const pf = ch && ch.com_results && ch.com_results.prefeeder;
    if (!pf) return false;
    if (pf.skipped) return true;
    const sides = pf.sides || {};
    return ["R", "L"].every(function (side) {
      const info = sides[side] || sides[side.toLowerCase()] || null;
      if (!info || info.watched === false) return true;
      return !!info.online;
    });
  }

  function checklistComReady(ch) {
    return !!(ch && ch.com_ok && checklistPrefeederLinksOk(ch));
  }

  async function runChecklistAirTest(btn, extra) {
    if (checklistAirPending) return;
    checklistAirPending = true;
    checklistAirError = "";
    btn.disabled = true;
    const live = document.getElementById("checklistLive");
    if (live) live.textContent = checklistLiveText(lastChecklistState);
    try {
      const result = await sendAction("checklist", "checklist_aire", extra);
      if (!result || result.ok !== true) {
        checklistAirError = (result && result.error) || "No se pudo completar la prueba de aire.";
      }
    } finally {
      checklistAirPending = false;
      checklistViewKey = "";
      if (lastChecklistState) renderChecklist(lastChecklistState);
    }
  }

  function checklistLiveText(view) {
    if (view && view.checklist && view.checklist.paso === 3 && !view.checklist.aire_ok) {
      if (checklistAirPending) return "Prueba de aire: holder/encoder activos 2 s…";
      if (checklistAirError) return checklistAirError;
    }
    const msg = String((view && view.mensaje) || "").trim();
    if (!msg) return "";
    if (view && view.rutina) return msg;
    if (
      /correcto|listo|continúa|confirmado|completa|ya se puede|posici[oó]n inicial|eje en cero|medidas guardadas|com correctos|inicializaci[oó]n lista/i.test(
        msg
      )
    ) {
      return "";
    }
    return msg;
  }

  function syncChecklistComPrefeederSides(status) {
    const root = document.getElementById("checklistComResults");
    if (!root) return;
    const st = status || lastPrefeederStatus || {};
    ["R", "L"].forEach(function (side) {
      const el = root.querySelector('[data-check-pf-side="' + side + '"]');
      if (!el || el.classList.contains("is-skip")) return;
      const block = st[side];
      el.classList.remove("is-ok", "is-err", "is-idle");
      if (block && block.online) {
        el.textContent = "Enlace OK";
        el.classList.add("is-ok");
      } else if (block) {
        el.textContent = side === "L"
          ? "E094 PreAlimentador L: El lado no respondió."
          : "E097 PreAlimentador R: El lado no respondió.";
        el.classList.add("is-err");
      } else {
        return;
      }
    });
  }

  function paintChecklistComStatus(el, item, masterMode) {
    if (!item) {
      el.textContent = "Sin probar";
      el.classList.add("is-idle");
      return;
    }
    if (item.skipped) {
      el.textContent = "No aplica";
      el.classList.add("is-skip");
      return;
    }
    if (masterMode) {
      if (item.master_ok || item.ok) {
        el.textContent = "Maestro conectado";
        el.classList.add("is-ok");
      } else {
        el.textContent = item.message || "Sin maestro";
        el.classList.add("is-err");
      }
      return;
    }
    if (item.ok) {
      el.textContent = item.message || "Conectado";
      el.classList.add("is-ok");
    } else {
      el.textContent = item.message || "Sin conexión";
      el.classList.add("is-err");
    }
  }

  function paintChecklistPanelDot(el, tone, label) {
    if (!el) return;
    el.classList.remove("is-ok", "is-err", "is-idle", "is-active");
    const cls =
      tone === "ok"
        ? "is-ok"
        : tone === "err"
          ? "is-err"
          : tone === "active"
            ? "is-active"
            : "is-idle";
    el.classList.add(cls);
    el.title = label || "";
    el.setAttribute("aria-label", label || "Estado");
  }

  function renderChecklistComPanel(ch) {
    const wrap = document.createElement("div");
    wrap.className = "checklist-com";
    wrap.id = "checklistComResults";

    const comCol = document.createElement("div");
    comCol.className = "checklist-com__panel";
    const comDot = document.createElement("span");
    comDot.className = "checklist-com__dot";
    comDot.id = "checklistComDot";
    comDot.setAttribute("role", "status");
    comCol.appendChild(comDot);
    const comTitle = document.createElement("div");
    comTitle.className = "checklist-com__title";
    comTitle.textContent = "Conexión";
    comCol.appendChild(comTitle);

    const results = (ch && ch.com_results) || {};
    const modules = [
      { key: "motion", label: "Motion" },
      { key: "plc", label: "PLC" },
      { key: "andon", label: "Andon" },
      { key: "prefeeder", label: "Prealimentador" },
    ];
    modules.forEach(function (mod) {
      const item = results[mod.key];
      if (mod.key === "prefeeder") {
        const block = document.createElement("div");
        block.className = "checklist-com__block";
        const row = document.createElement("div");
        row.className = "checklist-com__row";
        const name = document.createElement("span");
        name.className = "checklist-com__name";
        name.textContent = mod.label;
        const status = document.createElement("span");
        status.className = "checklist-com__status";
        paintChecklistComStatus(status, item, true);
        row.appendChild(name);
        row.appendChild(status);
        block.appendChild(row);
        const branches = document.createElement("div");
        branches.className = "checklist-com__branches";
        ["R", "L"].forEach(function (side) {
          const sideInfo =
            (item && item.sides && item.sides[side]) ||
            (item && item.sides && item.sides[side.toLowerCase()]) ||
            null;
          const brow = document.createElement("div");
          brow.className = "checklist-com__row checklist-com__row--branch";
          const bname = document.createElement("span");
          bname.className = "checklist-com__name";
          bname.textContent = "Prefeeder " + side;
          const bstatus = document.createElement("span");
          bstatus.className = "checklist-com__status";
          bstatus.setAttribute("data-check-pf-side", side);
          if (item && item.skipped) {
            bstatus.textContent = "No aplica";
            bstatus.classList.add("is-skip");
          } else if (!item) {
            bstatus.textContent = "Sin probar";
            bstatus.classList.add("is-idle");
          } else if (!sideInfo) {
            bstatus.textContent = "Sin probar";
            bstatus.classList.add("is-idle");
          } else if (sideInfo.watched === false) {
            bstatus.textContent = "No aplica";
            bstatus.classList.add("is-skip");
          } else if (sideInfo.online) {
            bstatus.textContent = "Enlace OK";
            bstatus.classList.add("is-ok");
          } else if (item.master_ok) {
            bstatus.textContent = side === "L"
              ? "E094 PreAlimentador L: El lado no respondió."
              : "E097 PreAlimentador R: El lado no respondió.";
            bstatus.classList.add("is-err");
          } else {
            bstatus.textContent = item.message || "Sin maestro";
            bstatus.classList.add("is-idle");
          }
          brow.appendChild(bname);
          brow.appendChild(bstatus);
          branches.appendChild(brow);
        });
        block.appendChild(branches);
        comCol.appendChild(block);
        return;
      }
      const row = document.createElement("div");
      row.className = "checklist-com__row";
      const name = document.createElement("span");
      name.className = "checklist-com__name";
      name.textContent = mod.label;
      const status = document.createElement("span");
      status.className = "checklist-com__status";
      paintChecklistComStatus(status, item, false);
      row.appendChild(name);
      row.appendChild(status);
      comCol.appendChild(row);
    });
    if (checklistComReady(ch)) {
      paintChecklistPanelDot(comDot, "ok", "Conexión lista");
    } else if (
      results.motion ||
      results.plc ||
      results.andon ||
      results.prefeeder
    ) {
      const moduleBad =
        ["motion", "plc", "andon", "prefeeder"].some(function (key) {
          const item = results[key];
          return !!(item && !item.ok && !item.skipped);
        }) || !checklistPrefeederLinksOk(ch);
      paintChecklistPanelDot(
        comDot,
        moduleBad ? "err" : "idle",
        moduleBad ? "Conexión con fallas" : "Conexión pendiente"
      );
    } else {
      paintChecklistPanelDot(comDot, "idle", "Conexión pendiente");
    }

    const initCol = document.createElement("div");
    initCol.className = "checklist-com__panel checklist-com__panel--init";
    initCol.id = "checklistInitStages";
    const initDot = document.createElement("span");
    initDot.className = "checklist-com__dot";
    initDot.id = "checklistInitFlag";
    initDot.setAttribute("role", "status");
    initCol.appendChild(initDot);
    const initTitle = document.createElement("div");
    initTitle.className = "checklist-com__title";
    initTitle.textContent = "Inicialización de servos";
    initCol.appendChild(initTitle);
    const stages = document.createElement("ol");
    stages.className = "checklist-com__stages";
    stages.setAttribute("aria-label", "Etapas de inicialización");
    [
      { key: "feeder", label: "Feeder" },
      { key: "lmguide", label: "LM Guide" },
      { key: "home", label: "Home" },
      { key: "ready", label: "Listo" },
    ].forEach(function (stage, idx) {
      const li = document.createElement("li");
      li.className = "checklist-com__stage";
      li.setAttribute("data-stage", stage.key);
      const num = document.createElement("span");
      num.className = "checklist-com__stage-num";
      num.textContent = String(idx + 1);
      const lab = document.createElement("span");
      lab.className = "checklist-com__stage-label";
      lab.textContent = stage.label;
      li.appendChild(num);
      li.appendChild(lab);
      stages.appendChild(li);
    });
    initCol.appendChild(stages);

    wrap.appendChild(comCol);
    wrap.appendChild(initCol);
    syncChecklistInitStages(
      (lastChecklistState && lastChecklistState.actuators) || {},
      ch,
      initCol
    );
    return wrap;
  }

  function syncChecklistInitStages(actuators, ch, rootEl) {
    const root = rootEl || document.getElementById("checklistInitStages");
    if (!root) return;
    const flag =
      root.querySelector("#checklistInitFlag") ||
      document.getElementById("checklistInitFlag");
    const motionOk = checklistMotionComOk(ch);
    let mode = "offline";
    let stageKey = "";
    if (ch && ch.hw_init_ok) {
      mode = "online";
      stageKey = "ready";
    } else {
      const resolved = resolveActuatorsMode(actuators);
      mode = resolved.mode;
      stageKey = resolved.stageKey;
    }
    root.setAttribute("data-init-state", mode);
    root.setAttribute("data-init-stage", stageKey);
    paintActuatorStageList(root, mode, stageKey);
    if (!flag) return;
    if (mode === "online") {
      paintChecklistPanelDot(flag, "ok", "Inicialización lista");
    } else if (mode === "initializing") {
      paintChecklistPanelDot(
        flag,
        "active",
        "En curso: " + actuatorStageLabel(stageKey)
      );
    } else if (motionOk || (ch && ch.com_ok)) {
      paintChecklistPanelDot(flag, "idle", "Inicialización pendiente");
    } else {
      paintChecklistPanelDot(flag, "idle", "Espera conexión de Motion");
    }
  }

  function syncChecklistHolguraIndicators(status) {
    const st = status || lastPrefeederStatus || {};
    const holgR = !!(st.R && st.R.sensors && st.R.sensors.holgura);
    const holgL = !!(st.L && st.L.sensors && st.L.sensors.holgura);
    const fresh = freshChecklistPrefeeder(st);
    function checklistSlacked(side) {
      const block = fresh && fresh[side];
      const value = block && block.online === true && block.sensors && block.sensors.holgura;
      return block && block.online === true && typeof value === "boolean" ? value : null;
    }
    paintChecklistLed(
      document.getElementById("recHolgR"),
      holgR,
      "OK",
      "Sin holgura"
    );
    paintChecklistLed(
      document.getElementById("recHolgL"),
      holgL,
      "OK",
      "Sin holgura"
    );
    syncRecoveryHolguraConfirm();
    paintChecklistLed(
      document.getElementById("checkHolgR"),
      checklistSlacked("R"),
      "Detectado",
      "Sin detección"
    );
    paintChecklistLed(
      document.getElementById("checkHolgL"),
      checklistSlacked("L"),
      "Detectado",
      "Sin detección"
    );
    const btn = document.querySelector(
      '#checklistBody [data-check="checklist_holgura"]'
    );
    if (!btn) return;
    ["R", "L"].forEach(function (side) {
      paintChecklistLed(
        document.getElementById("checkMaterial" + side),
        readSensorValue(checklistMotionReading, side, "material"),
        "Detectado",
        "Sin detección"
      );
    });
    const busyLocked = btn.getAttribute("data-busy") === "1";
    const ready = checklistHolguraReady(fresh) && !busyLocked;
    btn.disabled = !ready;
    btn.classList.toggle("btn-start", ready);
    btn.classList.toggle("btn-config", !ready);
    btn.classList.toggle("is-ready", ready);
  }

  function pfHoldSide(btn) {
    return btn.getAttribute("data-pf-hold") || btn.getAttribute("data-check-pf-hold");
  }

  function paintPfManualButton(btn) {
    const side = pfHoldSide(btn);
    if (side !== "R" && side !== "L") return;
    const status = pfManualStatus[side];
    if (!btn.dataset.pfHoldLabel) btn.dataset.pfHoldLabel = btn.textContent;
    const active = status === "on" || status === "releasing";
    setButtonOn(btn, active);
    btn.setAttribute("aria-busy", status === "starting" || status === "releasing" ? "true" : "false");
    if (status === "unknown") btn.setAttribute("aria-pressed", "mixed");
    else if (active) btn.setAttribute("aria-pressed", "true");
    else btn.setAttribute("aria-pressed", "false");
    const label = btn.dataset.pfHoldLabel;
    if (btn.textContent !== label) btn.textContent = label;
  }

  function setPfManualStatus(side, status) {
    pfManualStatus[side] = status;
    document.querySelectorAll(PF_HOLD_SELECTOR).forEach(paintPfManualButton);
  }

  async function postPfManual(side, on, renew) {
    const controller = new AbortController();
    const timeout = setTimeout(function () { controller.abort(); }, 1500);
    const body = {op: "set_force_feed", side: side, on: on};
    if (renew) body.renew = true;
    try {
      const response = await fetch("/api/prefeeder/cmd", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: controller.signal,
        keepalive: !on,
      });
      const data = await response.json();
      if (!response.ok || data.ok !== true || data.op !== body.op ||
          data.side !== side || data.on !== on) {
        throw new Error(data.error || "El maestro no confirmó la orden.");
      }
    } finally {
      clearTimeout(timeout);
    }
  }

  async function finishPfManualHold(hold) {
    if (hold.finishing) return;
    hold.finishing = true;
    hold.wanted = false;
    clearTimeout(hold.timer);
    setPfManualStatus(hold.side, "releasing");
    try {
      await postPfManual(hold.side, false, false);
      setPfManualStatus(hold.side, "");
    } catch (err) {
      setPfManualStatus(hold.side, "unknown");
      const msg = "PreAlimentador " + hold.side + ": no se confirmó la orden de detener la alimentación manual.";
      pushLocalEvent(msg, "error");
      setPfHint(msg);
    } finally {
      if (pfManualHold === hold) pfManualHold = null;
    }
  }

  async function renewPfManualHold(hold, renew) {
    if (!hold.wanted || !hold.btn.isConnected || document.hidden || hold.btn.closest("[hidden]")) {
      await finishPfManualHold(hold);
      return;
    }
    hold.commandPending = true;
    const startedAt = Date.now();
    try {
      await postPfManual(hold.side, true, renew);
      if (hold.wanted) setPfManualStatus(hold.side, "on");
    } catch (err) {
      if (hold.wanted) {
        const msg = "PreAlimentador " + hold.side + ": " + (err.message || "no se confirmó alimentación manual.");
        pushLocalEvent(msg, "error");
        setPfHint(msg);
      }
      hold.wanted = false;
    } finally {
      hold.commandPending = false;
    }
    if (!hold.wanted) {
      await finishPfManualHold(hold);
      return;
    }
    hold.timer = setTimeout(function () {
      renewPfManualHold(hold, true);
    }, Math.max(0, PF_HOLD_RENEW_MS - (Date.now() - startedAt)));
  }

  function releasePfManualHold(ev) {
    const hold = pfManualHold;
    if (!hold || !hold.wanted || (ev && ev.pointerId !== hold.pointerId)) return;
    hold.wanted = false;
    clearTimeout(hold.timer);
    setPfManualStatus(hold.side, "releasing");
    if (!hold.commandPending) finishPfManualHold(hold);
  }

  function renderChecklist(state) {
    if (!els.checklistModal || els.checklistModal.hidden || !els.checklistBody) return;
    const view = state;
    const ch = view.checklist || {};
    const meta = view.checklist_meta || {};
    const logLen = Array.isArray(view.checklist_log) ? view.checklist_log.length : 0;
    const title = document.getElementById("checklistModalTitle");
    if (title) title.textContent = "Revisión de arranque: Ambos lados";
    const airSample = ch.aire_sample || null;
    const airKey = airSample
      ? [
          airSample.holder,
          airSample.encoder,
          airSample.fault_holder,
          airSample.fault_encoder,
        ].join(",")
      : "";
    const outs = view.plc_outputs || {};
    const outsKey = outs.known
      ? [
          outs.holder,
          outs.encoder,
          outs.fault_holder,
          outs.fault_encoder,
        ].join(",")
      : "";
    const comKey = JSON.stringify(ch.com_results || {});
    const actState = (view.actuators && view.actuators.state) || "";
    const actStage = (view.actuators && view.actuators.stage) || "";
    const key = [
      ch.ok,
      ch.paso,
      ch.empleado,
      ch.com_ok,
      ch.hw_init_ok,
      ch.aire_ok,
      ch.piezas_cortadas,
      ch.mm_l,
      ch.mm_r,
      view.ciclos_mant_r,
      view.ciclos_mant_l,
      logLen,
      view.rutina,
      view.mensaje || "",
      comKey,
      actState,
      actStage,
      airKey,
      outsKey,
    ].join("|");
    const live = document.getElementById("checklistLive");
    const airPanel = document.getElementById("checklistAirIndicators");
    const holgPanel = document.getElementById("checklistHolguraIndicators");
    const initPanel = document.getElementById("checklistInitStages");
    const comPanel = document.getElementById("checklistComResults");
    const pasoNow = ch.ok ? 0 : ch.paso || 1;
    if (key === checklistViewKey && live) {
      live.textContent = checklistLiveText(view);
      if (airPanel) syncChecklistAirIndicators(view);
      if (holgPanel) syncChecklistHolguraIndicators(lastPrefeederStatus);
      if (initPanel) syncChecklistInitStages(view.actuators, ch);
      if (comPanel) syncChecklistComPrefeederSides(lastPrefeederStatus);
      syncChecklistStepPolls(pasoNow);
      return;
    }
    const baseKey = key.split("|").slice(0, -2).join("|");
    const prevBase = checklistViewKey
      ? checklistViewKey.split("|").slice(0, -2).join("|")
      : "";
    if (
      (airPanel || holgPanel || initPanel || comPanel) &&
      live &&
      baseKey &&
      baseKey === prevBase
    ) {
      checklistViewKey = key;
      live.textContent = checklistLiveText(view);
      if (airPanel) syncChecklistAirIndicators(view);
      if (holgPanel) syncChecklistHolguraIndicators(lastPrefeederStatus);
      if (initPanel) syncChecklistInitStages(view.actuators, ch);
      if (comPanel) syncChecklistComPrefeederSides(lastPrefeederStatus);
      syncChecklistStepPolls(pasoNow);
      return;
    }
    checklistViewKey = key;
    const body = els.checklistBody;
    body.innerHTML = "";

    const hint = document.createElement("div");
    hint.className = "modal__hint";
    const liveLine = document.createElement("p");
    liveLine.id = "checklistLive";
    liveLine.className = "modal__hint";
    liveLine.textContent = checklistLiveText(view);
    const actions = document.createElement("div");
    actions.className = "checklist-actions";
    const step = checklistSection("Paso actual");
    const actuatorsBusy =
      !!(view.actuators && view.actuators.state === "initializing");
    const busy = !!view.rutina || actuatorsBusy;
    if (title) title.textContent = "Revisión de arranque";

    if (ch.ok) {
      syncChecklistStepPolls(0);
      step.classList.add("checklist-section--done");
      hint.className = "modal__hint checklist-done__line";
      hint.textContent = ch.empleado
        ? "Revisión completa. Empleado " + ch.empleado + "."
        : "Revisión completa.";
      liveLine.className = "modal__hint checklist-done__line";
      liveLine.textContent = "";
      const back = document.createElement("button");
      back.type = "button";
      back.className = "btn btn-start checklist-done__back";
      back.textContent = "Volver pantalla inicial";
      back.addEventListener("click", function () {
        closeChecklist();
      });
      step.appendChild(hint);
      step.appendChild(back);
      body.appendChild(step);
      body.appendChild(renderChecklistLog(view));
      return;
    }

    const paso = ch.paso || 1;
    syncChecklistStepPolls(paso);
    if (paso === 1) {
      const ciclosR = Number(view.ciclos_mant_r) || 0;
      const ciclosL = Number(view.ciclos_mant_l) || 0;
      const mantBlocked = ciclosR >= 10000 || ciclosL >= 10000;
      const paso1Items = ["Ingresa el número de empleado (5 dígitos)."];
      if (mantBlocked) {
        paso1Items.push(
          "Contador en tope (R: " +
            ciclosR +
            ", L: " +
            ciclosL +
            "). Resetea en Parámetros → Ciclo (Mtto)."
        );
      }
      setChecklistStepHint(hint, 1, 6, paso1Items);
      const field = document.createElement("label");
      field.className = "modal-field";
      field.textContent = "Empleado (5 dígitos)";
      const input = document.createElement("input");
      input.id = "checkEmpleado";
      input.maxLength = 5;
      input.inputMode = "numeric";
      input.autocomplete = "off";
      const cont = checkButton("Continuar", "checklist_empezar", true);
      cont.classList.add("checklist-continue");
      function syncEmpleadoContinue() {
        const raw = String(input.value || "").trim();
        const okEmp = /^\d{5}$/.test(raw);
        const ready = okEmp && !mantBlocked;
        cont.disabled = !ready;
        cont.classList.toggle("btn-start", ready);
        cont.classList.toggle("btn-config", !ready);
        cont.classList.toggle("is-ready", ready);
      }
      input.addEventListener("input", function () {
        input.value = String(input.value || "").replace(/\D/g, "").slice(0, 5);
        syncEmpleadoContinue();
      });
      input.addEventListener("change", syncEmpleadoContinue);
      field.appendChild(input);
      actions.appendChild(cont);
      step.appendChild(hint);
      step.appendChild(field);
      step.appendChild(liveLine);
      step.appendChild(actions);
      body.appendChild(step);
      syncEmpleadoContinue();
      return;
    }
    if (paso === 2) {
      const comReady = checklistComReady(ch);
      setChecklistStepHint(
        hint,
        2,
        6,
        ch.hw_init_ok
          ? ["Pulsa Continuar."]
          : comReady
            ? ["Inicia los servos y el homing."]
            : [
                "Prueba la conexión.",
                "Si falta enlace R/L, corrige y vuelve a probar.",
              ]
      );
      step.appendChild(hint);
      step.appendChild(renderChecklistComPanel(ch));
      actions.appendChild(
        checkButton("Probar conexión", "checklist_com_probar", busy)
      );
      actions.appendChild(
        checkButton(
          "Iniciar servos y realizar homing",
          "checklist_com_init",
          busy || !comReady || !!ch.hw_init_ok
        )
      );
      const paso2Ready = !!(comReady && ch.hw_init_ok) && !busy;
      const contPaso2 = checkButton(
        "Continuar",
        "checklist_com_continuar",
        !paso2Ready
      );
      contPaso2.classList.add("checklist-continue");
      contPaso2.classList.toggle("btn-start", paso2Ready);
      contPaso2.classList.toggle("btn-config", !paso2Ready);
      contPaso2.classList.toggle("is-ready", paso2Ready);
      actions.appendChild(contPaso2);
      step.appendChild(liveLine);
      step.appendChild(actions);
      body.appendChild(step);
      syncChecklistComPrefeederSides(lastPrefeederStatus);
      return;
    }
    if (paso === 3) {
      setChecklistStepHint(
        hint,
        3,
        6,
        ch.aire_ok
          ? ["Pulsa Continuar."]
          : [
              "Pulsa Probar aire.",
              "Se hará una prueba de 2 segundos; espera el resultado.",
            ]
      );
      step.appendChild(hint);
      step.appendChild(renderChecklistAirIndicators(view));
      if (ch.aire_ok && !busy) {
        const contAire = checkButton(
          "Continuar",
          "checklist_aire_continuar",
          false
        );
        contAire.classList.add("checklist-continue", "btn-start", "is-ready");
        contAire.classList.remove("btn-config");
        actions.appendChild(contAire);
      } else {
        const aireBtn = checkButton("Probar aire", "checklist_aire", busy || checklistAirPending);
        aireBtn.classList.add("checklist-aire-run");
        actions.appendChild(aireBtn);
      }
      step.appendChild(liveLine);
      step.appendChild(actions);
      body.appendChild(step);
      syncChecklistAirIndicators(view);
      return;
    }
    if (paso === 4) {
      setChecklistStepHint(hint, 4, 6, [
        "Confirma la holgura en R y L (máx. " +
          ((meta && meta.holgura_limit_cm) || 17) +
          " cm).",
        "Confirma material en ambas entradas.",
        "Prealimenta si hace falta.",
      ]);
      step.appendChild(hint);
      step.appendChild(renderChecklistHolguraPanel(meta));
      const contHolg = checkButton("Continuar", "checklist_holgura", true);
      contHolg.classList.add("checklist-continue");
      if (busy) contHolg.setAttribute("data-busy", "1");
      actions.appendChild(contHolg);
      step.appendChild(liveLine);
      step.appendChild(actions);
      body.appendChild(step);
      syncChecklistHolguraIndicators(lastPrefeederStatus);
      return;
    }
    if (paso === 5) {
      const expectMm = Number(
        meta && meta.piezas_mm != null ? meta.piezas_mm : 200
      );
      const tolMm = Number(
        meta && meta.piezas_tol_mm != null ? meta.piezas_tol_mm : 3
      );
      const expectTxt = expectMm.toFixed(0) + " mm (±" + tolMm.toFixed(0) + ")";
      const cutDone = !!ch.piezas_cortadas;
      setChecklistStepHint(
        hint,
        5,
        6,
        cutDone
          ? ["Anota la medida de cada lado (" + expectTxt + ")."]
          : [
              "Hacer piezas de prueba (" + expectTxt + ").",
              "Primero purga y luego corta, todo en automático.",
            ]
      );
      const measures = document.createElement("div");
      measures.className = "checklist-measures";
      const left = document.createElement("label");
      left.className = "modal-field";
      left.textContent = "Medida L (mm)";
      const inL = document.createElement("input");
      inL.id = "checkMmL";
      inL.inputMode = "decimal";
      inL.disabled = !cutDone || busy;
      inL.placeholder = expectMm.toFixed(0) + " ± " + tolMm.toFixed(0);
      if (cutDone && ch.mm_l != null && Number.isFinite(Number(ch.mm_l))) {
        inL.value = Number(ch.mm_l).toFixed(1);
      }
      left.appendChild(inL);
      const right = document.createElement("label");
      right.className = "modal-field";
      right.textContent = "Medida R (mm)";
      const inR = document.createElement("input");
      inR.id = "checkMmR";
      inR.inputMode = "decimal";
      inR.disabled = !cutDone || busy;
      inR.placeholder = expectMm.toFixed(0) + " ± " + tolMm.toFixed(0);
      if (cutDone && ch.mm_r != null && Number.isFinite(Number(ch.mm_r))) {
        inR.value = Number(ch.mm_r).toFixed(1);
      }
      right.appendChild(inR);
      measures.appendChild(left);
      measures.appendChild(right);
      step.appendChild(hint);
      step.appendChild(measures);
      actions.appendChild(
        checkButton(
          cutDone ? "Piezas de prueba hechas" : "Hacer piezas de prueba",
          "checklist_piezas",
          cutDone || busy
        )
      );
      if (!cutDone && (busy || view.rutina === "checklist")) {
        const stopPiezas = checkButton("Detener", "checklist_detener", false);
        stopPiezas.classList.add("btn-stop");
        stopPiezas.classList.remove("btn-config");
        actions.appendChild(stopPiezas);
      }
      const saveBtn = checkButton(
        "Guardar medición",
        "checklist_medicion",
        true
      );
      saveBtn.classList.add("checklist-continue");
      function pieceMmOk(raw) {
        const mm = Number(String(raw || "").trim());
        if (!Number.isFinite(mm) || !Number.isFinite(expectMm) || expectMm <= 0) {
          return false;
        }
        return Math.abs(mm - expectMm) <= tolMm + 1e-9;
      }
      function syncPiezasSave() {
        const ready =
          cutDone &&
          !busy &&
          pieceMmOk(inL.value) &&
          pieceMmOk(inR.value);
        saveBtn.disabled = !ready;
        saveBtn.classList.toggle("btn-start", ready);
        saveBtn.classList.toggle("btn-config", !ready);
        saveBtn.classList.toggle("is-ready", ready);
      }
      [inL, inR].forEach(function (input) {
        input.addEventListener("input", syncPiezasSave);
        input.addEventListener("change", function () {
          const raw = String(input.value || "").trim();
          const mm = Number(raw);
          if (raw !== "" && Number.isFinite(mm)) {
            input.value = (Math.round(mm * 10) / 10).toFixed(1);
          }
          syncPiezasSave();
        });
      });
      actions.appendChild(saveBtn);
      step.appendChild(liveLine);
      step.appendChild(actions);
      body.appendChild(step);
      syncPiezasSave();
      return;
    }
    // Paso 6 — ciclos
    const maxCiclos =
      meta && meta.max_cycles != null ? Number(meta.max_cycles) : 10000;
    const ciclosR = Number(view.ciclos_mant_r) || 0;
    const ciclosL = Number(view.ciclos_mant_l) || 0;
    const mantBlocked =
      ciclosR >= maxCiclos || ciclosL >= maxCiclos;
    setChecklistStepHint(
      hint,
      6,
      6,
      mantBlocked
        ? [
            "Contador en tope.",
            "Resetea en Parámetros → Ciclo (Mtto) para completar.",
          ]
        : ["Revisa los contadores R/L y confirma."]
    );
    step.appendChild(hint);
    step.appendChild(renderChecklistSideCounts(view));
    const contCiclos = checkButton(
      "Confirmar y completar",
      "checklist_ciclos_confirmar",
      busy || mantBlocked
    );
    contCiclos.classList.add("checklist-continue");
    const readyCiclos = !busy && !mantBlocked;
    contCiclos.classList.toggle("btn-start", readyCiclos);
    contCiclos.classList.toggle("btn-config", !readyCiclos);
    contCiclos.classList.toggle("is-ready", readyCiclos);
    actions.appendChild(contCiclos);
    step.appendChild(liveLine);
    step.appendChild(actions);
    body.appendChild(step);
  }

  function openChecklist() {
    checklistViewKey = "";
    if (els.checklistModal) els.checklistModal.hidden = false;
    if (lastChecklistState) {
      renderChecklist(lastChecklistState);
    } else {
      renderChecklistLoading();
    }
    setStatePoll(true);
    fetchState().then(function () {
      if (!checklistModalOpen()) return;
      if (lastChecklistState) {
        renderChecklist(lastChecklistState);
        return;
      }
      renderChecklistLoading();
      scheduleChecklistReload();
    });
  }

  function closeChecklist() {
    if (els.checklistModal) els.checklistModal.hidden = true;
    checklistViewKey = "";
    if (checklistLoadRetryTimer) {
      window.clearTimeout(checklistLoadRetryTimer);
      checklistLoadRetryTimer = null;
    }
    releasePfManualHold();
    syncChecklistStepPolls(0);
    const title = document.getElementById("checklistModalTitle");
    if (title) title.textContent = "Revisión de arranque";
    if (latestProcessState) applyState(latestProcessState, "poll");
  }

  function clearGrossTableBody() {
    if (!els.grossLogView) return;
    Array.from(els.grossLogView.querySelectorAll('[data-gross-row="1"]')).forEach(function (row) {
      row.remove();
    });
  }

  function appendGrossRow(cells, opts) {
    if (!els.grossLogView) return;
    const row = document.createElement("div");
    row.className = "gross-table__row" + ((opts && opts.empty) ? " gross-table__row--empty" : "");
    row.setAttribute("role", "row");
    row.setAttribute("data-gross-row", "1");
    if (opts && opts.empty) {
      const span = document.createElement("span");
      span.textContent = cells[0] || "";
      row.appendChild(span);
      els.grossLogView.appendChild(row);
      return;
    }
    cells.forEach(function (cell, idx) {
      const span = document.createElement("span");
      span.setAttribute("role", "cell");
      if (idx === 2 || idx === 3 || idx === 5 || idx === 6) span.className = "gross-table__cell--num";
      if (idx === 4) {
        span.className = "gross-table__status";
        const st = String(cell || "").toUpperCase();
        if (st === "OPEN") span.classList.add("is-open");
        if (st === "CLOSE") span.classList.add("is-close");
        if (st === "ABORT") span.classList.add("is-abort");
      }
      if (idx === 3 && opts && opts.detail) {
        span.title = opts.detail;
      }
      span.textContent = cell == null || cell === "" ? "—" : String(cell);
      row.appendChild(span);
    });
    els.grossLogView.appendChild(row);
  }

  let grossRowsCache = null;
  let grossLoadSeq = 0;

  function renderGrossRows(rows) {
    clearGrossTableBody();
    if (!rows || !rows.length) {
      appendGrossRow(["Sin registros todavía."], { empty: true });
      return;
    }
    rows.forEach(function (row) {
      const detailParts = [];
      if (row.pieces_r || row.pieces_l) {
        detailParts.push("R " + (row.pieces_r || "0") + " · L " + (row.pieces_l || "0"));
      }
      if (row.pending) detailParts.push("Pendiente " + row.pending);
      if (row.qty_target) detailParts.push("Objetivo " + row.qty_target);
      appendGrossRow(
        [
          row.fecha,
          row.item,
          row.longitud,
          row.qty,
          row.status,
          row.tiempo || row.minutos,
          row.ct,
        ],
        { detail: detailParts.join(" · ") }
      );
    });
  }

  async function loadGrossLog() {
    if (!els.grossLogView) return;
    const seq = ++grossLoadSeq;
    if (!grossRowsCache || !grossRowsCache.length) {
      clearGrossTableBody();
      appendGrossRow(["Cargando…"], { empty: true });
    }
    try {
      const res = await fetch("/api/gross-time?limit=20", { cache: "no-store" });
      const data = await res.json().catch(function () { return {}; });
      if (seq !== grossLoadSeq) return;
      if (!data.ok) {
        if (!grossRowsCache || !grossRowsCache.length) {
          clearGrossTableBody();
          appendGrossRow([data.error || "No se pudo leer gross.log"], { empty: true });
        }
        return;
      }
      const rows = Array.isArray(data.rows) ? data.rows : [];
      grossRowsCache = rows;
      renderGrossRows(rows);
    } catch (err) {
      if (seq !== grossLoadSeq) return;
      if (!grossRowsCache || !grossRowsCache.length) {
        clearGrossTableBody();
        appendGrossRow(["Error al consultar el reporte de ingeniería."], { empty: true });
      }
    }
  }

  function openGrossModal() {
    grossOverlayGuardUntil = Date.now() + 400;
    if (els.grossModal) els.grossModal.hidden = false;
    if (grossRowsCache && grossRowsCache.length) {
      renderGrossRows(grossRowsCache);
    }
    loadGrossLog();
    if (els.grossModalClose) {
      try { els.grossModalClose.focus(); } catch (err) { /* ignore */ }
    }
  }

  function closeGrossModal() {
    if (els.grossModal) els.grossModal.hidden = true;
  }

  function mantLastResetBySide(state) {
    const last = { R: null, L: null };
    const rows = Array.isArray(state.mantenimiento_log) ? state.mantenimiento_log : [];
    rows.forEach(function (row) {
      const side = row && row.side ? String(row.side).toUpperCase() : "";
      if (side !== "R" && side !== "L") return;
      last[side] = row;
    });
    return last;
  }

  function renderMantLog(state) {
    const section = checklistSection("Registro de resets");
    const rows = Array.isArray(state.mantenimiento_log) ? state.mantenimiento_log.slice() : [];
    rows.reverse();
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "checklist-log-empty";
      empty.textContent = "Sin resets registrados todavía.";
      section.appendChild(empty);
      return section;
    }
    const list = document.createElement("ul");
    list.className = "checklist-log-list mant-log-list";
    rows.forEach(function (row) {
      const item = document.createElement("li");
      item.className = "checklist-log-item mant-log-item";
      const fecha = document.createElement("span");
      fecha.textContent = row && row.fecha ? String(row.fecha) : "—";
      const side = document.createElement("span");
      side.textContent = row && row.side ? String(row.side) : "—";
      const emp = document.createElement("span");
      emp.textContent = row && row.empleado ? String(row.empleado) : "—";
      const ciclos = document.createElement("span");
      const n = Number(row && row.ciclos);
      ciclos.textContent = Number.isFinite(n) ? String(Math.max(0, Math.round(n))) : "—";
      item.appendChild(fecha);
      item.appendChild(side);
      item.appendChild(emp);
      item.appendChild(ciclos);
      list.appendChild(item);
    });
    section.appendChild(list);
    return section;
  }

  function mantErrorLabel(row) {
    if (row && row.label) return String(row.label);
    const code = row && row.code ? String(row.code) : "";
    return code || "—";
  }

  function mantErrorCountRows(state) {
    const raw = state.error_counts;
    if (Array.isArray(raw)) return raw.slice();
    if (raw && typeof raw === "object") {
      return Object.keys(raw).map(function (code) {
        return {
          code: code,
          label: String(code),
          count: Number(raw[code]) || 0,
        };
      });
    }
    return [];
  }

  function renderMantErrorHistory(state) {
    const section = checklistSection("Historial de errores");
    const rows = Array.isArray(state.error_history) ? state.error_history.slice() : [];
    rows.reverse();
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "checklist-log-empty";
      empty.textContent = "Sin errores registrados todavía.";
      section.appendChild(empty);
      return section;
    }
    const table = document.createElement("div");
    table.className = "checklist-log-table mant-error-hist";
    const head = document.createElement("div");
    head.className = "checklist-log-row checklist-log-row--head mant-error-hist__row";
    const headNum = document.createElement("span");
    headNum.className = "checklist-log-cell--num mant-error-hist__n";
    headNum.textContent = "#";
    const headCode = document.createElement("span");
    headCode.className = "mant-error-label";
    headCode.textContent = "Código";
    const headFecha = document.createElement("span");
    headFecha.className = "mant-error-hist__fecha";
    headFecha.textContent = "Fecha";
    const headHora = document.createElement("span");
    headHora.className = "mant-error-hist__hora";
    headHora.textContent = "Hora";
    head.appendChild(headNum);
    head.appendChild(headCode);
    head.appendChild(headFecha);
    head.appendChild(headHora);
    table.appendChild(head);
    rows.forEach(function (row, idx) {
      const item = document.createElement("div");
      item.className = "checklist-log-row mant-error-hist__row";
      const num = document.createElement("span");
      num.className = "checklist-log-cell--num mant-error-hist__n";
      num.textContent = String(idx + 1);
      const label = document.createElement("span");
      label.className = "mant-error-label";
      label.textContent = mantErrorLabel(row);
      const fecha = document.createElement("span");
      fecha.className = "mant-error-hist__fecha";
      fecha.textContent = row && row.fecha ? String(row.fecha) : "—";
      const hora = document.createElement("span");
      hora.className = "mant-error-hist__hora";
      hora.textContent = row && row.hora ? String(row.hora) : "—";
      item.appendChild(num);
      item.appendChild(label);
      item.appendChild(fecha);
      item.appendChild(hora);
      table.appendChild(item);
    });
    section.appendChild(table);
    return section;
  }

  function renderMantErrorCounts(state) {
    const section = checklistSection("Errores por código");
    const items = mantErrorCountRows(state).sort(function (a, b) {
      const nb = Number(b && b.count) || 0;
      const na = Number(a && a.count) || 0;
      if (nb !== na) return nb - na;
      return String((a && a.code) || "").localeCompare(String((b && b.code) || ""));
    });
    if (!items.length) {
      const empty = document.createElement("p");
      empty.className = "checklist-log-empty";
      empty.textContent = "Sin conteos todavía.";
      section.appendChild(empty);
      return section;
    }
    const table = document.createElement("div");
    table.className = "checklist-log-table mant-error-counts";
    const head = document.createElement("div");
    head.className = "checklist-log-row checklist-log-row--head mant-error-counts__row";
    const headCode = document.createElement("span");
    headCode.className = "mant-error-label";
    headCode.textContent = "Código";
    const headN = document.createElement("span");
    headN.className = "checklist-log-cell--num mant-error-counts__n";
    headN.textContent = "Veces";
    head.appendChild(headCode);
    head.appendChild(headN);
    table.appendChild(head);
    items.forEach(function (row) {
      const item = document.createElement("div");
      item.className = "checklist-log-row mant-error-counts__row";
      const labelEl = document.createElement("span");
      labelEl.className = "mant-error-label";
      labelEl.textContent = mantErrorLabel(row);
      const nEl = document.createElement("span");
      nEl.className = "checklist-log-cell--num mant-error-counts__n";
      const n = Number(row && row.count);
      nEl.textContent = Number.isFinite(n) ? String(Math.max(0, Math.round(n))) : "0";
      item.appendChild(labelEl);
      item.appendChild(nEl);
      table.appendChild(item);
    });
    section.appendChild(table);
    return section;
  }

  function renderMantSideCounts(state) {
    const section = checklistSection("Contadores por lado");
    const grid = document.createElement("div");
    grid.className = "checklist-side-counts";
    const last = mantLastResetBySide(state);
    [
      { side: "R", label: "Derecho (R)", value: state.ciclos_mant_r },
      { side: "L", label: "Izquierdo (L)", value: state.ciclos_mant_l },
    ].forEach(function (item) {
      const card = document.createElement("div");
      card.className = "checklist-side-count mant-side-count";
      const sideEl = document.createElement("span");
      sideEl.className = "checklist-side-count__side";
      sideEl.textContent = item.label;
      const valueEl = document.createElement("span");
      valueEl.className = "checklist-side-count__value";
      const n = Number(item.value);
      valueEl.textContent = Number.isFinite(n) ? String(Math.max(0, Math.round(n))) : "0";
      const lastEl = document.createElement("span");
      lastEl.className = "mant-side-count__last";
      const lastRow = last[item.side];
      lastEl.textContent = lastRow && lastRow.fecha
        ? "Último reset: " + String(lastRow.fecha)
        : "Sin reset registrado";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-config";
      btn.textContent = "Resetear " + item.side;
      btn.setAttribute("data-mant", "reset_side");
      btn.setAttribute("data-side", item.side);
      btn.disabled = mantResetSide === "R" || mantResetSide === "L";
      card.appendChild(sideEl);
      card.appendChild(valueEl);
      card.appendChild(lastEl);
      card.appendChild(btn);
      grid.appendChild(card);
    });
    section.appendChild(grid);
    const note = document.createElement("p");
    note.className = "modal__hint";
    note.textContent =
      "Piezas buenas por lado desde el último reset. A los 10 000 ciclos por lado hay que resetear y reemplazar la navaja de ese lado.";
    section.appendChild(note);
    return section;
  }

  function renderMantResetForm(side) {
    const section = checklistSection("Confirmar reset " + side);
    const field = document.createElement("label");
    field.className = "modal-field";
    field.setAttribute("for", "mantEmpleado");
    field.textContent = "Empleado (5 dígitos)";
    const input = document.createElement("input");
    input.id = "mantEmpleado";
    input.inputMode = "numeric";
    input.maxLength = 5;
    input.autocomplete = "off";
    field.appendChild(input);
    const hint = document.createElement("p");
    hint.className = "modal__hint";
    hint.textContent =
      "Confirma el reset del lado " +
      side +
      " con tu número de empleado. Cancelar o cerrar conserva el contador.";
    const actions = document.createElement("div");
    actions.className = "checklist-actions";
    const confirm = document.createElement("button");
    confirm.type = "button";
    confirm.className = "btn btn-start";
    confirm.textContent = "Confirmar reset " + side;
    confirm.setAttribute("data-mant", "confirm_reset");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "btn btn-secondary";
    cancel.textContent = "Cancelar";
    cancel.setAttribute("data-mant", "cancel_reset");
    actions.appendChild(confirm);
    actions.appendChild(cancel);
    section.appendChild(field);
    section.appendChild(hint);
    section.appendChild(actions);
    return section;
  }

  function isMantenimientoVisible() {
    return !!(
      els.mantenimientoModal &&
      !els.mantenimientoModal.hidden &&
      els.mantBody
    );
  }

  function openMantenimiento() {
    if (!els.mantenimientoModal) return;
    if (els.settingsModal) els.settingsModal.hidden = true;
    els.mantenimientoModal.hidden = false;
    mantViewKey = "";
    if (latestProcessState) renderMantenimiento(latestProcessState);
    if (els.mantenimientoModalClose) {
      try {
        els.mantenimientoModalClose.focus();
      } catch (err) {}
    }
  }

  function closeMantenimiento(reopenSettings) {
    mantResetSide = "";
    mantViewKey = "";
    if (els.mantenimientoModal) els.mantenimientoModal.hidden = true;
    if (reopenSettings) {
      if (els.settingsModal) els.settingsModal.hidden = false;
      if (els.settingsModalClose) els.settingsModalClose.focus();
    } else if (els.btnAppSettings) {
      els.btnAppSettings.focus();
    }
  }

  function openDevelop() {
    if (!els.developModal) return;
    if (els.settingsModal) els.settingsModal.hidden = true;
    els.developModal.hidden = false;
    syncModeButtons(latestProcessState);
    if (els.developModalClose) {
      try {
        els.developModalClose.focus();
      } catch (err) {}
    }
  }

  function closeDevelop(reopenSettings) {
    if (els.developModal) els.developModal.hidden = true;
    if (reopenSettings) {
      if (els.settingsModal) els.settingsModal.hidden = false;
      if (els.settingsModalClose) els.settingsModalClose.focus();
    } else if (els.btnAppSettings) {
      els.btnAppSettings.focus();
    }
  }

  function renderMantenimiento(state) {
    if (!els.mantBody || !isMantenimientoVisible()) return;
    const logLen = Array.isArray(state.mantenimiento_log) ? state.mantenimiento_log.length : 0;
    const errLen = Array.isArray(state.error_history) ? state.error_history.length : 0;
    const countRows = mantErrorCountRows(state);
    const countKey = countRows
      .map(function (row) {
        return String((row && row.code) || "") + ":" + String((row && row.count) || 0);
      })
      .sort()
      .join(",");
    const key = [
      state.ciclos_mant_r,
      state.ciclos_mant_l,
      logLen,
      errLen,
      countKey,
      mantResetSide,
    ].join("|");
    if (key === mantViewKey) return;
    mantViewKey = key;
    const body = els.mantBody;
    body.innerHTML = "";
    const layout = document.createElement("div");
    layout.className = "cycle-mtto__layout";
    const left = document.createElement("div");
    left.className = "cycle-mtto__main";
    left.appendChild(renderMantSideCounts(state));
    if (mantResetSide === "R" || mantResetSide === "L") {
      left.appendChild(renderMantResetForm(mantResetSide));
    }
    const right = document.createElement("div");
    right.className = "cycle-mtto__log";
    right.appendChild(renderMantLog(state));
    layout.appendChild(left);
    layout.appendChild(right);
    body.appendChild(layout);
    const errLayout = document.createElement("div");
    errLayout.className = "cycle-mtto__layout cycle-mtto__layout--errors";
    const errHist = document.createElement("div");
    errHist.className = "cycle-mtto__log";
    errHist.appendChild(renderMantErrorHistory(state));
    const errCounts = document.createElement("div");
    errCounts.className = "cycle-mtto__main";
    errCounts.appendChild(renderMantErrorCounts(state));
    errLayout.appendChild(errHist);
    errLayout.appendChild(errCounts);
    body.appendChild(errLayout);
    if (mantResetSide === "R" || mantResetSide === "L") {
      requestAnimationFrame(function () {
        const input = document.getElementById("mantEmpleado");
        if (input) input.focus();
      });
    }
  }

  function syncCharolaContinuar() {
    if (!els.charolaContinuar) return;
    const typed = String(
      (els.charolaListoInput && els.charolaListoInput.value) || ""
    ).trim();
    els.charolaContinuar.disabled =
      charolaSubmitting || typed !== "Listo";
  }

  function setCharolaModalDetail(text, asError) {
    if (!els.charolaModalDetail) return;
    const raw = String(text || "").trim();
    if (asError) {
      els.charolaModalDetail.innerHTML =
        '<span class="recovery-text__body">' + escapeHtml(raw) + "</span>";
      return;
    }
    const withListo = /escribe\s+"?listo"?/i.test(raw)
      ? raw
      : (raw.replace(/\.?\s*$/, ".") + ' Escribe "Listo".');
    els.charolaModalDetail.innerHTML =
      '<span class="recovery-text__label">Instrucciones</span>' +
      recoveryInstructionBody(withListo);
  }

  function openCharolaModal(state) {
    if (!els.charolaModal) return;
    charolaWantOpen = true;
    const src = state || latestProcessState || {};
    const cycles = Number(src.charola_ciclos);
    setCharolaModalDetail(
      cycles > 0
        ? "La charola está llena (" +
          cycles +
          " ciclos). Retira todas las piezas antes de continuar."
        : "La charola está llena. Retira todas las piezas antes de continuar."
    );
    if (els.charolaListoInput) els.charolaListoInput.value = "";
    charolaSubmitting = false;
    if (els.charolaContinuar) setButtonBusy(els.charolaContinuar, false);
    syncCharolaContinuar();
    els.charolaModal.hidden = false;
    requestAnimationFrame(function () {
      if (els.charolaListoInput && els.charolaModal && !els.charolaModal.hidden) {
        els.charolaListoInput.focus();
        try {
          els.charolaListoInput.select();
        } catch (e) {}
      }
    });
  }

  function closeCharolaModal() {
    charolaWantOpen = false;
    charolaSubmitting = false;
    if (els.charolaContinuar) setButtonBusy(els.charolaContinuar, false);
    if (els.charolaListoInput) els.charolaListoInput.value = "";
    syncCharolaContinuar();
    if (els.charolaModal) els.charolaModal.hidden = true;
  }

  function syncCharolaModal(state) {
    const showTray = !!(state && state.charola_llena);
    if (!showTray) {
      charolaAutoOpened = false;
      if (els.charolaModal && !els.charolaModal.hidden) closeCharolaModal();
      return;
    }
    const cycles = Number(state.charola_ciclos);
    setCharolaModalDetail(
      cycles > 0
        ? "La charola está llena (" +
          cycles +
          " ciclos). Retira todas las piezas antes de continuar."
        : "La charola está llena. Retira todas las piezas antes de continuar."
    );
    if (!charolaAutoOpened) {
      charolaAutoOpened = true;
      openCharolaModal(state);
      return;
    }
    if (charolaWantOpen && els.charolaModal && els.charolaModal.hidden) {
      openCharolaModal(state);
    }
  }

  async function confirmCharolaVacia() {
    if (charolaSubmitting) return;
    const typed = String(
      (els.charolaListoInput && els.charolaListoInput.value) || ""
    ).trim();
    if (typed !== "Listo") {
      syncCharolaContinuar();
      return;
    }
    const key = actionBusyKey("operacion_manual", "charola_vacia");
    if (isActionBusy(key)) return;
    charolaSubmitting = true;
    syncCharolaContinuar();
    flashButton(els.charolaContinuar);
    setButtonBusy(els.charolaContinuar, true);
    try {
      const data = await sendAction("operacion_manual", "charola_vacia");
      await fetchState();
      if (data && data.ok === true) closeCharolaModal();
      else {
        setCharolaModalDetail(
          (data && data.error) || "No se confirmó la charola.",
          true
        );
      }
    } finally {
      charolaSubmitting = false;
      if (els.charolaContinuar) setButtonBusy(els.charolaContinuar, false);
      syncCharolaContinuar();
    }
  }

  function askEmpleado(done) {
    empleadoWait = done;
    empleadoConfirmBusy = false;
    if (!els.empleadoModal) return;
    if (els.empleadoInput) els.empleadoInput.value = "";
    if (els.empleadoConfirm) {
      els.empleadoConfirm.disabled = false;
      setButtonBusy(els.empleadoConfirm, false);
    }
    els.empleadoModal.hidden = false;
    requestAnimationFrame(function () {
      if (els.empleadoInput && els.empleadoModal && !els.empleadoModal.hidden) {
        els.empleadoInput.focus();
        try {
          els.empleadoInput.select();
        } catch (e) {}
      }
    });
  }

  function closeEmpleado() {
    empleadoWait = null;
    empleadoConfirmBusy = false;
    if (els.empleadoConfirm) setButtonBusy(els.empleadoConfirm, false);
    if (els.empleadoModal) els.empleadoModal.hidden = true;
  }

  function confirmEmpleado() {
    if (empleadoConfirmBusy) return;
    const empleado = els.empleadoInput ? els.empleadoInput.value.trim() : "";
    if (!/^\d{5}$/.test(empleado)) {
      pushLocalEvent("El número de empleado son cinco dígitos.", "error");
      return;
    }
    const done = empleadoWait;
    empleadoWait = null;
    empleadoConfirmBusy = true;
    flashButton(els.empleadoConfirm);
    setButtonBusy(els.empleadoConfirm, true);
    if (els.empleadoModal) els.empleadoModal.hidden = true;
    Promise.resolve(done ? done(empleado) : null).finally(function () {
      empleadoConfirmBusy = false;
      if (els.empleadoConfirm) setButtonBusy(els.empleadoConfirm, false);
    });
  }

  function bannerSideControls() {
    const root = els.statusBannerActions;
    return {
      group: root && root.querySelector('[data-banner-group="habilitar"]'),
      select: document.getElementById("habilitarLadoSelect"),
      apply: root && root.querySelector('[data-action="habilitar_lado_apply"]'),
    };
  }

  function setBannerSidePoll(on) {
    if (on === !!bannerSideTimer) return;
    if (on) {
      pollBannerSideReading();
      bannerSideTimer = setInterval(pollBannerSideReading, 500);
    } else {
      clearInterval(bannerSideTimer);
      bannerSideTimer = null;
      bannerSideReading = null;
    }
  }

  function syncBannerSideOptions() {
    const ui = bannerSideControls();
    if (!ui.group || ui.group.hidden || !ui.select || !ui.apply) return false;
    const r = readSensorValue(bannerSideReading, "R", "material");
    const l = readSensorValue(bannerSideReading, "L", "material");
    const systemKnown = r !== null || l !== null;
    const current = ui.select.value;
    const available = { R: r === true, L: l === true, LR: r === true && l === true };
    Array.prototype.forEach.call(ui.select.options, function (opt) {
      opt.disabled = available[opt.value] !== true;
    });
    if (available[current] !== true) {
      const prefer = available.LR ? "LR" : available.R ? "R" : available.L ? "L" : "";
      if (prefer) ui.select.value = prefer;
      else ui.select.selectedIndex = -1;
    }
    const enabled = available[ui.select.value] === true && !bannerSideSubmitting;
    ui.select.disabled = bannerSideSubmitting || !(available.L || available.R);
    ui.apply.disabled = !enabled;
    let hint = ui.group.querySelector("[data-habilitar-status]");
    if (!hint) {
      hint = document.createElement("span");
      hint.className = "status-banner__actions-label";
      hint.setAttribute("role", "status");
      hint.setAttribute("data-habilitar-status", "");
      ui.group.appendChild(hint);
    }
    hint.textContent = bannerSideError || (
      r === null || l === null
        ? (!systemKnown ? "Sensores sin lectura." : "Sin lectura: " + (r === null ? "derecho." : "izquierdo."))
        : !enabled && !bannerSideSubmitting ? "No se detectó material." : ""
    );
    return enabled;
  }

  async function pollBannerSideReading() {
    const ui = bannerSideControls();
    if (!ui.group || ui.group.hidden) return;
    syncBannerSideOptions();
    if (bannerSidePollBusy) return;
    bannerSidePollBusy = true;
    try {
      const reading = validMotionEncoder(await readMotionStatus());
      if (!ui.group.hidden) {
        bannerSideReading = reading;
        syncBannerSideOptions();
      }
    } finally {
      bannerSidePollBusy = false;
    }
  }

  async function applyBannerSideSelection() {
    const ui = bannerSideControls();
    const sides = ui.select && ui.select.value;
    if (bannerSideSubmitting || !syncBannerSideOptions() || ui.select.value !== sides) return;
    bannerSideSubmitting = true;
    bannerSideError = "";
    syncBannerSideOptions();
    try {
      const result = await sendAction("operacion_manual", "habilitar_lado", { sides: sides });
      if (result && result.ok === true) {
        ui.group.hidden = true;
        setBannerSidePoll(false);
      } else {
        bannerSideError = (result && result.error) || "No se confirmó el cambio de lado.";
        bannerSideReading = null;
      }
    } finally {
      bannerSideSubmitting = false;
      syncBannerSideOptions();
      fetchState();
      if (!ui.group.hidden) pollBannerSideReading();
    }
  }

  if (els.statusBannerActions) {
    els.statusBannerActions.addEventListener("click", function (e) {
      const btn = e.target.closest("[data-action]");
      if (!btn || btn.disabled) return;
      const action = btn.dataset.action || "";
      if (action === "charola_abrir") {
        flashButton(btn);
        openCharolaModal();
        return;
      }
      if (action === "habilitar_lado_open") {
        flashButton(btn);
        const ui = bannerSideControls();
        if (!ui.group) return;
        bannerSideReading = null;
        bannerSideError = "";
        ui.group.hidden = false;
        if (ui.apply) ui.apply.hidden = false;
        btn.hidden = true;
        syncBannerSideOptions();
        setBannerSidePoll(true);
        return;
      }
      if (action === "habilitar_lado_apply") {
        flashButton(btn);
        applyBannerSideSelection();
        return;
      }
      const extra = {};
      const side = String(btn.dataset.side || "").toUpperCase();
      if (side === "R" || side === "L") extra.side = side;
      const key = actionBusyKey("operacion_manual", action);
      if (isActionBusy(key)) return;
      runBusyClick(btn, key, async function () {
        if (action === "purga_continuar") purgeActionBusy = true;
        try {
          await sendAction("operacion_manual", action, extra);
          await fetchState();
        } finally {
          if (action === "purga_continuar") purgeActionBusy = false;
        }
      });
    });
  }

  if (els.statusBannerClose) {
    els.statusBannerClose.addEventListener("click", function () {
      if (els.statusBannerClose.disabled || els.statusBannerClose.hidden) return;
      const key = actionBusyKey("operacion_manual", "purga_terminar");
      if (isActionBusy(key)) return;
      runBusyClick(els.statusBannerClose, key, async function () {
        await sendAction("operacion_manual", "purga_terminar");
        await fetchState();
      });
    });
  }

  document.querySelectorAll("[data-andon-call]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const call = btn.getAttribute("data-andon-call");
      if (!call) return;
      flashButton(btn);
      sendAction("andon", call);
    });
  });

  document.querySelectorAll("[data-andon-mute-buzzer]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      flashButton(btn);
      sendAction("andon", "mute_buzzer");
    });
  });

  document.addEventListener("pointerdown", function (ev) {
    const btn = ev.target.closest && ev.target.closest(PF_HOLD_SELECTOR);
    if (!btn || btn.disabled || ev.button !== 0 || pfManualHold || pfStopPending) return;
    const side = pfHoldSide(btn);
    if (side !== "L" && side !== "R") return;
    ev.preventDefault();
    try {
      btn.setPointerCapture(ev.pointerId);
    } catch (err) {
    }
    const uncertainSide = ["R", "L"].find(function (key) {
      return pfManualStatus[key] === "unknown";
    });
    const hold = {side: uncertainSide || side, btn: btn, pointerId: ev.pointerId, wanted: true};
    pfManualHold = hold;
    if (uncertainSide) {
      finishPfManualHold(hold);
      return;
    }
    setPfManualStatus(side, "starting");
    renewPfManualHold(hold, false);
  });
  ["pointerup", "pointercancel", "lostpointercapture"].forEach(function (eventName) {
    document.addEventListener(eventName, releasePfManualHold, true);
  });
  window.addEventListener("blur", function () { releasePfManualHold(); });
  window.addEventListener("pagehide", function () { releasePfManualHold(); });
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) releasePfManualHold();
  });

  document.querySelectorAll("[data-block]").forEach(function (container) {
    const block = container.dataset.block;
    container.querySelectorAll("[data-action]").forEach(function (btn) {
      if (btn.closest("[data-block]") !== container) return;
      btn.addEventListener("click", function () {
        if (btn.disabled || btn.hasAttribute("data-pf-hold")) return;
        if (btn.getAttribute("aria-busy") === "true") return;
        const action = btn.dataset.action;

        if (action === "calibracion_parametros") {
          flashButton(btn);
          sendAction("configuracion", action);
          openParametrosCalibracion();
          return;
        }
        if (action === "checklist") {
          flashButton(btn);
          sendAction("configuracion", action);
          if (!els.settingsModal.hidden) closeSettings({ skipFocus: true });
          openChecklist();
          return;
        }
        if (block === "configuracion" && action === "parametros") {
          flashButton(btn);
          sendAction(block, action);
          openParametros();
          return;
        }
        if (block === "configuracion" && action === "gross") {
          flashButton(btn);
          closeSettings({ skipFocus: true });
          openGrossModal();
          return;
        }
        if (block === "configuracion" && action === "mantenimiento") {
          flashButton(btn);
          sendAction(block, action);
          openMantenimiento();
          return;
        }
        if (block === "configuracion" && action === "develop") {
          flashButton(btn);
          sendAction(block, action);
          openDevelop();
          return;
        }
        const key = actionBusyKey(block, action);
        if (
          block === "proceso" &&
          (action === "start" || action === "resume") &&
          btn.getAttribute("aria-disabled") === "true"
        ) {
          // Error o recuperación pendiente: consulta el estado y muestra el aviso.
          flashButton(btn);
          fetchState().then(function () {
            showActiveError();
          });
          return;
        }
        if (block === "proceso") {
          if (action === "stop") {
            if (processStopInFlight) return;
          } else if (processStopInFlight || processActionInFlight) {
            return;
          }
        } else if (isActionBusy(key)) {
          return;
        }
        runBusyClick(btn, key, async function () {
          await sendAction(block, action);
          if (block === "proceso") await fetchState();
        });

        if (block === "configuracion") {
          closeSettings();
        }
      });
    });
  });

  // Al volver a la pantalla principal: actualiza el estado y muestra el error o la
  // recuperación pendiente en su paso actual. No ejecuta Reset.
  const screenModals = [
    els.settingsModal,
    els.parametrosModal,
    els.mantenimientoModal,
    els.developModal,
    els.checklistModal,
  ].filter(Boolean);
  let screenWasOpen = false;
  const screenObserver = new MutationObserver(function () {
    if (screenModals.some(function (m) { return !m.hidden; })) {
      screenWasOpen = true;
      return;
    }
    if (!screenWasOpen) return;
    screenWasOpen = false;
    fetchState().then(function () {
      showActiveError();
    });
  });
  screenModals.forEach(function (m) {
    screenObserver.observe(m, { attributes: true, attributeFilter: ["hidden"] });
  });

  loadThemePreference();
  loadEventsPreference();
  restorePlcBlowerMs();
  fetchState()
    .then(function (state) {
      if (!state) return fetchState();
      return state;
    })
    .then(function (state) {
      syncUiFromPersistedState(state);
      return maybeRestoreModelFromLocal();
    })
    .catch(function () {});
  loadModelos().catch(function () {});
  loadCycleConfig().catch(function () {});
})();
